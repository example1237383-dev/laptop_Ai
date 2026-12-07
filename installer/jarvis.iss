; JARVIS — Windows installer definition (Inno Setup 6)
;
; Compile with:
;   ISCC.exe /DMyAppVersion=1.0.0 installer\jarvis.iss
; or run scripts\build_windows.ps1 which does this automatically.
;
; Requires the PyInstaller output at dist\JARVIS\ (see jarvis.spec).

#ifndef MyAppVersion
  #define MyAppVersion "1.0.0"
#endif

#define MyAppName "JARVIS"
#define MyAppPublisher "JARVIS"
#define MyAppURL "https://github.com/"
#define MyAppExeName "JARVIS.exe"

[Setup]
AppId={{8F3A5C1E-4B27-4E9B-9C1D-2F6A7B0C5D31}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
LicenseFile=..\README.md
OutputDir=output
OutputBaseFilename=JARVIS-Setup-{#MyAppVersion}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=lowest
SetupIconFile=jarvis.ico
UninstallDisplayName={#MyAppName} — personal AI assistant
UninstallDisplayIcon={app}\{#MyAppExeName}
; The assistant keeps its data in %LOCALAPPDATA%\JARVIS, so the install
; directory itself stays read-only for the user.

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop shortcut"; GroupDescription: "Shortcuts:"
Name: "startup"; Description: "Start JARVIS when I sign in"; GroupDescription: "Startup:"; Flags: unchecked

[Files]
Source: "..\dist\JARVIS\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\.env.example"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\README.md"; DestDir: "{app}"; Flags: ignoreversion isreadme

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{group}\Uninstall {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; \
    ValueName: "JARVIS"; Flags: uninsdeletevalue; Tasks: startup; ValueData: """{app}\{#MyAppExeName}"""

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "Launch {#MyAppName} now"; \
    Flags: nowait postinstall skipifsilent

[UninstallDelete]
; Only remove build artefacts, never user data (%LOCALAPPDATA%\JARVIS is kept).
Type: filesandordirs; Name: "{app}\logs"

[Code]
// Warn (do not block) when Windows Defender may throttle the first launch.
function InitializeSetup(): Boolean;
begin
  Result := True;
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then
  begin
    MsgBox('JARVIS is installed.' + #13#10 + #13#10 +
           'Next steps:' + #13#10 +
           '  1. Launch JARVIS and open Settings to add a Gemini or OpenAI key,' + #13#10 +
           '     or install Ollama for fully local operation.' + #13#10 +
           '  2. Open the Devices screen and scan the QR code with the JARVIS' + #13#10 +
           '     Android app to connect your phone.',
           mbInformation, MB_OK);
  end;
end;
