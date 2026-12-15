; Inno Setup recipe for the Windows installer. Run through packaging\build_win.ps1, which builds the program
; folder first and passes the version: iscc /DAppVersion=0.26.0 packaging\Traslado.iss
;
; It installs for the current user only (no administrator password), into %LOCALAPPDATA%\Programs\Traslado.
; Documents and settings live elsewhere (%LOCALAPPDATA%\Traslado) and are left alone by installing a newer
; version over this one. Uninstalling asks what to delete of them: the downloaded models (yes by default), the
; settings and logs (yes by default), the documents (no by default). Started by Traslado's own "Uninstall" in
; Settings, it is given /KEEPDATA: the person chose there, and Traslado has already done it.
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

[Code]
var
  DelModels, DelOther, DelDocs: Boolean;

function KeepData(): Boolean;
begin
  Result := UninstallSilent() or (Pos('/KEEPDATA', Uppercase(GetCmdTail())) > 0);
end;

function InitializeUninstall(): Boolean;
begin
  Result := True;
  DelModels := False; DelOther := False; DelDocs := False;
  if KeepData() then Exit;
  DelModels := MsgBox('Also delete the models Traslado downloaded?' + #13#10#13#10 +
    'They are several gigabytes. Models from LM Studio or Ollama are not touched.', mbConfirmation, MB_YESNO or MB_DEFBUTTON1) = IDYES;
  DelOther := MsgBox('Also delete Traslado''s settings and logs?', mbConfirmation, MB_YESNO or MB_DEFBUTTON1) = IDYES;
  DelDocs := MsgBox('Also delete your documents: the scans, transcriptions and their history?' + #13#10#13#10 +
    'This cannot be undone. Export anything you want to keep first.', mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES;
end;

procedure ClearFolder(const Dir: String);
{ the settings, logs and working files: everything in the data folder except the models and the documents }
var
  F: TFindRec;
begin
  if FindFirst(Dir + '\*', F) then
  try
    repeat
      if (F.Name <> '.') and (F.Name <> '..') and (CompareText(F.Name, 'models') <> 0) and (CompareText(F.Name, 'docs') <> 0) then
      begin
        if F.Attributes and FILE_ATTRIBUTE_DIRECTORY <> 0 then
          DelTree(Dir + '\' + F.Name, True, True, True)
        else
          DeleteFile(Dir + '\' + F.Name);
      end;
    until not FindNext(F);
  finally
    FindClose(F);
  end;
end;

procedure CleanData(const Dir: String);
begin
  if not DirExists(Dir) then Exit;
  if DelModels then DelTree(Dir + '\models', True, True, True);
  if DelDocs then DelTree(Dir + '\docs', True, True, True);
  if DelOther then ClearFolder(Dir);
  RemoveDir(Dir);                                   { only when nothing is left in it }
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usPostUninstall then
  begin
    CleanData(ExpandConstant('{localappdata}\Traslado'));
    CleanData(ExpandConstant('{%USERPROFILE}\.local\share\Traslado'));
  end;
end;
