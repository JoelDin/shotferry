<div align="center">

<img src="src/shotferry/web/icon.svg" width="96" alt="">

# Shotferry

**Lleva a casa las fotos de tu móvil.**
Conecta un iPhone o un Android, mira lo que tiene y copia solo lo que te falta,
comprobado archivo a archivo y ordenado por fecha.

[![tests](https://github.com/JoelDin/shotferry/actions/workflows/tests.yml/badge.svg)](https://github.com/JoelDin/shotferry/actions/workflows/tests.yml)
![Windows · macOS · Linux](https://img.shields.io/badge/Windows%20·%20macOS%20·%20Linux-123f4d)
![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-1d6b66)
![GPL-3.0](https://img.shields.io/badge/licencia-GPL--3.0-e8674c)

[English](README.md)

<img src="docs/demo.webp" width="820" alt="Elegir un móvil, marcar unos meses en la gráfica, mirar las fotos y copiarlas mientras un pequeño ferri cruza la pantalla">

</div>

- **Nunca cambia ni borra nada del móvil.** Shotferry solo lo lee.
- **Nunca sobrescribe nada en tu carpeta.** Solo añade lo que falta.
- **Nada sale de tu ordenador.** Sin cuentas, sin nube y sin rastreo.

## Instalación

Necesitas [Python 3.10 o posterior](https://www.python.org/downloads/) y [pipx](https://pipx.pypa.io/stable/installation/).
La misma línea sirve en Windows, macOS y Linux:

```bash
pipx install https://github.com/JoelDin/shotferry/archive/refs/heads/main.zip
```

Después añádelo al menú de aplicaciones, o ábrelo sin más:

```bash
shotferry --shortcut
shotferry
```

<details>
<summary><b>Todavía no tengo pipx</b></summary>

| Sistema | Comandos |
|---|---|
| Windows | `py -m pip install --user pipx` y `py -m pipx ensurepath`, y abre otra terminal |
| macOS | `brew install pipx` y `pipx ensurepath` |
| Fedora | `sudo dnf install pipx` |
| Debian, Ubuntu | `sudo apt install pipx` y `pipx ensurepath` |

</details>

**¿No tienes un móvil a mano?** `shotferry --demo` añade dos móviles de mentira llenos de fotos inventadas.

Para actualizar, `pipx upgrade shotferry`. Para quitarlo, `pipx uninstall shotferry`.

## Conecta el móvil

| | iPhone, iPad | Android |
|---|---|---|
| **En el móvil** | Desbloquéalo y pulsa **Confiar** | Desbloquéalo y elige **Transferencia de archivos** en el aviso USB |
| **Windows** | Instala [Dispositivos Apple](https://apps.microsoft.com/detail/9np83lwlpz9k) desde Microsoft Store | No hay que instalar nada |
| **macOS** | No hay que instalar nada | `brew install android-platform-tools` y activa la [depuración USB](https://developer.android.com/studio/debug/dev-options?hl=es) |
| **Linux** | `usbmuxd`, que ya viene en casi todos los escritorios | `gvfs-mtp` (Fedora) o `gvfs-backends` (Debian, Ubuntu), que ya vienen en casi todos los escritorios |

En cualquier sistema, un Android con la depuración USB activada y `adb` instalado se lee por esa vía.
También sirven las tarjetas de memoria, las cámaras que aparecen como un disco y las carpetas normales.

> [!NOTE]
> Las fotos que están solo en iCloud o en Google Fotos no están en el móvil, así que Shotferry no puede verlas.

## Qué hace

<table>
<tr>
<td width="50%"><img src="docs/choose.webp" alt="Totales, gráfica de fotos por mes y destino"></td>
<td width="50%"><img src="docs/browse.webp" alt="Miniaturas agrupadas por mes"></td>
</tr>
<tr>
<td><b>Saber lo que tienes.</b> Cuántas fotos y vídeos hay, cuánto ocupan, mes a mes, y cuánto es de la cámara, de capturas o de WhatsApp.</td>
<td><b>Mirar antes de copiar.</b> Explora por fecha o por carpeta y elige fotos sueltas, carpetas enteras o unos meses.</td>
</tr>
<tr>
<td><img src="docs/dark.webp" alt="Copia en marcha, en español y con el tema oscuro"></td>
<td><img src="docs/done.webp" alt="Copia terminada y comprobada"></td>
</tr>
<tr>
<td><b>Pausar, parar, desenchufar.</b> Lo que ya llegó está a salvo, y la próxima copia sigue desde ahí.</td>
<td><b>Comprobar la copia.</b> Mira si todos los archivos del móvil están en tu carpeta, con el tamaño correcto.</td>
</tr>
</table>

- **Solo lo nuevo.** Recuerda lo que copió de cada móvil, así que varios pueden compartir carpeta.
- **Avisa antes.** Cuántos archivos son, cuánto ocupan y si caben, antes de que pulses Copiar.
- **Las Live Photos siguen juntas.** La foto y su vídeo llevan la misma fecha y el mismo nombre.
- **Fechas de verdad.** La de dentro de la foto o el vídeo; si no tiene, la del nombre; y si no, la del móvil.
  Los vídeos de iPhone usan la hora local del sitio donde los grabaste.
- **Varios archivos a la vez** si el móvil lo permite, pero nombrados y apuntados de uno en uno.
- **En español y en inglés, con tema claro y oscuro.**

## Dónde acaban las fotos

```
Imágenes/iPhone de Lucía/
└── 2024/
    └── 2024-07/
        ├── 2024-07-15 18.32.10 IMG_1234.HEIC
        └── 2024-07-15 18.32.10 IMG_1234.MOV
```

En **Opciones avanzadas** puedes ordenar por día o por año, juntarlo todo en una carpeta, conservar las carpetas del
móvil o mantener los nombres originales. Lo que haya en un iPhone que no sea foto ni vídeo va a `_otros/`.

¿Has cambiado de idea? **Deshacer el orden por fecha** devuelve lo que copió Shotferry a las carpetas y los nombres que
tenía en el móvil, y **Volver a ordenar por fecha** lo revierte. Solo se mueven: no se borra nada ni se copia dos veces.

## Preguntas

<details>
<summary><b>¿Cómo sé que una copia está bien?</b></summary>

Cada archivo se descarga con un nombre temporal, se escribe en el disco y solo recibe su nombre definitivo si su tamaño
coincide con el del móvil. «Comprobar la copia» lo compara otra vez cuando quieras. Se compara el tamaño, no el contenido.

</details>
<details>
<summary><b>He movido o borrado fotos de mi carpeta. ¿Volverán a copiarse?</b></summary>

No. Shotferry recuerda que ya las copió (en `.shotferry-index.tsv`, dentro de la carpeta). «Comprobar la copia» sí las
muestra como que faltan. Para copiarlo todo de nuevo, elige una carpeta vacía.

</details>
<details>
<summary><b>Mi móvil no aparece</b></summary>

Desbloquéalo, usa un cable que transmita datos (algunos solo cargan) y repasa la tabla de arriba. En Windows, abre
Dispositivos Apple una vez con el iPhone enchufado. En Linux, cierra otros programas que estén usando el móvil.

</details>
<details>
<summary><b>¿Por qué se abre en una ventana del navegador?</b></summary>

La interfaz es una página local. Se muestra en su propia ventana con Chrome, Edge, Brave o Chromium si tienes alguno, y si
no, en tu navegador habitual. Solo responde a tu ordenador, con una clave que cambia cada vez.

</details>
<details>
<summary><b>¿Se ha probado con móviles reales?</b></summary>

Con un iPhone con iOS 27 desde Linux, con 77.000 fotos y vídeos. Los Android, y cualquier móvil desde Windows o macOS,
solo se han simulado en las pruebas automáticas. Si algo falla con el tuyo,
[abre una incidencia](https://github.com/JoelDin/shotferry/issues) con el modelo y el sistema.

</details>

## Línea de comandos

| Opción | |
|---|---|
| `--shortcut` | añade Shotferry al menú de aplicaciones |
| `--demo` | añade móviles de mentira |
| `--browser` | usa el navegador habitual en vez de una ventana propia |
| `--port N`, `--no-open` | puerto fijo; arranca sin abrir nada |

¿Prefieres la terminal? Los scripts de los que nació Shotferry están en [scripts/](scripts/README.es.md), para Linux y Windows.

## Desarrollo

```bash
git clone https://github.com/JoelDin/shotferry && cd shotferry
python -m venv .venv && . .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
pytest && ruff check .
shotferry --demo
```

[docs/API.md](docs/API.md) (en inglés) explica los módulos, la API local y el formato del índice.

## Licencia

[GPL-3.0 o posterior](LICENSE). Los iPhone se leen con [pymobiledevice3](https://github.com/doronz88/pymobiledevice3).
