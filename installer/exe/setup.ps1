# NOTE4 工作助手安装程序（NOTE4WorkSetup.exe 解压后运行的就是这个脚本；不用联网，Python 和依赖都在 payload.zip 里）。
# 再运行一次新版本 = 升级，数据（server\data）保留。
#
#   -Dest <目录>    装到哪（默认 %LOCALAPPDATA%\NOTE4Work）
#   -Port 8780      后端端口
#   -NoHooks -NoFirewall -NoAutostart -NoStart -NoRegister -NoBrowser   跳过对应步骤（测试用）
param([string]$Dest = (Join-Path $env:LOCALAPPDATA 'NOTE4Work'), [int]$Port = 8780,
      [switch]$NoHooks, [switch]$NoFirewall, [switch]$NoAutostart, [switch]$NoStart, [switch]$NoRegister,
      [switch]$NoBrowser)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$Host.UI.RawUI.WindowTitle = 'NOTE4 工作助手 安装'
Add-Type -AssemblyName System.IO.Compression.FileSystem

$here = $PSScriptRoot
$payload = Join-Path $here 'payload.zip'
$server = Join-Path $Dest 'server'
$py = Join-Path $Dest 'python\python.exe'
$pyw = Join-Path $Dest 'python\pythonw.exe'
$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator)

function Step($text) { Write-Host "`n== $text" -ForegroundColor Cyan }
function Fail($text) { Write-Host "`n安装失败：$text" -ForegroundColor Red; exit 1 }

Write-Host "NOTE4 工作助手：监控这台电脑上的 Claude Code，加上工作计划、提醒和备忘录。" -ForegroundColor Green
Write-Host "安装到 $Dest"
if (-not (Test-Path $payload)) { Fail "找不到 payload.zip" }

Step "停掉正在运行的旧版本（如果有）"
$old = Get-CimInstance Win32_Process -Filter "Name='pythonw.exe' OR Name='python.exe'" -ErrorAction SilentlyContinue |
    Where-Object { $_.CommandLine -and $_.CommandLine.Contains($Dest) -and $_.CommandLine.Contains('run_server.py') }
foreach ($p in $old) { Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue; Write-Host "已停止 PID $($p.ProcessId)" }
if ($old) { Start-Sleep -Seconds 1 }

Step "解压程序（含 Python 3.12 和全部依赖）"
$tmp = Join-Path $env:TEMP ("note4work-" + [guid]::NewGuid().ToString('N'))
try {
    [System.IO.Compression.ZipFile]::ExtractToDirectory($payload, $tmp)
    New-Item -ItemType Directory -Force $Dest | Out-Null
    # python 整个换掉（删掉旧版本多出来的文件）；server 保留 data
    robocopy (Join-Path $tmp 'python') (Join-Path $Dest 'python') /MIR /NFL /NDL /NJH /NJS /NP | Out-Null
    if ($LASTEXITCODE -ge 8) { Fail "复制 Python 失败（robocopy $LASTEXITCODE）" }
    robocopy (Join-Path $tmp 'server') $server /MIR /XD data /NFL /NDL /NJH /NJS /NP | Out-Null
    if ($LASTEXITCODE -ge 8) { Fail "复制程序失败（robocopy $LASTEXITCODE）" }
    Copy-Item (Join-Path $tmp 'uninstall.ps1') $Dest -Force
    Copy-Item (Join-Path $tmp 'version.txt') $Dest -Force
    $global:LASTEXITCODE = 0
} finally {
    Remove-Item $tmp -Recurse -Force -ErrorAction SilentlyContinue
}
$version = (Get-Content (Join-Path $Dest 'version.txt') -Raw).Trim()
& $py -c "import fastapi, uvicorn, PIL, numpy, serial, zeroconf; print('Python OK')"
if ($LASTEXITCODE -ne 0) { Fail "自带的 Python 跑不起来" }

if (-not $NoHooks) {
    Step "Claude Code 状态钩子（~\.claude\settings.json，只加我们那几条，原文件先备份）"
    Push-Location $server
    try { & $py -m app.hooks_setup install --port $Port } finally { Pop-Location }
    if ($LASTEXITCODE -ne 0) { Fail "写钩子失败" }
}

if (-not $NoFirewall) {
    Step "防火墙放行端口 $Port（只放行同一局域网，设备要连进来）"
    if (Get-NetFirewallRule -DisplayName "NOTE4 Work $Port" -ErrorAction SilentlyContinue) {
        Write-Host "已经放行过了"
    } else {
        $cmd = "New-NetFirewallRule -DisplayName 'NOTE4 Work $Port' -Direction Inbound -Protocol TCP -LocalPort $Port -Action Allow -Profile Any -RemoteAddress LocalSubnet | Out-Null; " +
               "if (-not (Get-NetFirewallRule -DisplayName 'NOTE4 Work mDNS' -ErrorAction SilentlyContinue)) { New-NetFirewallRule -DisplayName 'NOTE4 Work mDNS' -Direction Inbound -Protocol UDP -LocalPort 5353 -Action Allow -Profile Any -RemoteAddress LocalSubnet | Out-Null }"
        try {
            if ($isAdmin) { Invoke-Expression $cmd }
            else {
                Write-Host "会弹出一个管理员确认，点「是」。"
                Start-Process powershell -Verb RunAs -Wait -ArgumentList '-NoProfile', '-ExecutionPolicy', 'Bypass', '-Command', $cmd
            }
        } catch {
            Write-Warning "没有放行防火墙（取消了管理员确认？）。设备会连不上这台电脑；可以再运行一次安装程序。"
        }
        if (Get-NetFirewallRule -DisplayName "NOTE4 Work $Port" -ErrorAction SilentlyContinue) { Write-Host "已放行" }
    }
}

$shell = New-Object -ComObject WScript.Shell
$lnk = Join-Path ([Environment]::GetFolderPath('Startup')) 'NOTE4 工作助手.lnk'
if (-not $NoAutostart) {
    Step "登录后自动在后台运行"
    $s = $shell.CreateShortcut($lnk)
    $s.TargetPath = $pyw
    $s.Arguments = "`"$server\run_server.py`" --port $Port"
    $s.WorkingDirectory = $server
    $s.IconLocation = "$server\assets\note4.ico"
    $s.Description = 'NOTE4 工作助手后端'
    $s.Save()
    Write-Host $lnk
}

if (-not $NoRegister) {
    Step "开始菜单、桌面快捷方式和「应用」里的卸载项"
    $menu = Join-Path ([Environment]::GetFolderPath('Programs')) 'NOTE4 工作助手'
    New-Item -ItemType Directory -Force $menu | Out-Null
    $web = "[InternetShortcut]`r`nURL=http://127.0.0.1:$Port/`r`nIconFile=$server\assets\note4.ico`r`nIconIndex=0`r`n"
    Set-Content -Path (Join-Path $menu 'NOTE4 工作助手.url') -Value $web -Encoding Unicode
    Set-Content -Path (Join-Path ([Environment]::GetFolderPath('Desktop')) 'NOTE4 工作助手.url') -Value $web -Encoding Unicode
    $pair = "[InternetShortcut]`r`nURL=http://127.0.0.1:$Port/pair`r`nIconFile=$server\assets\note4.ico`r`nIconIndex=0`r`n"
    Set-Content -Path (Join-Path $menu '配对设备.url') -Value $pair -Encoding Unicode
    $u = $shell.CreateShortcut((Join-Path $menu '卸载 NOTE4 工作助手.lnk'))
    $u.TargetPath = 'powershell.exe'
    $u.Arguments = "-NoProfile -ExecutionPolicy Bypass -File `"$Dest\uninstall.ps1`""
    $u.IconLocation = "$server\assets\note4.ico"
    $u.Save()
    $key = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\NOTE4Work'
    New-Item -Path $key -Force | Out-Null
    $size = [int]((Get-ChildItem $Dest -Recurse -File -ErrorAction SilentlyContinue | Measure-Object Length -Sum).Sum / 1KB)
    $props = @{
        DisplayName = 'NOTE4 工作助手'; DisplayVersion = $version; Publisher = 'NOTE4'; InstallLocation = $Dest
        DisplayIcon = "$server\assets\note4.ico"; NoModify = 1; NoRepair = 1; EstimatedSize = $size
        UninstallString = "powershell.exe -NoProfile -ExecutionPolicy Bypass -File `"$Dest\uninstall.ps1`""
        InstallDate = (Get-Date -Format 'yyyyMMdd'); Port = $Port
    }
    foreach ($k in $props.Keys) {
        $type = if ($props[$k] -is [int]) { 'DWord' } else { 'String' }
        New-ItemProperty -Path $key -Name $k -Value $props[$k] -PropertyType $type -Force | Out-Null
    }
    Write-Host "已登记（设置 > 应用 里能卸载）"
}

if (-not $NoStart) {
    Step "启动"
    if ($isAdmin -and -not $NoAutostart) {
        Start-Process explorer.exe -ArgumentList "`"$lnk`""   # 用资源管理器打开快捷方式：后端不以管理员身份运行
    } else {
        Start-Process -FilePath $pyw -ArgumentList "`"$server\run_server.py`"", '--port', $Port -WorkingDirectory $server
    }
    $ok = $false
    for ($i = 0; $i -lt 60; $i++) {
        Start-Sleep -Milliseconds 500
        try { Invoke-RestMethod "http://127.0.0.1:$Port/healthz" -TimeoutSec 2 | Out-Null; $ok = $true; break } catch {}
    }
    if (-not $ok) { Fail "后端没起来，看日志：$server\data\server.log" }
    Write-Host "后端在运行：http://127.0.0.1:$Port" -ForegroundColor Green
    Write-Host ""
    Write-Host "接下来："
    Write-Host "  1. 网页「设置」里填 AI 和语音的 key、天气地点；想用语音开 Claude Code 就填项目文件夹。"
    Write-Host "  2. 用 USB 线把设备插到这台电脑上，在「配对设备」页点「配对」。"
    if (-not $NoBrowser) { Start-Process "http://127.0.0.1:$Port/pair" }
}
Write-Host "`n安装完成（版本 $version）。" -ForegroundColor Green
