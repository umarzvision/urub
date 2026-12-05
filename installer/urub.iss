; Установщик uRub (бывший Jilo) для Windows (Inno Setup 6)
#define AppVer "1.1.0"
[Setup]
; AppId прежний: установщик обновляет уже стоящий Jilo и переименовывает его в uRub
AppId={{6E1B3C1E-2F8A-4C6B-9B1E-7A1E4A2C0B11}
AppName=uRub
AppVersion={#AppVer}
AppVerName=uRub {#AppVer}
AppPublisher=uMarz — креативная студия
DefaultDirName={autopf}\uRub
DefaultGroupName=uRub
UsePreviousGroup=no
DisableProgramGroupPage=yes
OutputDir=..\dist
OutputBaseFilename=uRub-Setup-{#AppVer}
SetupIconFile=..\assets\urub.ico
UninstallDisplayIcon={app}\uRub.exe
UninstallDisplayName=uRub
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesInstallIn64BitMode=x64compatible

[Languages]
Name: "ru"; MessagesFile: "compiler:Languages\Russian.isl"
Name: "en"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[InstallDelete]
; остатки старого имени (Jilo) при обновлении
Type: files; Name: "{app}\Jilo.exe"
Type: files; Name: "{autodesktop}\Jilo.lnk"
Type: filesandordirs; Name: "{autoprograms}\Jilo"

[Files]
Source: "..\dist\uRub\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\uRub"; Filename: "{app}\uRub.exe"
Name: "{autodesktop}\uRub"; Filename: "{app}\uRub.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\uRub.exe"; Description: "{cm:LaunchProgram,uRub}"; Flags: nowait postinstall skipifsilent
