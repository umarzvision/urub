; uRub Denoise — эффект для Premiere Pro (Windows)
#ifndef AppVer
  #define AppVer "3.0.0-beta1"
#endif
[Setup]
AppId={{7B0F2D53-6E0B-4B0E-9C55-3A5E1C0B9E31}
AppName=uRub Denoise для Premiere Pro
AppVersion={#AppVer}
AppPublisher=uMarz
AppPublisherURL=https://umarzvision.github.io
DefaultDirName={commonpf64}\Adobe\Common\Plug-ins\7.0\MediaCore\uMarz
DisableDirPage=yes
DisableProgramGroupPage=yes
DisableReadyPage=yes
UninstallFilesDir={commonpf64}\uMarz\uRub Denoise
UninstallDisplayName=uRub Denoise для Premiere Pro
PrivilegesRequired=admin
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\dist
OutputBaseFilename=uRub-Effect-Setup-{#AppVer}
SetupIconFile=..\assets\urub.ico
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "ru"; MessagesFile: "compiler:Languages\Russian.isl"

[Messages]
ru.FinishedLabel=Эффект установлен.%n%nОткройте Premiere Pro: «Эффекты» → «Видеоэффекты» → uMarz → uRub Denoise.%nЕсли Premiere был открыт, перезапустите его.
ru.FinishedLabelNoIcons=Эффект установлен.%n%nОткройте Premiere Pro: «Эффекты» → «Видеоэффекты» → uMarz → uRub Denoise.%nЕсли Premiere был открыт, перезапустите его.

[Files]
Source: "..\dist\uRub.aex"; DestDir: "{app}"; Flags: ignoreversion
