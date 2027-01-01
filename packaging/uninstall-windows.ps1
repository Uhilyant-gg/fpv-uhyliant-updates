# Removal of the program: what the station had set up in Windows itself (the uninstaller, FPV-Uhyliant.iss, runs it).
#   -Look   changes nothing and needs no rights: 0 = nothing to remove, 10 = something is there, 20 = a station is open,
#           40 = only a tunnel that somebody else may use: it stays, 50 = such a tunnel and something to remove
#   without it (as administrator, one Windows question): removes it; 0 = done, 30 = something stayed, 40 = done, but
#           that tunnel was left, 70 = that tunnel was left and something else stayed
#   -Data   this station's own data folder: its books of cameras tell whose the tunnel is
#   -Limit  seconds after which it is ended, whatever it waits for: the uninstaller always goes on
# Only things with the station's own names go (src/app/wireguard_hub.py and firewall_rule.py make them). Flights,
# recordings, settings and this PC's tunnel key stay: with the key a station installed again finds its cameras as they
# are. The program WireGuard stays too: the person may use it for something else.
# ASCII only: Windows PowerShell 5.1 reads a file without a mark in the PC's own code page.
param([string]$Program, [string]$Data, [switch]$Look, [int]$Limit = 120)
$ErrorActionPreference = 'Stop'
# The uninstaller is a 32-bit program, and a 32-bit PowerShell sees another "Program Files".
if ([Environment]::Is64BitOperatingSystem -and -not [Environment]::Is64BitProcess) {
  # The very text that runs here goes on, not the file: as administrator only this text was checked (FPV-Uhyliant.iss).
  $env:FPV_TEXT, $env:FPV_PROGRAM, $env:FPV_DATA = $MyInvocation.MyCommand.ScriptBlock.ToString(), $Program, $Data
  $env:FPV_LOOK = if ($Look) { '1' } else { '' }
  & "$env:windir\Sysnative\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -NonInteractive -ExecutionPolicy Bypass -Command '& ([scriptblock]::Create($env:FPV_TEXT)) -Program $env:FPV_PROGRAM -Data $env:FPV_DATA -Look:([bool]$env:FPV_LOOK)'
  exit $LASTEXITCODE
}
# A second PowerShell waits for this one and ends it after the limit; it goes by itself when this one is done.
try {
  $watch = New-Object Diagnostics.ProcessStartInfo "$env:windir\System32\WindowsPowerShell\v1.0\powershell.exe"
  $began = [Diagnostics.Process]::GetCurrentProcess().StartTime.Ticks
  $watch.Arguments = "-NoProfile -NonInteractive -Command `"`$p = Get-Process -Id $PID; if (`$p.StartTime.Ticks -eq $began -and -not `$p.WaitForExit($($Limit * 1000))) { `$p.Kill() }`""
  $watch.UseShellExecute, $watch.WindowStyle = $true, 'Hidden'
  [void][Diagnostics.Process]::Start($watch)
} catch { }
# A station that is open may fly over the tunnel: another Windows account's one too.
if (Get-Process -Name 'FPV-Uhyliant', 'FPV-Uhyliant-Update' -ErrorAction SilentlyContinue) { exit 20 }

$task = 'FPV Uhyliant WireGuard'
$service = 'WireGuardTunnel$uhhub'
$safe = Join-Path $env:ProgramFiles 'FPV-Uhyliant WireGuard'
$root = Join-Path $env:ProgramData 'FPV-Uhyliant'
$base = Join-Path $root 'wireguard'
$state = Join-Path $base 'state'

function Test-OthersTunnel {
  # Set up by a trial station, which marks its version so; or a station flies over it this very moment.
  $version = Get-Content -Raw -LiteralPath (Join-Path $state 'version.txt') -ErrorAction SilentlyContinue
  if ("$version" -like '*-trial-*') { return $true }
  $signs = @(Get-ChildItem -Path (Join-Path $base 'request') -Filter 'flying-*' -ErrorAction SilentlyContinue)
  if ($signs | Where-Object { $_.LastWriteTime -gt (Get-Date).AddSeconds(-15) }) { return $true }
  # The station of another Windows account: the tunnel is one for the whole PC.
  $profiles = Get-ItemProperty -Path 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\ProfileList\*' -ErrorAction SilentlyContinue
  foreach ($p in $profiles) {
    if (-not $p.ProfileImagePath) { continue }
    $other = Join-Path $p.ProfileImagePath 'AppData\Local\Programs\FPV Uhyliant\app\current\FPV-Uhyliant.exe'
    if ($other -ne $Program -and (Test-Path -LiteralPath $other -ErrorAction SilentlyContinue)) { return $true }
  }
  # A trial station beside it, or a station in another folder: an older trial's tunnel bears no mark of its own.
  foreach ($p in $profiles) {
    if ($p.ProfileImagePath -and (Test-Path -LiteralPath (Join-Path $p.ProfileImagePath 'AppData\Local\FPV-Uhyliant-Trial') -ErrorAction SilentlyContinue)) { return $true }
  }
  foreach ($other in (Get-StationRules | Get-NetFirewallApplicationFilter).Program) {
    if ($other -and $other -ne $Program -and $other -like '*\*' -and (Test-Path -LiteralPath $other -ErrorAction SilentlyContinue)) { return $true }
  }
  return $false
}

function Test-OwnTunnel {
  # Nothing says who set a tunnel up, so it is this station's only when it holds somebody and every one of them is in
  # this station's own books. Not known = not removed: a drone of another station may be flown over it.
  if (Test-OthersTunnel) { return $false }
  $list = @(Get-Content -LiteralPath (Join-Path $base 'request\peers.txt') -ErrorAction SilentlyContinue)
  # A group's hub: a member station elsewhere flies over this PC, and its picture and controls would go.
  if ($list -match '^peer \S+ 10\.47\.0\.') { return $false }
  # The station's own check from outside is a peer as well (wireguard_hub.PROBE_IP): in no book, and nobody's.
  $script:probe = @($list | ForEach-Object { if ($_ -match '^peer ([A-Za-z0-9+/]{43}=) 10\.47\.255\.254$') { $Matches[1] } })
  $keys = @()
  foreach ($line in $list) {
    if ($line -notmatch '^(peer|hub|join|cam|lobby) ') { continue }
    if ($line -notmatch '^(peer|hub|cam|lobby) ([A-Za-z0-9+/]{43}=)( |$)') { return $false }
    if ($script:probe -notcontains $Matches[2]) { $keys += $Matches[2] }
  }
  if (-not $keys -or -not $Data -or -not (Test-Path -LiteralPath $Data)) { return $false }
  $script:books = @(Get-ChildItem -LiteralPath $Data -Recurse -File -ErrorAction SilentlyContinue |
    Where-Object { 'wireguard-peers.json', 'wireguard-group-peers.json', 'wireguard-group.json', 'wireguard-lobby.json', 'direct-tunnels.json' -contains $_.Name } |
    ForEach-Object { Get-Content -Raw -LiteralPath $_.FullName -ErrorAction SilentlyContinue }) -join ' '
  foreach ($key in $keys) { if (-not $script:books.Contains($key)) { return $false } }
  return $true
}

function Test-QuietTunnel {
  # Nobody has been heard over it for 3 minutes (a live peer shakes hands every 2). Only an administrator is told, and
  # what cannot be told counts as somebody: a drone may be in the air.
  if (-not (Get-Service -Name $service -ErrorAction SilentlyContinue)) { return $true }
  try {
    $said = @(& (Join-Path $env:ProgramFiles 'WireGuard\wg.exe') show uhhub latest-handshakes)
    if ($LASTEXITCODE -ne 0 -or -not $said) { return $false }
  } catch { return $false }
  $now = [DateTimeOffset]::UtcNow.ToUnixTimeSeconds()
  foreach ($line in $said) {
    if ($line -notmatch '^([A-Za-z0-9+/]{43}=)\s+(\d+)$') { return $false }
    $key, $at = $Matches[1], [long]$Matches[2]
    if ($script:probe -contains $key) { continue }
    # The books and not the list: a minute after every list the station takes the direct cameras out of it.
    if (-not $script:books.Contains($key) -or $at -gt $now - 180) { return $false }
  }
  return $true
}

function Get-StationRules {
  foreach ($name in 'FPV Uhyliant - camera flashing (TFTP)', 'FPV Uhyliant - camera video (UDP)') {
    Get-NetFirewallRule -DisplayName $name -ErrorAction SilentlyContinue
  }
}

function Get-OwnRules {
  # By the name and by the program: the same name may belong to a station in another folder.
  Get-StationRules | Where-Object { ($_ | Get-NetFirewallApplicationFilter).Program -eq $Program }
}

function Get-TunnelRules {
  foreach ($name in 'FPV Uhyliant WireGuard', 'FPV Uhyliant WireGuard group') {
    Get-NetFirewallRule -DisplayName $name -ErrorAction SilentlyContinue
  }
}

function Test-Tunnel {
  [bool]((Get-Service -Name $service -ErrorAction SilentlyContinue) -or
    (Get-ScheduledTask -TaskName $task -ErrorAction SilentlyContinue) -or
    (Test-Path -LiteralPath $safe) -or (Get-TunnelRules))
}

$script:probe = @()
$script:books = ''
$tunnel = (Test-OwnTunnel) -and ($Look -or (Test-QuietTunnel))
$others = -not $tunnel -and (Test-Tunnel)
if ($Look) {
  if ((Get-OwnRules) -or ($tunnel -and (Test-Tunnel))) { if ($others) { exit 50 } else { exit 10 } }
  if ($others) { exit 40 }
  exit 0
}

$script:left = 0
function Invoke-Step([scriptblock]$Step) { try { & $Step } catch { $script:left = 30 } }

$script:rules = @()
Invoke-Step { $script:rules = @(Get-OwnRules) }
foreach ($rule in $script:rules) { Invoke-Step { $rule | Remove-NetFirewallRule } }
if ($tunnel) {
  # The task first: it would build the tunnel again.
  Invoke-Step { if (Get-ScheduledTask -TaskName $task -ErrorAction SilentlyContinue) { Unregister-ScheduledTask -TaskName $task -Confirm:$false } }
  Invoke-Step {
    if (Get-Service -Name $service -ErrorAction SilentlyContinue) {
      $run = Start-Process -FilePath (Join-Path $env:ProgramFiles 'WireGuard\wireguard.exe') -ArgumentList '/uninstalltunnelservice', 'uhhub' -PassThru
      [void]$run.WaitForExit(30000)
      for ($i = 0; $i -lt 40 -and (Get-Service -Name $service -ErrorAction SilentlyContinue); $i++) { Start-Sleep -Milliseconds 500 }
      if (Get-Service -Name $service -ErrorAction SilentlyContinue) { throw 'the tunnel stayed' }
    }
  }
  Invoke-Step { Get-TunnelRules | ForEach-Object { $_ | Remove-NetFirewallRule } }
  Invoke-Step { if (Test-Path -LiteralPath $safe) { Remove-Item -LiteralPath $safe -Recurse -Force } }
  # What says "the tunnel is set up": a station installed again must ask for the setup, not wait for a task that is gone.
  # By name and never through a link: the folders above may be somebody else's.
  Invoke-Step {
    $links = @($root, $base, $state, (Join-Path $base 'hub'), (Join-Path $base 'request')) | Where-Object {
      (Test-Path -LiteralPath $_) -and ([IO.File]::GetAttributes($_) -band [IO.FileAttributes]::ReparsePoint)
    }
    if ($links) { throw 'a link' }
    # ("request": where the stations up to 2.1.53 keep the same.)
    $names = @('hub\kind.txt', 'hub\address.txt')
    foreach ($d in 'state', 'request') { $names += 'version.txt', 'hub.pub', 'state.txt', 'address.txt' | ForEach-Object { "$d\$_" } }
    foreach ($name in $names) {
      $file = Join-Path $base $name
      if (Test-Path -LiteralPath $file) { Remove-Item -LiteralPath $file -Force }
    }
  }
}
if ($others) { if ($script:left) { exit 70 } else { exit 40 } }
exit $script:left
