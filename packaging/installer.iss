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
; QSettings (registry above) and the data folder (window.json, model library) share this organisation name
#define DataFolderName "HP33120A-Controller"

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

[CustomMessages]
en.RemoveUserData=Do you also want to remove your personal data?%n%nThis deletes the saved preferences, the window position and your model library (%1 and the registry key HKEY_CURRENT_USER\{#SettingsKey}).%n%nChoose No to keep them (for example before reinstalling).
fr.RemoveUserData=Voulez-vous aussi supprimer vos données personnelles ?%n%nCela efface les préférences enregistrées, la position de la fenêtre et votre bibliothèque de modèles (%1 et la clé de registre HKEY_CURRENT_USER\{#SettingsKey}).%n%nChoisissez Non pour les conserver (par exemple avant une réinstallation).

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
; (the preferences are not removed with the application: the uninstaller asks, see [Code])

[Run]
Filename: "{app}\{#AppExe}"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
Type: filesandordirs; Name: "{app}"

[Code]
{ Personal data written by the application: preferences (registry) and the data folder (window.json, models\). }
function UserDataFolder(): String;
begin
  Result := ExpandConstant('{userappdata}\{#DataFolderName}');
end;

function UserDataExists(): Boolean;
begin
  Result := DirExists(UserDataFolder()) or RegKeyExists(HKCU, '{#SettingsKey}');
end;

{ Silent uninstall keeps the data unless /REMOVEUSERDATA is given: unins000.exe /VERYSILENT /REMOVEUSERDATA }
function RemoveRequested(): Boolean;
var
  I: Integer;
begin
  Result := False;
  for I := 1 to ParamCount do
    if CompareText(ParamStr(I), '/REMOVEUSERDATA') = 0 then
      Result := True;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Remove: Boolean;
begin
  if (CurUninstallStep <> usPostUninstall) or not UserDataExists() then
    Exit;
  if UninstallSilent() then
    Remove := RemoveRequested()
  else
    Remove := SuppressibleMsgBox(FmtMessage(CustomMessage('RemoveUserData'), [UserDataFolder()]),
                                 mbConfirmation, MB_YESNO or MB_DEFBUTTON2, IDNO) = IDYES;
  if Remove then
  begin
    DelTree(UserDataFolder(), True, True, True);
    RegDeleteKeyIncludingSubkeys(HKCU, '{#SettingsKey}');
  end;
end;
