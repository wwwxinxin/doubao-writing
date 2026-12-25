# 构建 Windows 本地版（onedir）。
# 用法：在项目根目录执行 powershell -ExecutionPolicy Bypass -File scripts\build_windows.ps1

$ErrorActionPreference = "Stop"

$ProjectRoot = Split-Path -Parent $PSScriptRoot
Set-Location $ProjectRoot

Write-Host "[1/3] 检查 uv..." -ForegroundColor Cyan
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    throw "未找到 uv，请先安装 uv：https://docs.astral.sh/uv/"
}

Write-Host "[2/3] 编译检查..." -ForegroundColor Cyan
uv run python -m compileall app run_desktop.py

Write-Host "[3/3] 使用 PyInstaller 打包..." -ForegroundColor Cyan
$DistDir = Join-Path $ProjectRoot "dist"
$AppDir = Join-Path $DistDir "DoubaoWriting"
$IconPath = Join-Path $ProjectRoot "assets\icon.ico"

if (-not (Test-Path $IconPath)) {
    & (Join-Path $PSScriptRoot "generate_icon.ps1")
}

$PyInstallerArgs = @(
    "run_desktop.py",
    "--noconfirm",
    "--clean",
    "--console",
    "--name", "DoubaoWriting",
    "--icon", $IconPath,
    "--add-data", "frontend;frontend",
    "--collect-submodules", "app",
    "--collect-all", "uvicorn",
    "--collect-all", "sqlmodel"
)

uv run --with pyinstaller pyinstaller @PyInstallerArgs

$EnvExample = Join-Path $ProjectRoot ".env.example"
if (Test-Path $EnvExample) {
    Copy-Item $EnvExample (Join-Path $AppDir ".env.example") -Force
}

$DistReadme = Join-Path $PSScriptRoot "windows_dist_readme.txt"
if (Test-Path $DistReadme) {
    Copy-Item $DistReadme (Join-Path $AppDir "使用说明.txt") -Force
}

Write-Host ""
Write-Host "打包完成：$AppDir" -ForegroundColor Green
Write-Host "可执行文件：$(Join-Path $AppDir 'DoubaoWriting.exe')" -ForegroundColor Green
