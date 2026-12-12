@echo off
setlocal
cd /d "%~dp0.."

python -m pip install -r requirements.txt
if errorlevel 1 exit /b 1

python -m PyInstaller --noconfirm --clean --windowed --name NoxlaInventario --add-data "logo-coisa.png;." app.py
if errorlevel 1 exit /b 1

set "ISCC="
if exist "%LOCALAPPDATA%\Programs\Inno\ISCC.exe" set "ISCC=%LOCALAPPDATA%\Programs\Inno\ISCC.exe"
if not defined ISCC for %%I in (ISCC.exe) do set "ISCC=%%~$PATH:I"
if not defined ISCC (
    echo Aplicacion creada en dist\NoxlaInventario.
    echo Inno Setup 6 no esta instalado; no se genero el instalador.
    exit /b 0
)

call "%ISCC%" installer\NoxlaInventario.iss
if errorlevel 1 exit /b 1
echo Instalador creado en dist\installer.
