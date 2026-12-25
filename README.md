<div align="center">

<img src="src/shotferry/web/icon.svg" width="96" alt="">

# Shotferry

**Bring the photos on your phone home.**
Plug in an iPhone or an Android, see what is on it, and copy only what you don't have yet,
checked file by file and sorted by date.

[![tests](https://github.com/JoelDin/shotferry/actions/workflows/tests.yml/badge.svg)](https://github.com/JoelDin/shotferry/actions/workflows/tests.yml)
![Windows · macOS · Linux](https://img.shields.io/badge/Windows%20·%20macOS%20·%20Linux-123f4d)
![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-1d6b66)
![GPL-3.0](https://img.shields.io/badge/license-GPL--3.0-e8674c)

[Español](README.es.md)

<img src="docs/demo.webp" width="820" alt="Picking a phone, choosing a few months on the chart, looking at the photos and copying them while a small ferry crosses the screen">

</div>

- **Nothing on the phone is ever changed or deleted.** Shotferry only reads it.
- **Nothing in your folder is ever overwritten.** It only adds what is missing.
- **Nothing leaves your computer.** No account, no cloud, no tracking.

## Install

You need [Python 3.10 or newer](https://www.python.org/downloads/) and [pipx](https://pipx.pypa.io/stable/installation/).
The same line works on Windows, macOS and Linux:

```bash
pipx install https://github.com/JoelDin/shotferry/archive/refs/heads/main.zip
```

Then add it to your applications menu, or just run it:

```bash
shotferry --shortcut
shotferry
```

<details>
<summary><b>I don't have pipx yet</b></summary>

| System | Commands |
|---|---|
| Windows | `py -m pip install --user pipx` and `py -m pipx ensurepath`, then open a new terminal |
| macOS | `brew install pipx` and `pipx ensurepath` |
| Fedora | `sudo dnf install pipx` |
| Debian, Ubuntu | `sudo apt install pipx` and `pipx ensurepath` |

</details>

**No phone at hand?** `shotferry --demo` adds two pretend phones full of made-up photos.

To update, `pipx upgrade shotferry`. To remove it, `pipx uninstall shotferry`.

## Connect your phone

| | iPhone, iPad | Android |
|---|---|---|
| **On the phone** | Unlock it and tap **Trust** | Unlock it and choose **File transfer** in the USB notification |
| **Windows** | Install [Apple Devices](https://apps.microsoft.com/detail/9np83lwlpz9k) from the Microsoft Store | Nothing to install |
| **macOS** | Nothing to install | `brew install android-platform-tools` and turn on [USB debugging](https://developer.android.com/studio/debug/dev-options) |
| **Linux** | `usbmuxd`, already there on most desktops | `gvfs-mtp` (Fedora) or `gvfs-backends` (Debian, Ubuntu), already there on most desktops |

On any system, an Android with USB debugging on and `adb` installed is read that way.
Memory cards, cameras that show up as a drive, and plain folders work too.

> [!NOTE]
> Photos that are only in iCloud or Google Photos are not on the phone, so Shotferry cannot see them.

## What it does

<table>
<tr>
<td width="50%"><img src="docs/choose.webp" alt="Totals, a chart of photos per month and the destination"></td>
<td width="50%"><img src="docs/browse.webp" alt="Thumbnails grouped by month"></td>
</tr>
<tr>
<td><b>Know what you have.</b> How many photos and videos, how much they take up, month by month, and how much is camera, screenshots or WhatsApp.</td>
<td><b>Look before you copy.</b> Browse by date or by folder and pick single photos, whole folders or a range of months.</td>
</tr>
<tr>
<td><img src="docs/dark.webp" alt="Copy in progress, in Spanish, with the dark theme"></td>
<td><img src="docs/done.webp" alt="Copy finished and checked"></td>
</tr>
<tr>
<td><b>Pause, stop, unplug.</b> Whatever arrived is safe, and the next copy carries on from there.</td>
<td><b>Check the backup.</b> See whether every file on the phone is in your folder, with the right size.</td>
</tr>
</table>

- **Only what is new.** It remembers what it copied from each phone, so several phones can share one folder.
- **Tells you first.** How many files, how much space and whether they fit, before you press Copy.
- **Live Photos stay together.** The photo and its video get the same date and name.
- **Real dates.** From inside the photo or video; if there is none, from the file name; if not, from the phone.
  iPhone videos use the local time of the place where you recorded them.
- **Several files at once** when the phone allows it, named and recorded one by one.
- **English and Spanish, light and dark.**

## Where the photos end up

```
Pictures/Lucía's iPhone/
└── 2024/
    └── 2024-07/
        ├── 2024-07-15 18.32.10 IMG_1234.HEIC
        └── 2024-07-15 18.32.10 IMG_1234.MOV
```

Under **Advanced** you can sort by day or by year, put everything in one folder, keep the phone's own folders, or
keep the original names. Files on an iPhone that are neither photos nor videos go to `_other/`.

Changed your mind? **Undo the sorting by date** puts what Shotferry copied back in the folders and names it had on the
phone, and **Sort by date again** reverses it. Files are only moved: nothing is deleted or copied twice.

## Questions

<details>
<summary><b>How do I know a copy is good?</b></summary>

Each file downloads under a temporary name, is written to disk, and gets its final name only if its size matches the
one on the phone. "Check the backup" compares again whenever you like. The comparison is by size, not by content.

</details>
<details>
<summary><b>I moved or deleted photos in my folder. Will they come back?</b></summary>

No. Shotferry remembers that they were copied (in `.shotferry-index.tsv`, inside the folder). "Check the backup" does
list them as missing. To copy everything again, choose an empty folder.

</details>
<details>
<summary><b>My phone doesn't appear</b></summary>

Unlock it, use a cable that carries data (some only charge), and check the table above. On Windows, open Apple Devices
once with the iPhone plugged in. On Linux, close other programs that are using the phone.

</details>
<details>
<summary><b>Why does it open in a browser window?</b></summary>

The interface is a local page, shown in its own window with Chrome, Edge, Brave or Chromium if you have one, and in your
default browser if not. It only answers to your computer, with a key that changes every time.

</details>
<details>
<summary><b>Has it been tried with real phones?</b></summary>

With an iPhone on iOS 27 from Linux, holding 77,000 photos and videos. Android phones, and any phone from Windows or macOS,
have only been simulated in the automatic tests. If something fails with yours, please
[open an issue](https://github.com/JoelDin/shotferry/issues) with the model and the system.

</details>

## Command line

| Option | |
|---|---|
| `--shortcut` | add Shotferry to the applications menu |
| `--demo` | add pretend phones |
| `--browser` | use the default browser instead of an app window |
| `--port N`, `--no-open` | fixed port; start without opening anything |

Prefer the terminal? The scripts Shotferry grew out of are in [scripts/](scripts/README.md), for Linux and Windows.

## Development

```bash
git clone https://github.com/JoelDin/shotferry && cd shotferry
python -m venv .venv && . .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
pytest && ruff check .
shotferry --demo
```

[docs/API.md](docs/API.md) explains the modules, the local API and the format of the index.

## License

[GPL-3.0-or-later](LICENSE). iPhones are read with [pymobiledevice3](https://github.com/doronz88/pymobiledevice3).
