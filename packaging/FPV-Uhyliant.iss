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
Source: "uninstall-windows.ps1"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\dist\FPV-Uhyliant\*"; DestDir: "{app}\app\current"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\FPV Uhyliant"; Filename: "{app}\{#MyLauncher}"; WorkingDir: "{app}"; IconFilename: "{app}\app\current\FPV-Uhyliant.exe"; AppUserModelID: "Uhilyant.FPVUhyliant.Station"
Name: "{autodesktop}\FPV Uhyliant"; Filename: "{app}\{#MyLauncher}"; WorkingDir: "{app}"; IconFilename: "{app}\app\current\FPV-Uhyliant.exe"; AppUserModelID: "Uhilyant.FPVUhyliant.Station"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyLauncher}"; Description: "Запустити FPV Uhyliant"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; Only the program itself: updates replace app\current, so the installer's own list of files does not know them all.
Type: filesandordirs; Name: "{app}\app"
; The packages an update was made from (updater_install.py copies them here).
Type: filesandordirs; Name: "{app}\updates"

[Code]
// What the station set up in Windows itself (its tunnel, the task, the firewall rules) is removed by
// uninstall-windows.ps1. The pilot's flights, recordings and settings are never touched; the last window says where they are.
var
  WindowsPart: Integer;

function WindowsPartOf(const Look: Boolean): Integer;
var
  PowerShell, Params: String;
  Code: Integer;
begin
  Result := -1;
  PowerShell := ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe');
  Params := '-NoProfile -NonInteractive -ExecutionPolicy Bypass -File "' +
    ExpandConstant('{app}\uninstall-windows.ps1') + '" -Program "' +
    ExpandConstant('{app}\app\current\FPV-Uhyliant.exe') + '" -Data "' + ExpandConstant('{localappdata}\FPV-Uhyliant') + '"';
  if Look then
  begin
    if Exec(PowerShell, Params + ' -Look', '', SW_HIDE, ewWaitUntilTerminated, Code) then
      Result := Code;
  end
  else
  begin
    if ShellExec('runas', PowerShell, Params, '', SW_HIDE, ewWaitUntilTerminated, Code) then
      Result := Code;
  end;
end;

function InitializeUninstall(): Boolean;
begin
  WindowsPart := WindowsPartOf(True);
  Result := WindowsPart <> 20;
  if not Result then
    SuppressibleMsgBox('Станція зараз відкрита на цьому ПК. Закрийте її й видаліть програму ще раз.', mbError, MB_OK, IDOK);
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Text: String;
begin
  if (CurUninstallStep = usUninstall) and (WindowsPart <> 0) and (WindowsPart <> 40) then
  begin
    SuppressibleMsgBox('Зараз Windows попросить дозволу: станція прибере те, що сама там налаштувала. Натисніть «Так».', mbInformation, MB_OK, IDOK);
    WindowsPart := WindowsPartOf(False);
  end;
  if CurUninstallStep = usPostUninstall then
  begin
    Text := 'Польоти й налаштування станції залишено в теці ' + ExpandConstant('{localappdata}\FPV-Uhyliant') +
      '. Записи відео теж на місці. Програму WireGuard, якщо вона вже не потрібна, видаліть окремо.';
    if WindowsPart = 40 then
      Text := 'Тунель WireGuard залишено: через нього може літати інша станція, на цьому ПК або з вашої групи. Роботі ПК він не заважає.' + #13#10#13#10 + Text
    else if WindowsPart <> 0 then
      Text := 'Тунель WireGuard або правила брандмауера станції прибрано не повністю: Windows не дала цього зробити.' + #13#10#13#10 + Text;
    SuppressibleMsgBox(Text, mbInformation, MB_OK, IDOK);
  end;
end;
