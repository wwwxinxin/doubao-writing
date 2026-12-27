# 构建 Windows 本地版（onedir）。
# 用法：
#   powershell -ExecutionPolicy Bypass -File scripts\build_windows.ps1
#   powershell -ExecutionPolicy Bypass -File scripts\build_windows.ps1 -ReleaseApply
# 默认打包后只做发布校验 dry-run；-ReleaseApply 才会备份旧产物并写入 SHA256 清单。

param(
    [switch]$SkipReleaseCheck,
    [switch]$ReleaseApply
)

$ErrorActionPreference = "Stop"

$ProjectRoot = Split-Path -Parent $PSScriptRoot
Set-Location $ProjectRoot

Write-Host "[1/4] 检查 uv..." -ForegroundColor Cyan
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    throw "未找到 uv，请先安装 uv：https://docs.astral.sh/uv/"
}

Write-Host "[2/4] 编译检查..." -ForegroundColor Cyan
uv run python -m compileall app scripts run_desktop.py
if ($LASTEXITCODE -ne 0) {
    throw "编译检查未通过（exit $LASTEXITCODE），已中止打包。"
}

Write-Host "[3/4] 使用 PyInstaller 打包..." -ForegroundColor Cyan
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
    "--windowed",
    "--name", "DoubaoWriting",
    "--icon", $IconPath,
    "--add-data", "frontend;frontend",
    "--add-data", "alembic;alembic",
    "--add-data", "alembic.ini;.",
    "--collect-submodules", "app",
    "--collect-all", "alembic",
    "--collect-all", "uvicorn",
    "--collect-all", "sqlmodel",
    "--collect-all", "webview",
    "--collect-all", "pythonnet",
    "--collect-all", "clr_loader",
    "--hidden-import", "webview.platforms.winforms",
    "--hidden-import", "webview.platforms.edgechromium"
)

uv run --with pyinstaller pyinstaller @PyInstallerArgs
if ($LASTEXITCODE -ne 0) {
    throw "PyInstaller 打包失败（exit $LASTEXITCODE），已中止后续发布校验。"
}

$EnvExample = Join-Path $ProjectRoot ".env.example"
if (Test-Path $EnvExample) {
    Copy-Item $EnvExample (Join-Path $AppDir ".env.example") -Force
}

$DistReadme = Join-Path $PSScriptRoot "windows_dist_readme.txt"
if (Test-Path $DistReadme) {
    Copy-Item $DistReadme (Join-Path $AppDir "使用说明.txt") -Force
}

Write-Host "[4/4] 发布校验：检查 dist\DoubaoWriting..." -ForegroundColor Cyan
if (-not $SkipReleaseCheck) {
    $ReleaseArgs = @("scripts\release_check.py", "--target", $AppDir)
    if ($ReleaseApply) {
        $ReleaseArgs += "--apply"
    }
    & uv run python @ReleaseArgs
    if ($LASTEXITCODE -ne 0) {
        throw "发布校验未通过，已保留本次 dist 产物供排查；未写入清单或备份。"
    }
}

Write-Host ""
Write-Host "打包完成：$AppDir" -ForegroundColor Green
Write-Host "可执行文件：$(Join-Path $AppDir 'DoubaoWriting.exe')" -ForegroundColor Green
