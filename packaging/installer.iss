; Inno Setup script: per-user installer, no administrator rights needed.
; Installs into %LOCALAPPDATA%\Programs\HP 33120A Controller (inside AppData).
; Built by build.ps1, which passes AppVersion, DistDir, IconFile and OutputDir:
;   ISCC.exe /DAppVersion=0.1.0 /DDistDir=..\build\main.dist ... installer.iss

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#ifndef DistDir
  #define DistDir "..\build\main.dist"
#endif
#ifndef IconFile
  #define IconFile "..\build\app.ico"
#endif
#ifndef OutputDir
  #define OutputDir "..\dist"
#endif

#define AppName "HP 33120A Controller"
#define AppExe "HP33120A.exe"
#define SettingsKey "Software\HP33120A-Controller"

[Setup]
AppId={{6F4B7F3C-2E1A-4C8B-9D35-33120A0C0DE1}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
VersionInfoVersion={#AppVersion}
VersionInfoProductName={#AppName}
; ---- per-user install in AppData, no UAC prompt
PrivilegesRequired=lowest
DefaultDirName={localappdata}\Programs\{#AppName}
DisableDirPage=auto
DisableProgramGroupPage=yes
UsedUserAreasWarning=no
; ---- output
OutputDir={#OutputDir}
OutputBaseFilename=HP33120A_Controller_Setup_{#AppVersion}
SetupIconFile={#IconFile}
UninstallDisplayIcon={app}\{#AppExe}
UninstallDisplayName={#AppName}
; ---- strongest compression
Compression=lzma2/ultra64
SolidCompression=yes
LZMAUseSeparateProcess=yes
LZMANumBlockThreads=4
; ---- misc
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
WizardStyle=modern
CloseApplications=yes
RestartApplications=no
ShowLanguageDialog=auto

[Languages]
Name: "en"; MessagesFile: "compiler:Default.isl"
Name: "fr"; MessagesFile: "compiler:Languages\French.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[InstallDelete]
; remove files of a previous version before copying the new build
Type: filesandordirs; Name: "{app}\*"

[Files]
Source: "{#DistDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Registry]
; first start in the language chosen for the installer (never overrides a later choice)
Root: HKCU; Subkey: "{#SettingsKey}\HP33120A-Controller\ui"; ValueType: string; ValueName: "language"; ValueData: "{language}"; Flags: createvalueifdoesntexist
; user preferences are removed with the application
Root: HKCU; Subkey: "{#SettingsKey}"; Flags: uninsdeletekey

[Run]
Filename: "{app}\{#AppExe}"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
Type: filesandordirs; Name: "{app}"
