# =============================================================================
# 一键获取内置依赖：adb（Android Platform-Tools）与 scrcpy
# 用法（在项目根目录）：
#   powershell -ExecutionPolicy Bypass -File scripts\获取依赖.ps1
# 说明：
#   - 普通用户无需运行本脚本，直接使用 GitHub Releases 中的单文件 exe。
#   - 开发者从源码运行时，运行本脚本会把 adb/scrcpy 下载到 tools\ 目录。
#   - 当前验证版本：adb 37.0.3 / scrcpy 5.1（Windows x64）。
# =============================================================================
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$tools = Join-Path $root "tools"
New-Item -ItemType Directory -Force -Path $tools | Out-Null

function Download-File {
    param([string]$Url, [string]$OutFile)
    Write-Host "下载: $Url"
    try {
        Invoke-WebRequest -Uri $Url -OutFile $OutFile -UseBasicParsing
        return
    } catch {
        Write-Warning "直连失败，尝试 GitHub 镜像..."
    }
    $mirrors = @(
        "https://ghfast.top/$Url",
        "https://gh-proxy.com/$Url",
        "https://ghproxy.net/$Url",
        "https://mirror.ghproxy.com/$Url"
    )
    foreach ($m in $mirrors) {
        try {
            Invoke-WebRequest -Uri $m -OutFile $OutFile -UseBasicParsing
            Write-Host "镜像下载成功: $m"
            return
        } catch { }
    }
    throw "下载失败，请检查网络或手动下载：$Url"
}

# ---------------- adb / Platform-Tools ----------------
$adbDir = Join-Path $tools "platform-tools"
if (Test-Path (Join-Path $adbDir "adb.exe")) {
    Write-Host "[跳过] adb 已存在: $adbDir" -ForegroundColor DarkGray
} else {
    $zip = Join-Path $env:TEMP "platform-tools-latest-windows.zip"
    Download-File "https://dl.google.com/android/repository/platform-tools-latest-windows.zip" $zip
    $extract = Join-Path $env:TEMP "platform-tools-extract"
    Remove-Item $extract -Recurse -Force -ErrorAction SilentlyContinue
    Expand-Archive -Path $zip -DestinationPath $extract -Force
    if (Test-Path $adbDir) { Remove-Item $adbDir -Recurse -Force }
    Move-Item (Join-Path $extract "platform-tools") $adbDir
    Remove-Item $zip -Force -ErrorAction SilentlyContinue
    Remove-Item $extract -Recurse -Force -ErrorAction SilentlyContinue
    Write-Host "[完成] adb -> $adbDir" -ForegroundColor Green
}

# ---------------- scrcpy ----------------
$scrcpyDir = Join-Path $tools "scrcpy"
if (Test-Path (Join-Path $scrcpyDir "scrcpy.exe")) {
    Write-Host "[跳过] scrcpy 已存在: $scrcpyDir" -ForegroundColor DarkGray
} else {
    $ver = "v5.1"
    $zipName = "scrcpy-win64-$ver.zip"
    $zip = Join-Path $env:TEMP $zipName
    $url = "https://github.com/Genymobile/scrcpy/releases/download/$ver/$zipName"
    Download-File $url $zip
    $extract = Join-Path $env:TEMP "scrcpy-extract"
    Remove-Item $extract -Recurse -Force -ErrorAction SilentlyContinue
    Expand-Archive -Path $zip -DestinationPath $extract -Force
    $inner = Get-ChildItem $extract -Directory | Select-Object -First 1
    if (-not $inner) { throw "解压后未找到 scrcpy 目录" }
    if (Test-Path $scrcpyDir) { Remove-Item $scrcpyDir -Recurse -Force }
    Move-Item $inner.FullName $scrcpyDir
    Remove-Item $zip -Force -ErrorAction SilentlyContinue
    Remove-Item $extract -Recurse -Force -ErrorAction SilentlyContinue
    Write-Host "[完成] scrcpy -> $scrcpyDir" -ForegroundColor Green
}

Write-Host ""
Write-Host "全部依赖就绪。" -ForegroundColor Cyan
Write-Host "可直接运行：python ADB投屏调试助手.py" -ForegroundColor Cyan
