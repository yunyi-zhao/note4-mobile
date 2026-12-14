# 编译 NOTE4 移动工作助手的通用固件 → firmware\build-generic\note4_fridge.bin
#   .\tools\build_firmware.ps1
# 只编译，不刷机、不推送。版本号 = 编译时间（写进 firmware\version.txt，ESP-IDF 编进固件，设备随 X-Fw 报给后端，
# 后端只推比设备上新的）。ESP-IDF 环境脚本默认用墨水屏项目里那个，可以用环境变量 NOTE4_IDF_ENV 换。
$ErrorActionPreference = 'Stop'
foreach ($v in 'MSYSTEM', 'MSYSTEM_PREFIX', 'MINGW_PREFIX') { Remove-Item "Env:$v" -ErrorAction SilentlyContinue }
$idfEnv = if ($env:NOTE4_IDF_ENV) { $env:NOTE4_IDF_ENV } else { Join-Path $env:USERPROFILE 'Desktop\My Projects\墨水屏\tools\idf-env.ps1' }
. $idfEnv
$fw = Join-Path (Split-Path $PSScriptRoot -Parent) 'firmware'
$version = Get-Date -Format 'yyyyMMdd.HHmmss'
Set-Content -Path (Join-Path $fw 'version.txt') -Value $version -Encoding ascii
Push-Location $fw
try {
    idf.py -B build-generic -DNOTE4_GENERIC=1 build
    if ($LASTEXITCODE) { throw "idf.py failed ($LASTEXITCODE)" }
} finally { Pop-Location }
Write-Host "firmware $version -> $fw\build-generic\note4_fridge.bin"
