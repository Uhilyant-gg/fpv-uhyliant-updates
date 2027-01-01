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
const
  WindowsSha = '{#GetSHA256OfFile(AddBackslash(SourcePath) + "uninstall-windows.ps1")}';
  // The script lies where any program of this user can write, so as administrator only the bytes of this very build run
  // (as the tunnel's setup does, wireguard_hub.py). $f the file, $h its SHA-256, $p the program, $d the station's data.
  Checked = '$b = [IO.File]::ReadAllBytes($f); if (([BitConverter]::ToString([Security.Cryptography.SHA256]::Create().ComputeHash($b)) -replace ''-'') -ne $h) { exit 15 }; & ([scriptblock]::Create([Text.Encoding]::ASCII.GetString($b))) -Program $p -Data $d';

var
  WindowsPart: Integer;
  TunnelStays: Boolean;

// PowerShell takes the curly quotes for plain ones too.
function Quoted(const S: String): String;
var
  I: Integer;
begin
  Result := '';
  for I := 1 to Length(S) do
  begin
    Result := Result + S[I];
    if (S[I] = '''') or ((Ord(S[I]) >= $2018) and (Ord(S[I]) <= $201B)) then
      Result := Result + S[I];
  end;
  Result := '''' + Result + '''';
end;

// The script's answer, see its head; -1 = it did not run or did not end in time. It ends itself after two minutes.
function WindowsPartOf(const Look: Boolean): Integer;
var
  PowerShell, Params, Script, Station, Data: String;
  Code: Integer;
begin
  Result := -1;
  PowerShell := ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe');
  Params := '-NoProfile -NonInteractive -ExecutionPolicy Bypass ';
  Script := ExpandConstant('{app}\uninstall-windows.ps1');
  Station := ExpandConstant('{app}\app\current\FPV-Uhyliant.exe');
  Data := ExpandConstant('{localappdata}\FPV-Uhyliant');
  if Look then
  begin
    Params := Params + '-File "' + Script + '" -Program "' + Station + '" -Data "' + Data + '" -Look';
    if Exec(PowerShell, Params, '', SW_HIDE, ewWaitUntilTerminated, Code) then
      Result := Code;
  end
  else
  begin
    Params := Params + '-Command "$f = ' + Quoted(Script) + '; $h = ' + Quoted(WindowsSha) + '; $p = ' + Quoted(Station) +
      '; $d = ' + Quoted(Data) + '; ' + Checked + '"';
    if ShellExec('runas', PowerShell, Params, '', SW_HIDE, ewWaitUntilTerminated, Code) then
      Result := Code;
  end;
end;

function StationOpen(): Boolean;
begin
  Result := WindowsPart = 20;
  if Result then
    SuppressibleMsgBox('Станція зараз відкрита на цьому ПК. Закрийте її й видаліть програму ще раз.', mbError, MB_OK, IDOK);
end;

function InitializeUninstall(): Boolean;
begin
  WindowsPart := WindowsPartOf(True);
  Result := not StationOpen();
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Text: String;
begin
  if CurUninstallStep = usUninstall then
  begin
    // Once more: a station may have been opened while the uninstaller waited for its answer.
    WindowsPart := WindowsPartOf(True);
    TunnelStays := (WindowsPart = 40) or (WindowsPart = 50);
    if (WindowsPart <> 0) and (WindowsPart <> 40) and (WindowsPart <> 20) then
    begin
      SuppressibleMsgBox('Зараз Windows попросить дозволу: станція прибере те, що сама там налаштувала. Натисніть «Так».', mbInformation, MB_OK, IDOK);
      WindowsPart := WindowsPartOf(False);
      TunnelStays := (WindowsPart = 40) or (WindowsPart = 70) or (TunnelStays and (WindowsPart <> 0));
    end;
    // Nothing is deleted yet: under an open station nothing will be.
    if StationOpen() then
      Abort;
  end;
  if CurUninstallStep = usPostUninstall then
  begin
    Text := 'Польоти й налаштування станції залишено в теці ' + ExpandConstant('{localappdata}\FPV-Uhyliant') +
      '. Записи відео теж на місці. Програму WireGuard, якщо вона вже не потрібна, видаліть окремо.';
    if (WindowsPart <> 0) and (WindowsPart <> 40) then
    begin
      if TunnelStays then
        Text := 'Правила брандмауера станції прибрано не повністю: Windows не дала цього зробити.' + #13#10#13#10 + Text
      else
        Text := 'Тунель WireGuard або правила брандмауера станції прибрано не повністю: Windows не дала цього зробити.' + #13#10#13#10 + Text;
    end;
    if TunnelStays then
      Text := 'Тунель WireGuard залишено: через нього може літати інша станція, на цьому ПК або з вашої групи. Роботі ПК він не заважає.' + #13#10#13#10 + Text;
    SuppressibleMsgBox(Text, mbInformation, MB_OK, IDOK);
  end;
end;
