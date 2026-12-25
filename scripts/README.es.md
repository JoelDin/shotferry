# Scripts de línea de comandos

Los dos scripts de los que nació Shotferry, para quien prefiera la terminal. Funcionan por su cuenta: la
aplicación no los usa. *[In English](README.md)*

- **`actualizar-fotos`** copia de un iPhone o Android las fotos y vídeos que aún no tienes. En el móvil solo lee.
- **`organizar-fotos`** los ordena en carpetas por año y mes, y puede deshacerlo. El primero lo ejecuta por ti.

Necesitas **Python 3.12 o superior**.

## Linux

Instala antes `exiftool` (`sudo dnf install perl-Image-ExifTool` en Fedora, `sudo apt install libimage-exiftool-perl` en Debian y Ubuntu). Después:

```bash
git clone https://github.com/JoelDin/shotferry && cd shotferry/scripts/linux
python3 -m venv .venv && .venv/bin/pip install "pymobiledevice3>=11,<12"
.venv/bin/python actualizar-fotos --simular
```

| Comando | |
|---|---|
| `actualizar-fotos` | pregunta qué móvil y dónde guardar, y copia |
| `actualizar-fotos --destino DIR` | guarda en `DIR` |
| `actualizar-fotos --simular` | solo dice qué copiaría |
| `organizar-fotos --raiz DIR --simular` | solo enseña cómo ordenaría `DIR/DCIM` |
| `organizar-fotos --raiz DIR --deshacer` | devuelve cada archivo a su carpeta original |

## Windows

Descarga el [zip](https://github.com/JoelDin/shotferry/archive/refs/heads/main.zip), abre `scripts\windows`, ejecuta `instalar.bat` una vez
y luego `simular.bat` o `actualizar-fotos.bat`. El resto está en [LEEME.txt](windows/LEEME.txt). La conexión con el móvil no se ha
probado en un Windows real.

## Sin preguntas

Define `FOTOS_IPHONE` (el UDID de tu iPhone) y `FOTOS_DISCO` (la etiqueta de tu disco). Con los dos conectados, `actualizar-fotos`
copia a la carpeta `iphone_photos` de ese disco, que ya tiene que existir, sin preguntar.
