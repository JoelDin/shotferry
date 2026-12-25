# Command-line scripts

The two scripts Shotferry grew out of, for those who prefer the terminal. They work on their own: the app
does not use them. Their messages are in Spanish. *[En español](README.es.md)*

- **`actualizar-fotos`** copies from an iPhone or Android phone the photos and videos you don't have yet. It only reads from the phone.
- **`organizar-fotos`** sorts them into folders by year and month, and can undo it. The first one runs it for you.

You need **Python 3.12 or newer**.

## Linux

Install `exiftool` first (`sudo dnf install perl-Image-ExifTool` on Fedora, `sudo apt install libimage-exiftool-perl` on Debian and Ubuntu). Then:

```bash
git clone https://github.com/JoelDin/shotferry && cd shotferry/scripts/linux
python3 -m venv .venv && .venv/bin/pip install "pymobiledevice3>=11,<12"
.venv/bin/python actualizar-fotos --simular
```

| Command | |
|---|---|
| `actualizar-fotos` | asks which phone and where to save, then copies |
| `actualizar-fotos --destino DIR` | saves in `DIR` |
| `actualizar-fotos --simular` | only says what it would copy |
| `organizar-fotos --raiz DIR --simular` | only shows how it would sort `DIR/DCIM` |
| `organizar-fotos --raiz DIR --deshacer` | puts every file back in its original folder |

## Windows

Download the [zip](https://github.com/JoelDin/shotferry/archive/refs/heads/main.zip), open `scripts\windows`, run `instalar.bat` once
and then `simular.bat` or `actualizar-fotos.bat`. [LEEME.txt](windows/LEEME.txt) explains the rest, in Spanish. Connecting to a phone
has not been tested on a real Windows computer.

## Without questions

Set `FOTOS_IPHONE` (your iPhone's UDID) and `FOTOS_DISCO` (your disk's label). When both are connected, `actualizar-fotos`
copies to the `iphone_photos` folder of that disk, which must already exist, without asking.
