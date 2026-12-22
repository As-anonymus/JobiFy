; Inno Setup script: installs for the current user only (no admin password). Data in %LOCALAPPDATA%\JobiFy stays.
#ifndef Version
  #error Pass /DVersion=x.y.z
#endif
[Setup]
AppId={{6B0B1C0E-5E0F-4C2B-9B55-3D0B7B7E4A11}
AppName=JobiFy
AppVersion={#Version}
AppPublisher=JobiFy
DefaultDirName={localappdata}\Programs\JobiFy
DefaultGroupName=JobiFy
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\dist
OutputBaseFilename=JobiFy-Setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=force
UninstallDisplayIcon={app}\JobiFy.exe

[Tasks]
Name: "startup"; Description: "Start JobiFy when I sign in to Windows"
Name: "desktopicon"; Description: "Add a desktop shortcut"; Flags: unchecked

[Files]
Source: "..\dist\JobiFy\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[InstallDelete]
Type: filesandordirs; Name: "{app}\_internal"

[Icons]
Name: "{group}\JobiFy"; Filename: "{app}\JobiFy.exe"
Name: "{userdesktop}\JobiFy"; Filename: "{app}\JobiFy.exe"; Tasks: desktopicon
Name: "{userstartup}\JobiFy"; Filename: "{app}\JobiFy.exe"; Parameters: "--no-browser"; Tasks: startup

[Run]
Filename: "{app}\JobiFy.exe"; Description: "Open JobiFy"; Flags: nowait postinstall skipifsilent
