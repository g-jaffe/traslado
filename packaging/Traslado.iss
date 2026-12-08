; Inno Setup recipe for the Windows installer. Run through packaging\build_win.ps1, which builds the program
; folder first and passes the version: iscc /DAppVersion=0.26.0 packaging\Traslado.iss
;
; It installs for the current user only (no administrator password), into %LOCALAPPDATA%\Programs\Traslado.
; Documents and settings live elsewhere (%LOCALAPPDATA%\Traslado) and are left alone by installing a newer
; version over this one, and by uninstalling.
#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{6F0C2B7E-3A54-4D0B-9E1C-7B5A2D8C4F31}
AppName=Traslado
AppVersion={#AppVersion}
AppVerName=Traslado {#AppVersion}
DefaultDirName={autopf}\Traslado
DefaultGroupName=Traslado
DisableProgramGroupPage=yes
DisableDirPage=auto
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=dist
OutputBaseFilename=Traslado-{#AppVersion}-win-x64-Setup
SetupIconFile=build\Traslado.ico
UninstallDisplayIcon={app}\Traslado.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=no

[Tasks]
Name: "desktopicon"; Description: "Put a shortcut on the desktop"; Flags: unchecked

[InstallDelete]
; a newer version must not find the older version's Python files next to its own
Type: filesandordirs; Name: "{app}\_internal"
Type: filesandordirs; Name: "{app}\llama"

[Files]
Source: "dist\win-x64\Traslado\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{group}\Traslado"; Filename: "{app}\Traslado.exe"
Name: "{autodesktop}\Traslado"; Filename: "{app}\Traslado.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\Traslado.exe"; Description: "Open Traslado"; Flags: nowait postinstall skipifsilent
