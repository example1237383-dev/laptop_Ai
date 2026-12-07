# JARVIS — build the Windows application and the installer
#
#   powershell -ExecutionPolicy Bypass -File scripts\build_windows.ps1
#
# Steps: PyInstaller (one-folder app) -> optional Inno Setup compiler (installer).
# Requirements: run scripts\setup_windows.ps1 first, and install Inno Setup 6
# from https://jrsoftware.org/isdl.php to produce JARVIS-Setup.exe.
# Everything is reproducible: the same commands work on any Windows 11 machine.

[CmdletBinding()]
param(
    [string]$Version = "1.0.0",
    [switch]$SkipInstaller
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
Set-Location $root

$py = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) { throw "Run scripts\setup_windows.ps1 first (no .venv found)." }

Write-Host "`n==> Cleaning previous build" -ForegroundColor Cyan
foreach ($dir in @("build", "dist")) {
    if (Test-Path $dir) { Remove-Item -Recurse -Force $dir }
}

Write-Host "`n==> Bundling the application with PyInstaller" -ForegroundColor Cyan
& $py -m PyInstaller --noconfirm --clean jarvis.spec
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed." }

$exe = Join-Path $root "dist\JARVIS\JARVIS.exe"
if (-not (Test-Path $exe)) { throw "Build finished but $exe is missing." }
$sizeMb = [math]::Round((Get-ChildItem (Join-Path $root "dist\JARVIS") -Recurse |
    Measure-Object -Property Length -Sum).Sum / 1MB, 1)
Write-Host "    Built dist\JARVIS\JARVIS.exe ($sizeMb MB)" -ForegroundColor Green

Write-Host "`n==> Smoke-testing the bundled executable" -ForegroundColor Cyan
$proc = Start-Process -FilePath $exe -PassThru
Start-Sleep -Seconds 12
try {
    $health = Invoke-RestMethod -Uri "http://127.0.0.1:3000/api/health" -TimeoutSec 8
    Write-Host "    /api/health -> $($health.status) (v$($health.version))" -ForegroundColor Green
} catch {
    Write-Host "    Could not reach /api/health: $($_.Exception.Message)" -ForegroundColor Yellow
    Write-Host "    The app may be using another port; check %LOCALAPPDATA%\JARVIS\logs." -ForegroundColor Yellow
} finally {
    if (-not $proc.HasExited) { $proc.CloseMainWindow() | Out-Null; Start-Sleep 2 }
    if (-not $proc.HasExited) { $proc.Kill() }
}

if ($SkipInstaller) {
    Write-Host "`nApplication build complete: dist\JARVIS\JARVIS.exe" -ForegroundColor Green
    exit 0
}

Write-Host "`n==> Building the installer with Inno Setup" -ForegroundColor Cyan
$candidates = @(
    "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
    "$env:ProgramFiles\Inno Setup 6\ISCC.exe"
)
$iscc = $candidates | Where-Object { Test-Path $_ } | Select-Object -First 1

if (-not $iscc) {
    Write-Host "    Inno Setup 6 was not found." -ForegroundColor Yellow
    Write-Host "    Install it from https://jrsoftware.org/isdl.php, then re-run this script." -ForegroundColor Yellow
    Write-Host "    The runnable application is already at dist\JARVIS\JARVIS.exe" -ForegroundColor Yellow
    exit 0
}

& $iscc "/DMyAppVersion=$Version" "installer\jarvis.iss"
if ($LASTEXITCODE -ne 0) { throw "Inno Setup compilation failed." }

Write-Host "`nInstaller ready: installer\output\JARVIS-Setup-$Version.exe" -ForegroundColor Green
