#define AppName "Noxla Inventario"
#define AppVersion "1.0.0"

[Setup]
AppId={{40C42AC9-F77E-4E23-8D5A-2E54A1637D19}
AppName={#AppName}
AppVersion={#AppVersion}
DefaultDirName={localappdata}\Programs\NoxlaInventario
DefaultGroupName={#AppName}
OutputDir=..\dist\installer
OutputBaseFilename=NoxlaInventario-Setup-{#AppVersion}
ArchitecturesInstallIn64BitMode=x64
PrivilegesRequired=lowest
Compression=lzma
SolidCompression=yes
WizardStyle=modern

[Files]
Source: "..\dist\NoxlaInventario\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\Noxla Inventario"; Filename: "{app}\NoxlaInventario.exe"
Name: "{autodesktop}\Noxla Inventario"; Filename: "{app}\NoxlaInventario.exe"; Tasks: desktopicon

[Tasks]
Name: "desktopicon"; Description: "Crear un acceso directo en el escritorio"; GroupDescription: "Accesos directos:"

[Run]
Filename: "{app}\NoxlaInventario.exe"; Description: "Abrir Noxla Inventario"; Flags: nowait postinstall skipifsilent
