; Установщик uRub (бывший Jilo) для Windows (Inno Setup 6)
#ifndef AppVer
  #define AppVer "0.0.0"
#endif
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
CloseApplications=force
RestartApplications=no

[Languages]
Name: "ru"; MessagesFile: "compiler:Languages\Russian.isl"
Name: "en"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[InstallDelete]
; остатки старого имени (Jilo) при обновлении
Type: files; Name: "{app}\Jilo.exe"
; библиотеки прошлой версии — чтобы не смешивались с новыми
Type: filesandordirs; Name: "{app}\_internal"
Type: files; Name: "{autodesktop}\Jilo.lnk"
Type: filesandordirs; Name: "{autoprograms}\Jilo"

[Files]
Source: "..\dist\uRub\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\uRub"; Filename: "{app}\uRub.exe"
Name: "{autodesktop}\uRub"; Filename: "{app}\uRub.exe"; Tasks: desktopicon

[Run]
; панель Premiere Pro (если Premiere есть на компьютере)
Filename: "{app}\urub-cli.exe"; Parameters: "--install-panel --if-needed"; StatusMsg: "Панель Premiere Pro..."; Flags: runhidden
; автообновление: открыть программу снова
Filename: "{app}\uRub.exe"; Flags: nowait; Check: WantRelaunch
Filename: "{app}\uRub.exe"; Description: "{cm:LaunchProgram,uRub}"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "{app}\urub-cli.exe"; Parameters: "--remove-panel"; Flags: runhidden; RunOnceId: "RemovePanel"

[Code]
function WantRelaunch: Boolean;
begin
  Result := ExpandConstant('{param:RELAUNCH|0}') = '1';
end;
