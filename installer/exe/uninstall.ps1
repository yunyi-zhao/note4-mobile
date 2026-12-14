# NOTE4 工作助手：卸载（从「设置 > 应用」或开始菜单里的「卸载 NOTE4 工作助手」运行）。
# 停掉后端，去掉 Claude Code 钩子、自启动、快捷方式、防火墙规则和卸载登记。数据（待办、备忘、设置里的 key）会问要不要一起删。
param([switch]$RemoveData, [switch]$KeepData, [switch]$Quiet)
$ErrorActionPreference = 'Continue'
$Dest = $PSScriptRoot
$server = Join-Path $Dest 'server'
$py = Join-Path $Dest 'python\python.exe'
Add-Type -AssemblyName System.Windows.Forms

if (-not $RemoveData -and -not $KeepData) {
    $answer = [System.Windows.Forms.MessageBox]::Show(
        "要卸载 NOTE4 工作助手吗？`n`n点「是」：卸载，保留数据（待办、备忘录、设置和 key，重新安装会接着用）`n点「否」：卸载，连数据一起删掉`n点「取消」：不卸载",
        'NOTE4 工作助手', 'YesNoCancel', 'Question')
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
foreach ($f in @((Join-Path ([Environment]::GetFolderPath('Startup')) 'NOTE4 工作助手.lnk'),
                 (Join-Path ([Environment]::GetFolderPath('Desktop')) 'NOTE4 工作助手.url'),
                 (Join-Path ([Environment]::GetFolderPath('Programs')) 'NOTE4 工作助手'))) {
    if (Test-Path $f) { Remove-Item $f -Recurse -Force }
}
if (Get-NetFirewallRule -DisplayName 'NOTE4 Work*' -ErrorAction SilentlyContinue) {
    try {
        Start-Process powershell -Verb RunAs -Wait -ArgumentList '-NoProfile', '-Command', "Remove-NetFirewallRule -DisplayName 'NOTE4 Work*'"
    } catch { Write-Warning "防火墙规则没删（取消了管理员确认）" }
}
Remove-Item 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\NOTE4Work' -Recurse -Force -ErrorAction SilentlyContinue

if ($RemoveData) {
    Remove-Item $Dest -Recurse -Force -ErrorAction SilentlyContinue
} else {
    Get-ChildItem $Dest -Force | Where-Object { $_.Name -ne 'server' } | Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
    Get-ChildItem $server -Force -ErrorAction SilentlyContinue | Where-Object { $_.Name -ne 'data' } |
        Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
}
$done = if ($RemoveData) { '已卸载，数据也删掉了。' } else { "已卸载。数据留在 $server\data" }
if ($Quiet) { Write-Host $done } else { [System.Windows.Forms.MessageBox]::Show($done, 'NOTE4 工作助手') | Out-Null }
