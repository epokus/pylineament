; Inno Setup script for the Pylineament GUI (one-folder PyInstaller build).
; Built by tools/build_installer.py, which passes:
;   /DAppVersion=<version>  /DSourceDir=<dist\pylineament>  /DOutputDir=<folder for the setup exe>

#ifndef AppVersion
  #define AppVersion "dev"
#endif
#ifndef SourceDir
  #define SourceDir "..\dist\pylineament"
#endif
#ifndef OutputDir
  #define OutputDir "..\dist"
#endif

[Setup]
AppId={{D8E46296-4343-4725-B51F-2AB1F2A5DEB1}
AppName=Pylineament
AppVersion={#AppVersion}
AppVerName=Pylineament {#AppVersion}
AppPublisher=Sedstrat-lab
AppPublisherURL=https://sedstrat-lab.com
AppSupportURL=https://github.com/epokus/pylineament/issues
AppUpdatesURL=https://github.com/epokus/pylineament/releases
DefaultDirName={autopf}\Pylineament
DefaultGroupName=Pylineament
DisableProgramGroupPage=yes
; installs for the current user without administrator rights; the user can choose all users
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
LicenseFile=..\LICENSE
SetupIconFile=..\icon.ico
UninstallDisplayIcon={app}\pylineament.exe
UninstallDisplayName=Pylineament {#AppVersion}
OutputDir={#OutputDir}
OutputBaseFilename=pylineament-{#AppVersion}-setup
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
; a new version replaces the old files; close a running Pylineament first
CloseApplications=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[InstallDelete]
; remove the files of an earlier version (library versions change between releases)
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\Pylineament"; Filename: "{app}\pylineament.exe"
Name: "{group}\Uninstall Pylineament"; Filename: "{uninstallexe}"
Name: "{autodesktop}\Pylineament"; Filename: "{app}\pylineament.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\pylineament.exe"; Description: "{cm:LaunchProgram,Pylineament}"; Flags: nowait postinstall skipifsilent
