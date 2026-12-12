$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

python -m pip install -r requirements.txt
if ($LASTEXITCODE -ne 0) { throw "No se pudieron instalar las dependencias de compilación." }

python -m PyInstaller --noconfirm --clean --windowed --name NoxlaInventario --add-data "logo-coisa.png;." app.py
if ($LASTEXITCODE -ne 0) { throw "Falló la creación de la aplicación Windows." }

$compiler = (Get-Command ISCC.exe -ErrorAction SilentlyContinue).Source
if (-not $compiler) {
    $userCompiler = Join-Path $env:LOCALAPPDATA "Programs\Inno\ISCC.exe"
    if (Test-Path $userCompiler) { $compiler = $userCompiler }
}
if (-not $compiler) {
    Write-Host "Aplicación compilada: dist\NoxlaInventario\NoxlaInventario.exe"
    Write-Warning "Inno Setup no está instalado; el instalador no se generó. Instala Inno Setup 6 y vuelve a ejecutar este script."
    exit 0
}

& $compiler "installer\NoxlaInventario.iss"
if ($LASTEXITCODE -ne 0) { throw "Falló la creación del instalador Inno Setup." }
Write-Host "Instalador generado en dist\installer."
