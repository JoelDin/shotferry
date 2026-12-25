@echo off
chcp 65001 >nul
echo Instalando lo que necesita el programa (pymobiledevice3, pywin32, Pillow, pillow-heif)...
echo.
where py >nul 2>nul
if errorlevel 1 (
    echo No encuentro Python. Instalalo desde https://www.python.org/downloads/
    echo marcando la casilla "Add python.exe to PATH", y vuelve a abrir este archivo.
    pause
    exit /b 1
)
py -m pip install --upgrade pip
py -m pip install --upgrade pymobiledevice3 pywin32 pillow pillow-heif
if errorlevel 1 (
    echo.
    echo Algo ha fallado en la instalacion. Mira los mensajes de arriba.
) else (
    echo.
    echo Listo. Para los iPhone hace falta ademas la app "Dispositivos Apple" de la Microsoft Store, o iTunes.
)
pause
