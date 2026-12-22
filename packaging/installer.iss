; Inno Setup script for the Saarini installer (Windows 10/11).
; Build:  iscc /DAppVersion=1.0.0 packaging\installer.iss     (after building dist\Saarini)
; The installer needs no administrator rights: it installs for the signed-in user. Uninstalling
; removes the program but never the data folder (%LOCALAPPDATA%\Saarini), so timetables are safe.

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{6F2C0A1E-5B7D-4C1A-9B52-3D0E7A8C4F11}
AppName=Saarini
AppVersion={#AppVersion}
AppPublisher=Saarini
DefaultDirName={autopf}\Saarini
DefaultGroupName=Saarini
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=dist-installer
OutputBaseFilename=Saarini-Setup-{#AppVersion}
SetupIconFile=saarini.ico
UninstallDisplayIcon={app}\Saarini.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesInstallIn64BitMode=x64compatible
ArchitecturesAllowed=x64compatible

[Tasks]
Name: "desktopicon"; Description: "Create a shortcut on the desktop"; GroupDescription: "Shortcuts:"

[Files]
Source: "dist\Saarini\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion createallsubdirs

[Icons]
Name: "{autoprograms}\Saarini"; Filename: "{app}\Saarini.exe"
Name: "{autodesktop}\Saarini"; Filename: "{app}\Saarini.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\Saarini.exe"; Description: "Open Saarini now"; Flags: nowait postinstall skipifsilent

[Code]
// An update replaces files that a running Saarini is using: stop it first. Data is not touched.
procedure StopSaarini();
var
  Code: Integer;
begin
  Exec('taskkill.exe', '/IM Saarini.exe /F', '', SW_HIDE, ewWaitUntilTerminated, Code);
  Exec('taskkill.exe', '/IM Saarini-Tools.exe /F', '', SW_HIDE, ewWaitUntilTerminated, Code);
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  StopSaarini();
  Result := '';
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usUninstall then StopSaarini();
end;
