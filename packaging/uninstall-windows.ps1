# Removal of the program: what the station had set up in Windows itself (the uninstaller, FPV-Uhyliant.iss, runs it).
#   -Look   changes nothing and needs no rights: 0 = nothing to remove, 10 = something is there, 20 = a station is open
#   without it (as administrator, one Windows question): removes it; 0 = done, 30 = something stayed
# Only things with the station's own names go (src/app/wireguard_hub.py and firewall_rule.py make them). Flights,
# recordings, settings and this PC's tunnel key stay: with the key a station installed again finds its cameras as they
# are. The program WireGuard stays too: the person may use it for something else.
# ASCII only: Windows PowerShell 5.1 reads a file without a mark in the PC's own code page.
param([string]$Program, [switch]$Look)
$ErrorActionPreference = 'Stop'
# The uninstaller is a 32-bit program, and a 32-bit PowerShell sees another "Program Files".
if ([Environment]::Is64BitOperatingSystem -and -not [Environment]::Is64BitProcess) {
  $more = @()
  if ($Look) { $more = @('-Look') }
  & "$env:windir\Sysnative\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -NonInteractive -ExecutionPolicy Bypass -File $PSCommandPath -Program $Program @more
  exit $LASTEXITCODE
}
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
  return $false
}

function Get-OwnRules {
  # By the name and by the program: the same name may belong to a station in another folder.
  foreach ($name in 'FPV Uhyliant - camera flashing (TFTP)', 'FPV Uhyliant - camera video (UDP)') {
    Get-NetFirewallRule -DisplayName $name -ErrorAction SilentlyContinue |
      Where-Object { ($_ | Get-NetFirewallApplicationFilter).Program -eq $Program }
  }
}

function Get-TunnelRules {
  foreach ($name in 'FPV Uhyliant WireGuard', 'FPV Uhyliant WireGuard group') {
    Get-NetFirewallRule -DisplayName $name -ErrorAction SilentlyContinue
  }
}

$tunnel = -not (Test-OthersTunnel)
if ($Look) {
  if (Get-OwnRules) { exit 10 }
  if ($tunnel) {
    if (Get-Service -Name $service -ErrorAction SilentlyContinue) { exit 10 }
    if (Get-ScheduledTask -TaskName $task -ErrorAction SilentlyContinue) { exit 10 }
    if (Test-Path -LiteralPath $safe) { exit 10 }
    if (Get-TunnelRules) { exit 10 }
  }
  exit 0
}

$script:left = 0
function Invoke-Step([scriptblock]$Step) { try { & $Step } catch { $script:left = 30 } }

Invoke-Step { Get-OwnRules | ForEach-Object { $_ | Remove-NetFirewallRule } }
if ($tunnel) {
  # The task first: it would build the tunnel again.
  Invoke-Step { if (Get-ScheduledTask -TaskName $task -ErrorAction SilentlyContinue) { Unregister-ScheduledTask -TaskName $task -Confirm:$false } }
  Invoke-Step {
    if (Get-Service -Name $service -ErrorAction SilentlyContinue) {
      Start-Process -FilePath (Join-Path $env:ProgramFiles 'WireGuard\wireguard.exe') -ArgumentList '/uninstalltunnelservice', 'uhhub' -Wait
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
exit $script:left
