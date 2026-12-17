; Inno Setup script for PII Masker on Windows. Built by windows/build.ps1.
; Per-user install (no admin rights). The tray app then installs PII Masker itself into a folder the user picks.
#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#define Stage "build\stage"

[Setup]
AppId={{DEF13A0A-B40C-44B2-B992-A1BA26C3A017}
AppName=PII Masker
AppVersion={#AppVersion}
AppPublisher=thamilselvan-v-1041
AppPublisherURL=https://github.com/thamilselvan-v-1041/pii-masker
DefaultDirName={localappdata}\Programs\PII Masker
DefaultGroupName=PII Masker
DisableProgramGroupPage=yes
DisableDirPage=yes
PrivilegesRequired=lowest
OutputDir=..\releases
OutputBaseFilename=PII-Masker-Setup
SetupIconFile=app.ico
UninstallDisplayIcon={app}\PIIMasker.exe
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; Flags: unchecked
Name: "startup"; Description: "Start the PII Masker tray icon when I sign in"

[Files]
Source: "{#Stage}\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{group}\PII Masker"; Filename: "{app}\PIIMasker.exe"
Name: "{userdesktop}\PII Masker"; Filename: "{app}\PIIMasker.exe"; Tasks: desktopicon
Name: "{userstartup}\PII Masker"; Filename: "{app}\PIIMasker.exe"; Tasks: startup

[Run]
Filename: "{app}\PIIMasker.exe"; Description: "Open PII Masker"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "{sys}\taskkill.exe"; Parameters: "/IM PIIMasker.exe /F"; Flags: runhidden; RunOnceId: "StopTray"

[UninstallDelete]
Type: filesandordirs; Name: "{app}\app"
