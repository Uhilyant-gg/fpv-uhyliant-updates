#define MyAppName "FPV Uhyliant"
#ifndef MyAppVersion
  #define MyAppVersion "2.0.13"
#endif
#define MyAppPublisher "FPV Uhyliant"
#define MyLauncher "FPV-Uhyliant-Launcher.exe"

[Setup]
AppId={{B04099DB-F161-4C00-AE55-24B39D95744A}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
VersionInfoVersion={#MyAppVersion}
VersionInfoProductName={#MyAppName}
VersionInfoDescription={#MyAppName} installer
DefaultDirName={localappdata}\Programs\FPV Uhyliant
DefaultGroupName=FPV Uhyliant
DisableProgramGroupPage=yes
UsePreviousAppDir=no
OutputDir=..\installer-output
OutputBaseFilename=FPV-Uhyliant-Setup-{#MyAppVersion}
SetupIconFile=..\assets\fpv-uhyliant.ico
UninstallDisplayIcon={app}\app\current\FPV-Uhyliant.exe
Compression=lzma2/ultra64
SolidCompression=yes
LZMAUseSeparateProcess=yes
LZMANumBlockThreads=4
WizardStyle=modern
ArchitecturesAllowed=x64compatible
PrivilegesRequired=lowest
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "ukrainian"; MessagesFile: "compiler:Languages\Ukrainian.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Створити ярлик на робочому столі"; GroupDescription: "Додаткові ярлики:"

[Files]
Source: "..\dist\FPV-Uhyliant-Launcher\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\dist\FPV-Uhyliant-Update\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\dist\FPV-Uhyliant\*"; DestDir: "{app}\app\current"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\FPV Uhyliant"; Filename: "{app}\{#MyLauncher}"; WorkingDir: "{app}"; IconFilename: "{app}\app\current\FPV-Uhyliant.exe"; AppUserModelID: "Uhilyant.FPVUhyliant.Station"
Name: "{autodesktop}\FPV Uhyliant"; Filename: "{app}\{#MyLauncher}"; WorkingDir: "{app}"; IconFilename: "{app}\app\current\FPV-Uhyliant.exe"; AppUserModelID: "Uhilyant.FPVUhyliant.Station"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyLauncher}"; Description: "Запустити FPV Uhyliant"; Flags: nowait postinstall skipifsilent
