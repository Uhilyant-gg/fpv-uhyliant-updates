# Віртуальна камера SSC30KQ у WSL (інструмент розробника, не частина станції).
#   powershell -ExecutionPolicy Bypass -File tools\virtual_camera\start.ps1            звичайний запуск
#   powershell -ExecutionPolicy Bypass -File tools\virtual_camera\start.ps1 -Fresh     камера як після прошивки
param(
    [switch]$Fresh,
    [string]$Distro = ""
)

$ErrorActionPreference = "Stop"
$tools = Split-Path -Parent $PSScriptRoot
$root = Split-Path -Parent $tools

if (-not $Distro) {
    $names = (wsl.exe -l -q) -replace "`0", "" | Where-Object { $_ -match "^Ubuntu" }
    $Distro = @($names)[0]
}
if (-not $Distro) {
    Write-Host "Потрібен WSL з Ubuntu: wsl --install -d Ubuntu" -ForegroundColor Red
    exit 1
}

# 1. Агент камери: ARM-збірка (її станція ставить на камеру) і x86-64 (вона працює у віртуальній камері).
python -c "import ziglang" 2>$null
if ($LASTEXITCODE -ne 0) { python -m pip install --quiet ziglang }
python (Join-Path $tools "build_agent.py")
python (Join-Path $tools "build_agent.py") --x86
if ($LASTEXITCODE -ne 0) { Write-Host "Не вдалося зібрати агента" -ForegroundColor Red; exit 1 }
# ZeroTier 1.14.2 для камери (станція ставить його сама; один раз, кілька хвилин).
python (Join-Path $tools "build_zerotier.py")
if ($LASTEXITCODE -ne 0) { Write-Host "Не вдалося зібрати ZeroTier для камери" -ForegroundColor Red; exit 1 }

# 2. У WSL потрібні python3-paramiko і qemu-user-static (ARM-програми станції на камері; busybox камера бере сама).
wsl.exe -d $Distro -u root -- sh -c "python3 -c 'import paramiko' 2>/dev/null && command -v qemu-arm-static >/dev/null || (apt-get update -q && DEBIAN_FRONTEND=noninteractive apt-get install -y -q python3-paramiko qemu-user-static)"

# 3. Камера: консоль у цьому вікні («допомога» — список команд, «вихід» — вимкнути).
$wslTools = (wsl.exe -d $Distro wslpath -a ($tools -replace "\\", "/")).Trim()
$extra = if ($Fresh) { "--fresh" } else { "" }
wsl.exe -d $Distro -u root -- sh -c "cd '$wslTools' && exec python3 -m virtual_camera $extra"
