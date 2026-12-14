# 启动冰箱管家后端：监听 0.0.0.0:8780（设备和手机在局域网里访问），本机浏览器打开 http://127.0.0.1:8780
param([switch]$NoBrowser, [int]$Port = 8780)
$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$py = Join-Path $root '.venv\Scripts\python.exe'
if (-not (Test-Path $py)) { throw "Python venv not found at $py (see README: 安装)" }
$busy = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
if ($busy) {
    $owner = (Get-Process -Id $busy.OwningProcess -ErrorAction SilentlyContinue).ProcessName
    throw "Port $Port is already in use by '$owner' (PID $($busy.OwningProcess))."
}
$rule = Get-NetFirewallRule -DisplayName "NOTE4 Fridge $Port" -ErrorAction SilentlyContinue
if (-not $rule) {
    Write-Warning "Windows 防火墙还没放行端口 $Port，设备和手机会连不上。用管理员权限运行一次 .\allow-firewall.ps1 -Port $Port"
}
$env:PYTHONUTF8 = '1'
$env:FRIDGE_PORT = "$Port"
if (-not $NoBrowser) { Start-Job { param($p) Start-Sleep 2; Start-Process "http://127.0.0.1:$p" } -ArgumentList $Port | Out-Null }
Push-Location $root
try { & $py -m uvicorn app.main:app --host 0.0.0.0 --port $Port } finally { Pop-Location }
