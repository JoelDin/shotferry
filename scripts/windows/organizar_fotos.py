"""
organizar_fotos: mueve las fotos y vídeos de carpetas tipo <carpeta>/<archivo> (las del móvil:
100APPLE, DCIM_Camera...) a carpetas por año y mes, con la fecha y hora delante del nombre:

    iphone_photos/2024/2024-07/2024-07-15 18.32.10 IMG_1234.HEIC

- Solo MUEVE archivos dentro del mismo disco: no copia, no modifica y no borra ninguna foto.
- Nunca sobrescribe: si el nombre de destino ya existe, añade la carpeta original al nombre.
- La foto y el vídeo de cada Live Photo reciben la misma fecha, así que quedan juntos.
- Fecha: la de dentro del archivo (EXIF en fotos, cabecera del vídeo); si no tiene, la escrita en el
  nombre (como IMG_20240101_120500.jpg en Android); si tampoco, la que tenía el archivo en el móvil.
  Fechas imposibles (como el año 2098) se descartan igual que si no hubiera fecha.
- Antes de mover nada guarda el plan en <raíz>/.indice-iphone.tsv (origen en el móvil, tamaño,
  destino). Es el mismo formato que la versión de Linux: los dos pueden usar el mismo disco.

Lo usa actualizar_fotos.py. A mano solo hace falta para deshacer:
    py organizar_fotos.py --raiz E:\\iphone_photos --deshacer
"""

import argparse
import datetime as dt
import os
import re
import struct
import sys
from collections import Counter, defaultdict
from pathlib import Path

NOMBRE_INDICE = ".indice-iphone.tsv"
OTROS = "_otros"
SIN_FECHA = "sin-fecha"

IMAGENES = {".heic", ".heif", ".jpg", ".jpeg", ".png", ".avif", ".dng", ".gif", ".webp", ".tif", ".tiff"}
VIDEOS = {".mov", ".mp4", ".m4v", ".3gp", ".mkv", ".webm"}
MEDIOS = IMAGENES | VIDEOS | {".aae"}
VIDEOS_QUICKTIME = {".mov", ".mp4", ".m4v", ".3gp"}
ANIO_MIN = 1995
EXIF_IFD = 0x8769
FECHA_ORIGINAL, FECHA_DIGITALIZADA = 36867, 36868


def fallo(mensaje):
    print(f"\n❌ {mensaje}")
    sys.exit(1)


def leer_indice(raiz):
    """{origen: (tamaño, destino)} con origen = '[<móvil>::]carpeta/nombre' tal como estaba en el móvil."""
    indice = {}
    if (raiz / NOMBRE_INDICE).exists():
        for linea in (raiz / NOMBRE_INDICE).read_text(encoding="utf-8").splitlines():
            origen, tamano, destino = linea.split("\t")
            indice[origen] = (int(tamano), destino)
    return indice


def anadir_al_indice(raiz, filas):
    with open(raiz / NOMBRE_INDICE, "a", encoding="utf-8", newline="\n") as f:
        for origen, tamano, destino in filas:
            f.write(f"{origen}\t{tamano}\t{destino}\n")
        f.flush()
        os.fsync(f.fileno())


# ---------------------------------------------------------------- fechas


def fecha_valida(fecha):
    if fecha is None or not ANIO_MIN <= fecha.year <= dt.datetime.now().year:
        return None
    return fecha


def fecha_de_texto(texto):
    try:
        return fecha_valida(dt.datetime.strptime(str(texto).strip()[:19], "%Y:%m:%d %H:%M:%S"))
    except ValueError:
        return None


def fecha_del_nombre(nombre):
    """Fecha escrita en el nombre, como hacen los Android: IMG_20240101_120500.jpg,
    Screenshot_20250203-102030.png, IMG-20250301-WA0001.jpg (solo día: a las 00.00.00)."""
    if m := re.search(r"(?<!\d)(\d{4})(\d{2})(\d{2})[_-]?(\d{2})(\d{2})(\d{2})(?:\d{3})?(?!\d)", nombre):
        texto = "{}:{}:{} {}:{}:{}".format(*m.groups())  # también PXL_20231224_183015123 (con milésimas)
    elif m := re.search(r"(?<!\d)(\d{4})-(\d{2})-(\d{2})[ _-](\d{2})[-.](\d{2})[-.](\d{2})(?!\d)", nombre):
        texto = "{}:{}:{} {}:{}:{}".format(*m.groups())  # Screenshot_2025-02-03-10-20-30
    elif m := re.search(r"(?<!\d)(\d{4})-?(\d{2})-?(\d{2})(?!\d)", nombre):
        texto = "{}:{}:{} 00:00:00".format(*m.groups())
    else:
        return None
    return fecha_de_texto(texto)


def fecha_foto(ruta):
    """Fecha de captura del EXIF (DateTimeOriginal, si no DateTimeDigitized)."""
    try:
        from PIL import Image

        try:
            import pillow_heif

            pillow_heif.register_heif_opener()
        except ImportError:
            pass
        with Image.open(ruta) as imagen:
            exif = imagen.getexif().get_ifd(EXIF_IFD)
            return fecha_de_texto(exif.get(FECHA_ORIGINAL) or exif.get(FECHA_DIGITALIZADA) or "")
    except Exception:
        return None


def fecha_video(ruta):
    """Fecha de creación de la cabecera 'mvhd' de un MOV/MP4 (segundos desde 1904 en UTC), en hora local."""
    try:
        with open(ruta, "rb") as f:
            return _buscar_mvhd(f, 0, os.fstat(f.fileno()).st_size)
    except (OSError, struct.error):
        return None


def _buscar_mvhd(f, inicio, fin):
    pos = inicio
    while pos + 8 <= fin:
        f.seek(pos)
        tamano, tipo = struct.unpack(">I4s", f.read(8))
        cabecera = 8
        if tamano == 1:
            tamano, cabecera = struct.unpack(">Q", f.read(8))[0], 16
        elif tamano == 0:
            tamano = fin - pos
        if tamano < cabecera:
            return None
        if tipo == b"moov":
            return _buscar_mvhd(f, pos + cabecera, pos + tamano)
        if tipo == b"mvhd":
            version = f.read(4)[0]
            segundos = struct.unpack(">Q", f.read(8))[0] if version == 1 else struct.unpack(">I", f.read(4))[0]
            if not segundos:
                return None
            utc = dt.datetime(1904, 1, 1, tzinfo=dt.timezone.utc) + dt.timedelta(seconds=segundos)
            return fecha_valida(utc.astimezone().replace(tzinfo=None))
        pos += tamano
    return None


def leer_fechas(rutas):
    """{ruta: fecha o None} leyendo los metadatos de cada archivo."""
    fechas = {}
    for i, ruta in enumerate(rutas, 1):
        extension = ruta.suffix.lower()
        if extension in VIDEOS_QUICKTIME:
            fechas[str(ruta)] = fecha_video(ruta)
        elif extension in IMAGENES:
            fechas[str(ruta)] = fecha_foto(ruta)
        if i % 200 == 0 or i == len(rutas):
            print(f"\r   📅 Leyendo fechas: {i}/{len(rutas)}", end="", flush=True)
    print()
    return fechas


# ---------------------------------------------------------------- organizar


def raiz_de_grupo(nombre):
    """IMG_1234.HEIC, IMG_1234.MOV, IMG_1234.AAE e IMG_O1234.AAE pertenecen al mismo grupo."""
    base = nombre.rsplit(".", 1)[0]
    if nombre.upper().endswith(".AAE") and base.upper().startswith("IMG_O"):
        base = base[:4] + base[5:]
    return base


def planificar(raiz, origen, indice, prefijo=""):
    """Lista de (ruta_actual, clave_origen, tamaño, destino_relativo) para todo lo que hay en origen.

    La clave es '<prefijo><carpeta>/<nombre>': el prefijo identifica el móvil cuando no es el principal.
    Los destinos se guardan siempre con '/' para que el índice sirva igual en Windows y en Linux."""
    grupos = defaultdict(list)
    sueltos = []
    for carpeta in sorted(p for p in origen.iterdir() if p.is_dir() and not p.name.startswith(".")):
        for f in sorted(carpeta.iterdir()):
            if not f.is_file() or f.name.startswith(".") or f.name.endswith(".descargando"):
                continue
            if f.suffix.lower() in MEDIOS:
                grupos[(carpeta.name, raiz_de_grupo(f.name))].append(f)
            else:
                sueltos.append(f)
    for f in sorted(origen.iterdir()):
        if f.is_file() and not f.name.startswith("."):
            sueltos.append(f)

    todos = [f for g in grupos.values() for f in g]
    if not todos and not sueltos:
        return []
    print(f"   🔎 {len(todos)} fotos y vídeos en {len({c for c, _ in grupos})} carpetas")
    fechas = leer_fechas([f for f in todos if f.suffix.lower() != ".aae"])

    ocupados = {destino.lower() for _, destino in indice.values()}
    for patron in ("[0-9][0-9][0-9][0-9]/*/*", f"{SIN_FECHA}/*"):
        ocupados |= {p.relative_to(raiz).as_posix().lower() for p in raiz.glob(patron)}
    plan = []

    for (carpeta, _), archivos in sorted(grupos.items()):
        # Ya planificado en una ejecución que se cortó: se reutiliza el destino del índice
        if all(f"{prefijo}{carpeta}/{f.name}" in indice for f in archivos):
            for f in archivos:
                tamano, destino = indice[f"{prefijo}{carpeta}/{f.name}"]
                plan.append((f, f"{prefijo}{carpeta}/{f.name}", tamano, destino))
            continue
        # Fecha del grupo: la de la imagen (en las Live Photos el vídeo hereda la de la foto),
        # si no la del vídeo, luego la del nombre y por último la que tenía el archivo en el móvil.
        principal = sorted(archivos, key=lambda f: (f.suffix.lower() not in IMAGENES, f.suffix.lower() == ".aae"))
        fecha = next((fechas.get(str(f)) for f in principal if fechas.get(str(f))), None)
        if fecha is None:
            fecha = fecha_del_nombre(principal[0].name)
        if fecha is None:
            fecha = fecha_valida(dt.datetime.fromtimestamp(principal[0].stat().st_mtime))
        if fecha is None:
            directorio = SIN_FECHA
            delante = ""
        else:
            directorio = f"{fecha:%Y}/{fecha:%Y-%m}"
            delante = f"{fecha:%Y-%m-%d %H.%M.%S} "

        def destinos(extra):
            return [f"{directorio}/{delante}{f.stem}{extra}{f.suffix}" for f in archivos]

        nuevos = destinos("")
        n = 2
        if any(d.lower() in ocupados for d in nuevos):
            nuevos = destinos(f" ({carpeta})")
            while any(d.lower() in ocupados for d in nuevos):
                nuevos = destinos(f" ({carpeta}-{n})")
                n += 1
        for f, destino in zip(archivos, nuevos):
            ocupados.add(destino.lower())
            plan.append((f, f"{prefijo}{carpeta}/{f.name}", f.stat().st_size, destino))

    for f in sueltos:
        carpeta = f.parent.name if f.parent != origen else "DCIM"
        destino = f"{OTROS}/{carpeta}_{f.name}"
        n = 2
        while destino.lower() in ocupados:
            destino = f"{OTROS}/{carpeta}_{n}_{f.name}"
            n += 1
        ocupados.add(destino.lower())
        clave = f"{carpeta}/{f.name}" if f.parent != origen else f.name
        plan.append((f, f"{prefijo}{clave}", f.stat().st_size, destino))
    return plan


def mover(raiz, plan):
    hechos = 0
    for i, (actual, _, _, destino) in enumerate(plan, 1):
        final = raiz / destino
        if not actual.exists() and final.exists():
            continue  # ya movido en una ejecución anterior
        if final.exists():
            fallo(f"{destino} ya existe; no lo sobrescribo. No he movido nada más.")
        final.parent.mkdir(parents=True, exist_ok=True)
        os.rename(actual, final)
        hechos += 1
        if i % 500 == 0 or i == len(plan):
            print(f"\r   📦 Moviendo: {i}/{len(plan)}", end="", flush=True)
    print()
    return hechos


def borrar_carpetas_vacias(raiz, origen):
    for carpeta in sorted(origen.iterdir()):
        if carpeta.is_dir() and not any(carpeta.iterdir()):
            carpeta.rmdir()
    if origen != raiz and not any(origen.iterdir()):
        origen.rmdir()


def organizar(raiz, origen, prefijo="", simular=False):
    """Organiza por año y mes todo lo que hay en origen (<carpeta>/<archivo>) dentro de raiz."""
    raiz, origen = Path(raiz).resolve(), Path(origen).resolve()
    if not origen.is_dir():
        print("✅ No hay nada que organizar.")
        return
    indice = leer_indice(raiz)
    print(f"📂 Organizando {origen}")
    plan = planificar(raiz, origen, indice, prefijo)
    if not plan:
        print("✅ No hay nada que organizar.")
        return

    anios = Counter(d.split("/")[0] for *_, d in plan)
    renombrados = sum(1 for *_, d in plan if d.endswith(")" + Path(d).suffix))
    print(f"\n📊 {len(plan)} archivos:")
    for anio, n in sorted(anios.items()):
        print(f"   {anio}: {n}")
    print(f"   Con la carpeta del móvil añadida al nombre (fecha y nombre repetidos): {renombrados}")
    print("   Ejemplos:")
    for actual, _, _, destino in plan[:: max(1, len(plan) // 6)][:6]:
        print(f"      {actual.parent.name}/{actual.name}  →  {destino}")

    if simular:
        print("\n(Modo simulación: no he movido nada.)")
        return

    anadir_al_indice(raiz, ((clave, tamano, destino) for _, clave, tamano, destino in plan if clave not in indice))
    movidos = mover(raiz, plan)
    borrar_carpetas_vacias(raiz, origen)
    print(f"\n✅ Movidos {movidos} archivos. Índice en {raiz / NOMBRE_INDICE}")


def deshacer(raiz):
    indice = leer_indice(raiz)
    if not indice:
        fallo("No hay índice: no hay nada que deshacer.")
    dcim = raiz / "DCIM"
    devueltos = 0
    for origen, (_, destino) in indice.items():
        actual = raiz / destino
        vuelta = dcim / origen.replace("::", "/")  # otros móviles: DCIM/<móvil>/<carpeta>/<nombre>
        if not actual.exists():
            continue
        if vuelta.exists():
            fallo(f"{vuelta} ya existe; no lo sobrescribo.")
        vuelta.parent.mkdir(parents=True, exist_ok=True)
        os.rename(actual, vuelta)
        devueltos += 1
    for d in sorted(raiz.glob("*/*"), reverse=True) + sorted(raiz.glob("*")):
        if d.is_dir() and d.name != "DCIM" and not any(d.iterdir()):
            d.rmdir()
    (raiz / NOMBRE_INDICE).rename(raiz / (NOMBRE_INDICE + ".deshecho"))
    print(f"✅ Devueltos {devueltos} archivos a {dcim}")


def main():
    parser = argparse.ArgumentParser(description="Organiza las fotos del móvil por año y mes.")
    parser.add_argument("--raiz", type=Path, required=True, help=r"carpeta de fotos organizada, p. ej. E:\iphone_photos")
    parser.add_argument("--origen", type=Path, help="carpeta con <carpeta>/<archivo> (por defecto <raiz>/DCIM)")
    parser.add_argument("--prefijo", default="", help="identificador del móvil en el índice (vacío = iPhone principal)")
    parser.add_argument("--simular", action="store_true", help="solo enseña qué haría")
    parser.add_argument("--deshacer", action="store_true", help="devuelve todo a las carpetas del móvil")
    args = parser.parse_args()

    raiz = args.raiz.resolve()
    if not raiz.is_dir():
        fallo(f"No encuentro {raiz}. ¿Está enchufado el disco?")
    if args.deshacer:
        return deshacer(raiz)
    organizar(raiz, args.origen or raiz / "DCIM", args.prefijo, args.simular)


if __name__ == "__main__":
    main()
