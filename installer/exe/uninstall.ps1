# NOTE4 移动工作助手：卸载（从「设置 > 应用」或开始菜单里的「卸载 NOTE4 移动工作助手」运行）。
# 停掉后端，去掉 Claude Code 钩子、自启动、快捷方式、防火墙规则和卸载登记。
# 数据在共用的数据文件夹里（Ubuntu 那边也在用），会问要不要一起删；默认留着。快速启动不会自动打开。
param([switch]$RemoveData, [switch]$KeepData, [switch]$Quiet)
$ErrorActionPreference = 'Continue'
$AppName = 'NOTE4 移动工作助手'
$Dest = $PSScriptRoot
$server = Join-Path $Dest 'server'
$py = Join-Path $Dest 'python\python.exe'
$Data = ''
try { $Data = (Get-Content (Join-Path $Dest 'install.json') -Raw | ConvertFrom-Json).data } catch {}
Add-Type -AssemblyName System.Windows.Forms

if (-not $RemoveData -and -not $KeepData) {
    $where = if ($Data) { "`n（$Data，Ubuntu 那边也在用这个文件夹）" } else { '' }
    $answer = [System.Windows.Forms.MessageBox]::Show(
        "要卸载 $AppName 吗？`n`n点「是」：卸载，保留数据（待办、备忘录、设置和 key）$where`n点「否」：卸载，连数据一起删掉`n点「取消」：不卸载",
        $AppName, 'YesNoCancel', 'Question')
    if ($answer -eq 'Cancel') { exit 0 }
    $RemoveData = $answer -eq 'No'
}

Get-CimInstance Win32_Process -Filter "Name='pythonw.exe' OR Name='python.exe'" -ErrorAction SilentlyContinue |
    Where-Object { $_.CommandLine -and $_.CommandLine.Contains($Dest) -and $_.CommandLine.Contains('run_server.py') } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
Start-Sleep -Seconds 1

if (Test-Path $py) {
    Push-Location $server
    try { & $py -m app.hooks_setup uninstall } finally { Pop-Location }
}
foreach ($f in @((Join-Path ([Environment]::GetFolderPath('Startup')) "$AppName.lnk"),
                 (Join-Path ([Environment]::GetFolderPath('Desktop')) "$AppName.url"),
                 (Join-Path ([Environment]::GetFolderPath('Programs')) $AppName))) {
    if (Test-Path $f) { Remove-Item $f -Recurse -Force }
}
if (Get-NetFirewallRule -DisplayName 'NOTE4 Mobile*' -ErrorAction SilentlyContinue) {
    try {
        Start-Process powershell -Verb RunAs -Wait -ArgumentList '-NoProfile', '-Command', "Remove-NetFirewallRule -DisplayName 'NOTE4 Mobile*'"
    } catch { Write-Warning "防火墙规则没删（取消了管理员确认）" }
}
Remove-Item 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\NOTE4Mobile' -Recurse -Force -ErrorAction SilentlyContinue

# 只删带标记文件的数据文件夹，免得 install.json 被改过时误删别的东西
if ($RemoveData -and $Data -and (Test-Path (Join-Path $Data '.note4-data'))) {
    Remove-Item $Data -Recurse -Force -ErrorAction SilentlyContinue
}
Set-Location $env:TEMP
Remove-Item $Dest -Recurse -Force -ErrorAction SilentlyContinue
$done = if ($RemoveData) { '已卸载，数据也删掉了。' } elseif ($Data) { "已卸载。数据留在 $Data（重新安装、或者 Ubuntu 那边会接着用）" } else { '已卸载。' }
if ($Quiet) { Write-Host $done } else { [System.Windows.Forms.MessageBox]::Show($done, $AppName) | Out-Null }
