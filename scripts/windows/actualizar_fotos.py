"""
actualizar_fotos (versión Windows): copia las fotos y vídeos de un móvil (iPhone o Android) que aún
no están en la carpeta de destino, y los organiza por año y mes:

    <destino>\\2024\\2024-07\\2024-07-15 18.32.10 IMG_1234.HEIC

Modo automático (opcional): con FOTOS_IPHONE (el UDID de tu iPhone) y FOTOS_DISCO (la etiqueta de tu
disco) definidas en el entorno, y los dos conectados, copia a <disco>\\iphone_photos sin preguntar nada.
Si no, enseña los móviles conectados para elegir uno y pregunta dónde guardar las fotos.

- En el móvil solo lee: nunca escribe ni borra nada.
- En el destino nunca modifica, sobrescribe ni borra lo que ya hay: solo añade.
- Cada archivo se descarga primero como "<nombre>.descargando" y solo cuando está completo y con
  el tamaño correcto se renombra a su nombre definitivo.
- Sabe qué fotos ya tienes por el índice <destino>\\.indice-iphone.tsv. Es el mismo formato que la
  versión de Linux, así que las dos pueden actualizar el mismo disco.

Uso (o con los .bat de esta carpeta):
    py actualizar_fotos.py                 # automático si está configurado; si no, pregunta
    py actualizar_fotos.py --elegir        # preguntar siempre qué móvil y dónde guardar
    py actualizar_fotos.py --destino DIR   # guardar en DIR
    py actualizar_fotos.py --simular       # solo dice qué descargaría, sin escribir nada
"""

import argparse
import asyncio
import logging
import os
import re
import shutil
import string
import sys
import time
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import organizar_fotos  # noqa: E402

ETIQUETA_DISCO = os.environ.get("FOTOS_DISCO", "").upper()
CARPETA_FOTOS = "iphone_photos"
UDID_PRINCIPAL = os.environ.get("FOTOS_IPHONE", "")
NUEVAS = ".nuevas"
INDICE = ".indice-iphone.tsv"
ORIGEN = "/DCIM"
SUFIJO_TMP = ".descargando"
BLOQUE = 4 * 1024 * 1024
CONSULTAS_A_LA_VEZ = 32
DESCARGAS_A_LA_VEZ = 4
MARGEN_LIBRE = 2 * 1000**3

CARPETAS_ANDROID = ["DCIM", "Pictures", "Movies", "Android/media/com.whatsapp/WhatsApp/Media", "WhatsApp/Media"]
EXTENSIONES_ANDROID = {
    ".jpg", ".jpeg", ".png", ".heic", ".heif", ".webp", ".gif", ".dng", ".avif",
    ".mp4", ".mov", ".3gp", ".mkv", ".webm",
}


def fallo(mensaje):
    print(f"\n❌ {mensaje}")
    sys.exit(1)


def tam(n):
    for unidad in ("B", "KB", "MB", "GB", "TB"):
        if n < 1000 or unidad == "TB":
            return f"{n:.1f} {unidad}" if unidad != "B" else f"{n} B"
        n /= 1000


def preguntar(texto):
    try:
        return input(texto).strip()
    except EOFError:
        fallo("No puedo preguntarte nada: ejecútalo desde una ventana de comandos.")


def udid_normal(serie):
    """Windows a veces da el UDID sin guion: se normaliza para que coincida con el de Linux."""
    s = serie.replace("-", "").upper()
    return f"{s[:8]}-{s[8:]}" if len(s) == 24 else s


# ---------------------------------------------------------------- móviles


@dataclass
class Movil:
    tipo: str  # "iPhone" o "Android"
    nombre: str
    id: str  # UDID del iPhone o "android-<número de serie>"
    detalle: str
    conexion: object = None  # iPhone: número de serie para usbmux. Android: carpeta del Shell de Windows

    @property
    def principal(self):
        return self.id == UDID_PRINCIPAL

    @property
    def prefijo(self):
        """Cómo se distinguen sus fotos en el índice (el iPhone principal, sin prefijo)."""
        return "" if self.principal else f"{self.id}::"

    @property
    def carpeta_sugerida(self):
        return "fotos_" + re.sub(r"[^\w-]+", "_", self.nombre).strip("_")


async def detectar_iphones():
    from pymobiledevice3.exceptions import ConnectionFailedToUsbmuxdError
    from pymobiledevice3.lockdown import create_using_usbmux
    from pymobiledevice3.usbmux import list_devices

    try:
        usb = [d for d in await list_devices() if d.is_usb]
    except ConnectionFailedToUsbmuxdError:
        return None  # no está el servicio de Apple (falta la app Dispositivos Apple o iTunes)
    moviles = []
    for d in usb:
        nombre, detalle = "iPhone", "desbloquéalo y pulsa Confiar"
        try:
            lockdown = await create_using_usbmux(serial=d.serial, autopair=False)
            nombre = lockdown.all_values.get("DeviceName") or nombre
            detalle = f"iOS {lockdown.all_values.get('ProductVersion', '?')}"
            await lockdown.close()
        except Exception:
            pass
        moviles.append(Movil("iPhone", nombre, udid_normal(d.serial), detalle, d.serial))
    return moviles


def shell():
    import win32com.client

    return win32com.client.Dispatch("Shell.Application")


def detectar_androids():
    """Móviles Android en modo "Transferencia de archivos" (MTP): aparecen en "Este equipo"."""
    moviles = []
    for item in shell().NameSpace(17).Items():  # 17 = "Este equipo"
        ruta = str(item.Path).lower()
        if item.IsFileSystem or "usb#vid_" not in ruta or "vid_05ac" in ruta:  # 05ac = Apple
            continue
        m = re.search(r"usb#vid_[0-9a-f]{4}&pid_[0-9a-f]{4}(?:&mi_[0-9a-f]{2})?#([^#]+)#", ruta)
        serie = re.sub(r"[^\w-]+", "_", m.group(1) if m else ruta).strip("_")
        moviles.append(Movil("Android", item.Name, f"android-{serie}", "Android", item))
    return moviles


async def detectar_moviles():
    print("📱 Buscando móviles conectados...")
    iphones = await detectar_iphones()
    if iphones is None:
        print("   ⚠️  No puedo buscar iPhones: instala la app \"Dispositivos Apple\" (Microsoft Store) o iTunes.")
        iphones = []
    moviles = iphones + detectar_androids()
    for m in moviles:
        print(f"   • {m.nombre} ({m.tipo}, {m.detalle})")
    if not moviles:
        print("   (ninguno)")
    return moviles


def elegir_movil(moviles):
    if not moviles:
        fallo(
            "No veo ningún móvil.\n"
            "   iPhone: conéctalo por cable, desbloquéalo y pulsa \"Confiar\".\n"
            "   Android: conéctalo, desbloquéalo y elige \"Transferencia de archivos\" en el aviso USB."
        )
    print("\n¿De qué móvil quieres copiar las fotos?")
    for i, m in enumerate(moviles, 1):
        print(f"   {i}) {m.nombre} ({m.tipo})")
    while True:
        r = preguntar(f"Elige [1-{len(moviles)}] (Enter = 1): ") or "1"
        if r.isdigit() and 1 <= int(r) <= len(moviles):
            return moviles[int(r) - 1]


# ---------------------------------------------------------------- destino


def unidades():
    """[(letra 'E:\\', etiqueta)] de las unidades de disco (sin lectores de CD ni unidades de red)."""
    import ctypes

    k32 = ctypes.windll.kernel32
    mascara = k32.GetLogicalDrives()
    lista = []
    for i, letra in enumerate(string.ascii_uppercase):
        if not mascara & (1 << i):
            continue
        raiz = f"{letra}:\\"
        if k32.GetDriveTypeW(raiz) not in (2, 3):  # 2 = extraíble, 3 = disco fijo
            continue
        etiqueta = ctypes.create_unicode_buffer(261)
        if k32.GetVolumeInformationW(raiz, etiqueta, 261, None, None, None, None, 0):
            lista.append((raiz, etiqueta.value))
    return lista


def unidad_disco_principal():
    return next((raiz for raiz, etiqueta in unidades() if etiqueta.upper() == ETIQUETA_DISCO), None)


def prueba_escritura(carpeta):
    prueba = Path(carpeta) / ".prueba-escritura-actualizar-fotos"
    try:
        prueba.write_bytes(b"ok")
        prueba.unlink()
    except OSError as e:
        fallo(f"No se puede escribir en {carpeta}: {e}")


def comprobar_disco(unidad, simular):
    print("💾 Comprobando el disco duro...")
    destino = Path(unidad) / CARPETA_FOTOS
    if not destino.is_dir():
        fallo(f"No existe la carpeta {destino}. No escribo en ningún otro sitio por seguridad.")
    if not simular:
        prueba_escritura(unidad)
    print(f"   ✅ {ETIQUETA_DISCO} en {unidad} — {tam(shutil.disk_usage(unidad).free)} libres")
    return destino


def comprobar_destino(destino, simular):
    print(f"💾 Comprobando la carpeta de destino {destino}...")
    if not destino.parent.is_dir():
        fallo(f"No existe {destino.parent}. ¿Está enchufado el disco?")
    if destino.exists() and not destino.is_dir():
        fallo(f"{destino} existe y no es una carpeta.")
    if not simular:
        destino.mkdir(exist_ok=True)
        prueba_escritura(destino)
    libre = shutil.disk_usage(destino if destino.exists() else destino.parent).free
    print(f"   ✅ {tam(libre)} libres")
    return destino


def carpeta_imagenes():
    ruta = Path.home() / "Pictures"  # "Imágenes" en el Explorador
    return ruta if ruta.is_dir() else Path.home()


def elegir_destino(movil):
    opciones = []
    sistema = os.environ.get("SystemDrive", "C:").upper() + "\\"
    for unidad, etiqueta in unidades():
        if unidad.upper() == sistema:
            continue
        principal = movil.principal and etiqueta.upper() == ETIQUETA_DISCO
        carpeta = CARPETA_FOTOS if principal else movil.carpeta_sugerida
        try:
            libre = shutil.disk_usage(unidad).free
        except OSError:
            continue
        opciones.append((f"Disco {etiqueta or 'sin nombre'} ({unidad[:2]}, {tam(libre)} libres)", Path(unidad) / carpeta))
    imagenes = carpeta_imagenes()
    opciones.append((f"Este ordenador ({tam(shutil.disk_usage(imagenes).free)} libres)", imagenes / movil.carpeta_sugerida))
    opciones.append(("Otra carpeta (escribir la ruta)", None))

    print("\n¿Dónde quieres guardar las fotos?")
    for i, (texto, ruta) in enumerate(opciones, 1):
        print(f"   {i}) {texto}" + (f"\n      → {ruta}" if ruta else ""))
    while True:
        r = preguntar(f"Elige [1-{len(opciones)}]: ")
        if r.isdigit() and 1 <= int(r) <= len(opciones):
            break
    ruta = opciones[int(r) - 1][1]
    while ruta is None:
        escrita = preguntar("Escribe la carpeta (se creará si no existe): ").strip('"')
        ruta = Path(escrita).expanduser() if escrita else None
    ruta = ruta.resolve()

    if (ruta / INDICE).exists():
        print(f"ℹ️  {ruta} ya tiene fotos copiadas: solo se añadirá lo que falte.")
    elif ruta.is_dir() and any(ruta.iterdir()):
        print(f"⚠️  {ruta} no está vacía. Las fotos se añadirán dentro, sin tocar lo que ya hay.")
        if not preguntar("¿Continuar? [s/N] ").lower().startswith("s"):
            fallo("Cancelado.")
    return ruta


def indice_local(raiz, movil, staging, simular):
    """{(carpeta, nombre): tamaño} de lo que ya hay en el destino de este móvil, con sus nombres originales."""
    local = {}
    restos = 0
    if (raiz / INDICE).exists():
        for linea in (raiz / INDICE).read_text(encoding="utf-8").splitlines():
            origen, tamano = linea.split("\t")[:2]
            if movil.prefijo:
                if not origen.startswith(movil.prefijo):
                    continue
                origen = origen[len(movil.prefijo):]
            elif "::" in origen:
                continue  # es de otro móvil
            if "/" in origen:
                local[tuple(origen.split("/", 1))] = int(tamano)
    sin_organizar = [staging] + ([raiz / "DCIM"] if movil.principal else [])
    for carpeta_base in sin_organizar:
        if not carpeta_base.is_dir():
            continue
        for carpeta in os.scandir(carpeta_base):
            if not carpeta.is_dir() or carpeta.name.startswith("."):
                continue
            for f in os.scandir(carpeta.path):
                if not f.is_file():
                    continue
                if f.name.endswith(SUFIJO_TMP):
                    restos += 1
                    if not simular:
                        os.unlink(f.path)
                    continue
                local[(carpeta.name, f.name)] = f.stat().st_size
    if restos:
        print(f"   🧹 {restos} descargas a medias de una vez anterior {'(se borrarían)' if simular else 'borradas'}")
    print(f"   📁 {len(local)} archivos de este móvil ya copiados")
    return local


# ---------------------------------------------------------------- iPhone


async def conectar_iphone(movil):
    from pymobiledevice3.exceptions import NotTrustedError, PairingError, PasswordRequiredError
    from pymobiledevice3.lockdown import create_using_usbmux

    print(f"\n📱 Conectando con {movil.nombre}...")
    try:
        lockdown = await create_using_usbmux(serial=movil.conexion, autopair=True, pair_timeout=60)
    except (NotTrustedError, PasswordRequiredError, PairingError):
        fallo('El iPhone no confía en este ordenador. Desbloquéalo, pulsa "Confiar" y vuelve a probar.')
    info = lockdown.short_info
    print(f"   ✅ {info.get('DeviceName')} (iOS {info.get('ProductVersion')})")
    return lockdown


async def indice_iphone(afc):
    """{(carpeta, nombre): (tamaño, fecha)} de todos los archivos de /DCIM del iPhone."""
    carpetas = []
    for nombre in sorted(await afc.listdir(ORIGEN)):
        if nombre.startswith(".") or "/" in nombre:
            continue
        if (await afc.stat(f"{ORIGEN}/{nombre}"))["st_ifmt"] == "S_IFDIR":
            carpetas.append(nombre)

    rutas = []
    for carpeta in carpetas:
        for nombre in await afc.listdir(f"{ORIGEN}/{carpeta}"):
            if nombre.startswith(".") or "/" in nombre or nombre.endswith(SUFIJO_TMP):
                continue
            rutas.append((carpeta, nombre))

    remoto = {}
    hechos = 0
    limite = asyncio.Semaphore(CONSULTAS_A_LA_VEZ)

    async def consultar(clave):
        nonlocal hechos
        async with limite:
            st = await afc.stat(f"{ORIGEN}/{clave[0]}/{clave[1]}")
        if st["st_ifmt"] == "S_IFREG":
            remoto[clave] = (st["st_size"], st["st_mtime"].timestamp())
        hechos += 1
        if hechos % 500 == 0 or hechos == len(rutas):
            print(f"\r   🔎 Analizando el iPhone: {hechos}/{len(rutas)}", end="", flush=True)

    await asyncio.gather(*(consultar(c) for c in rutas))
    print()
    return remoto


async def descargar_iphone(afc, clave, tamano, fecha, destino, progreso):
    carpeta, nombre = clave
    final = destino / carpeta / nombre
    tmp = final.with_name(nombre + SUFIJO_TMP)
    final.parent.mkdir(exist_ok=True)
    handle = await afc.fopen(f"{ORIGEN}/{carpeta}/{nombre}")
    try:
        with open(tmp, "xb") as f:
            restante = tamano
            while restante > 0:
                trozo = await afc.fread(handle, min(BLOQUE, restante))
                if not trozo:
                    break
                f.write(trozo)
                restante -= len(trozo)
                progreso.avanzar(len(trozo))
            f.flush()
            os.fsync(f.fileno())
        terminar_descarga(tmp, final, tamano, fecha)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    finally:
        await afc.fclose(handle)


def terminar_descarga(tmp, final, tamano, fecha):
    if tmp.stat().st_size != tamano:
        raise OSError(f"tamaño recibido {tmp.stat().st_size}, esperado {tamano}")
    os.utime(tmp, (time.time(), fecha))
    if final.exists():
        raise FileExistsError("ya existe en el destino; no lo toco")
    os.rename(tmp, final)


# ---------------------------------------------------------------- Android (MTP con el Shell de Windows)


def hijo(carpeta, nombre):
    """Subcarpeta de una carpeta del Shell por su nombre (o None)."""
    for item in carpeta.Items():
        if item.IsFolder and str(item.Name).lower() == nombre.lower():
            return item.GetFolder
    return None


def nombre_real(item):
    """Nombre con extensión (el Explorador puede ocultarla en item.Name)."""
    try:
        nombre = item.ExtendedProperty("System.FileName")
        if nombre:
            return str(nombre)
    except Exception:
        pass
    return str(item.Name)


def fecha_item(item):
    try:
        return item.ModifyDate.timestamp()
    except Exception:
        return time.time()


def abrir_android(movil):
    print(f"\n📱 Conectando con {movil.nombre}...")
    try:
        almacenes = [(str(i.Name), i.GetFolder) for i in movil.conexion.GetFolder.Items() if i.IsFolder]
    except Exception:
        almacenes = []
    if not almacenes:
        fallo(
            "No puedo ver los archivos del Android. Desbloquéalo y, en el aviso USB, elige\n"
            "   \"Transferencia de archivos\". Después vuelve a probar."
        )
    print(f"   ✅ Almacenamiento: {', '.join(n for n, _ in almacenes)}")
    return almacenes


def indice_android(almacenes):
    """{(carpeta, nombre): (tamaño, fecha, item)} de las fotos y vídeos del Android.

    'carpeta' es la ruta dentro del móvil con '_' en vez de '/', p. ej. DCIM_Camera (igual que en Linux)."""
    remoto = {}

    def recorrer(carpeta, relativa):
        archivos, subcarpetas = [], []
        for item in carpeta.Items():
            (subcarpetas if item.IsFolder else archivos).append(item)
        for item in archivos:
            nombre = nombre_real(item)
            if nombre.startswith(".") or Path(nombre).suffix.lower() not in EXTENSIONES_ANDROID:
                continue  # .trashed-..., .pending-..., archivos que no son fotos ni vídeos
            remoto[(relativa, nombre)] = (int(item.Size), fecha_item(item), item)
        print(f"\r   🔎 Analizando el móvil: {len(remoto)} archivos", end="", flush=True)
        for item in sorted(subcarpetas, key=lambda i: str(i.Name)):
            if not str(item.Name).startswith("."):  # .thumbnails, .Statuses...
                recorrer(item.GetFolder, f"{relativa}_{item.Name}")

    for n, (nombre_almacen, almacen) in enumerate(almacenes):
        prefijo_almacen = "" if n == 0 else re.sub(r"[^\w-]+", "_", nombre_almacen) + "_"
        for raiz_relativa in CARPETAS_ANDROID:
            carpeta = almacen
            for parte in raiz_relativa.split("/"):
                carpeta = hijo(carpeta, parte) if carpeta is not None else None
            if carpeta is not None:
                recorrer(carpeta, prefijo_almacen + raiz_relativa.replace("/", "_"))
    print()
    return remoto


def descargar_android(clave, tamano, fecha, item, destino, progreso):
    """Copia con el propio Windows (CopyHere) a una carpeta temporal y, cuando está completo, lo mueve."""
    carpeta, nombre = clave
    final = destino / carpeta / nombre
    final.parent.mkdir(exist_ok=True)
    temporal = destino / ".copiando"
    if temporal.exists():
        shutil.rmtree(temporal)  # solo contiene restos de una copia cortada
    temporal.mkdir()
    try:
        # 4 sin ventana de progreso, 16 sí a todo, 512 sin confirmar carpetas, 1024 sin ventanas de error
        shell().NameSpace(str(temporal)).CopyHere(item, 4 | 16 | 512 | 1024)
        limite = time.monotonic() + 120 + tamano / 2e6  # margen generoso: 2 MB/s como mínimo
        copiado = None
        while time.monotonic() < limite:
            time.sleep(0.2)
            presentes = [p for p in temporal.iterdir() if p.is_file()]
            if len(presentes) == 1 and presentes[0].stat().st_size == tamano:
                tmp = final.with_name(nombre + SUFIJO_TMP)
                try:
                    os.rename(presentes[0], tmp)  # falla mientras Windows siga escribiéndolo
                except PermissionError:
                    continue
                copiado = tmp
                break
        if copiado is None:
            raise OSError("Windows no terminó de copiarlo a tiempo")
        progreso.avanzar(tamano)
        try:
            terminar_descarga(copiado, final, tamano, fecha)
        except BaseException:
            copiado.unlink(missing_ok=True)
            raise
    finally:
        shutil.rmtree(temporal, ignore_errors=True)


# ---------------------------------------------------------------- descarga


class Progreso:
    def __init__(self, archivos, total):
        self.archivos, self.total = archivos, total
        self.hechos = self.bytes = 0
        self.inicio = time.monotonic()

    def avanzar(self, n):
        self.bytes += n
        segundos = max(time.monotonic() - self.inicio, 0.001)
        print(
            f"\r   ⬇️  {self.hechos}/{self.archivos} archivos — {tam(self.bytes)} de {tam(self.total)}"
            f" — {self.bytes / segundos / 1e6:.0f} MB/s   ",
            end="",
            flush=True,
        )


def comparar(remoto, local, raiz, simular):
    """Muestra el resumen y devuelve la lista de archivos a descargar (o None si no hay que descargar)."""
    nuevos = sorted(c for c in remoto if c not in local)
    distintos = sorted(c for c in remoto if c in local and local[c] != remoto[c][0])
    print(f"\n📊 En el móvil: {len(remoto)} archivos")
    print(f"   Ya copiados: {len(remoto) - len(nuevos) - len(distintos)}")
    print(f"   Nuevos: {len(nuevos)}")
    if distintos:
        print(f"   ⚠️  Con tamaño distinto en el destino (posible copia incompleta): {len(distintos)}")
        for c in distintos[:10]:
            print(f"      {c[0]}/{c[1]}  destino {tam(local[c])} / móvil {tam(remoto[c][0])}")
        if len(distintos) > 10:
            print(f"      ... y {len(distintos) - 10} más")
        print("      No los toco.")
    if not nuevos:
        print("\n✅ Todo al día, no hay nada nuevo que descargar.")
        return None

    total = sum(remoto[c][0] for c in nuevos)
    libre = shutil.disk_usage(raiz if raiz.exists() else raiz.parent).free
    print(f"   A descargar: {len(nuevos)} archivos, {tam(total)} (libre: {tam(libre)})")
    if total + MARGEN_LIBRE > libre:
        fallo("No hay espacio suficiente en el destino.")
    if simular:
        print("\n(Modo simulación: no he descargado ni cambiado nada.)")
        return None
    print()
    return nuevos


async def principal(args):
    moviles = await detectar_moviles()
    unidad = None if (args.destino or args.elegir) else unidad_disco_principal()
    movil_principal = next((m for m in moviles if m.principal), None)

    if movil_principal and unidad:
        print(f"\n🤖 Modo automático: {movil_principal.nombre} → {ETIQUETA_DISCO}\\{CARPETA_FOTOS}")
        movil = movil_principal
        raiz = comprobar_disco(unidad, args.simular)
    else:
        movil = moviles[0] if args.destino and len(moviles) == 1 else elegir_movil(moviles)
        raiz = comprobar_destino((args.destino or elegir_destino(movil)).resolve(), args.simular)

    staging = raiz / (NUEVAS if movil.principal else f"{NUEVAS}-{re.sub(r'[^\w-]+', '_', movil.id)}")
    local = indice_local(raiz, movil, staging, args.simular)
    errores = []

    if movil.tipo == "iPhone":
        from pymobiledevice3.services.afc import AfcService

        async with await conectar_iphone(movil) as lockdown:
            async with AfcService(lockdown=lockdown) as afc:
                remoto = await indice_iphone(afc)
                pendientes = comparar(remoto, local, raiz, args.simular)
                if not pendientes:
                    return 0
                staging.mkdir(exist_ok=True)
                progreso = Progreso(len(pendientes), sum(remoto[c][0] for c in pendientes))
                limite = asyncio.Semaphore(DESCARGAS_A_LA_VEZ)

                async def una(clave):
                    async with limite:
                        try:
                            await descargar_iphone(afc, clave, *remoto[clave], staging, progreso)
                        except Exception as e:
                            errores.append((clave, e))
                        progreso.hechos += 1
                        progreso.avanzar(0)

                await asyncio.gather(*(una(c) for c in pendientes))
                print()
    else:
        remoto = indice_android(abrir_android(movil))
        pendientes = comparar(remoto, local, raiz, args.simular)
        if not pendientes:
            return 0
        staging.mkdir(exist_ok=True)
        progreso = Progreso(len(pendientes), sum(remoto[c][0] for c in pendientes))
        for clave in pendientes:
            try:
                descargar_android(clave, *remoto[clave], staging, progreso)
            except Exception as e:
                errores.append((clave, e))
            progreso.hechos += 1
            progreso.avanzar(0)
        print()

    copiados = len(pendientes) - len(errores)
    print(f"\n✅ Copiados {copiados} archivos nuevos ({tam(progreso.bytes)}).")
    if copiados:
        print("\n🗂️  Organizándolos por año y mes...", flush=True)
        organizar_fotos.organizar(raiz, staging, movil.prefijo)
    if errores:
        print(f"⚠️  {len(errores)} archivos no se pudieron copiar (vuelve a ejecutar para reintentarlos):")
        for (carpeta, nombre), e in errores[:20]:
            print(f"   {carpeta}/{nombre}: {e}")
        return 1
    return 0


def main():
    if sys.platform != "win32":
        fallo("Esta es la versión para Windows. En Linux usa actualizar-fotos.")
    for flujo in (sys.stdout, sys.stderr):
        try:
            flujo.reconfigure(encoding="utf-8")
        except Exception:
            pass
    parser = argparse.ArgumentParser(description="Copia las fotos y vídeos nuevos de un móvil, organizados por año y mes.")
    parser.add_argument("--simular", action="store_true", help="solo muestra qué descargaría, sin escribir nada")
    parser.add_argument("--elegir", action="store_true", help="preguntar siempre qué móvil y dónde guardar")
    parser.add_argument("--destino", type=Path, help="carpeta donde guardar las fotos")
    args = parser.parse_args()
    logging.disable(logging.WARNING)
    try:
        sys.exit(asyncio.run(principal(args)))
    except KeyboardInterrupt:
        print("\n\n⏹️  Cancelado. Lo ya copiado está bien; lo que quedó a medias se limpia la próxima vez.")
        sys.exit(130)


if __name__ == "__main__":
    main()
