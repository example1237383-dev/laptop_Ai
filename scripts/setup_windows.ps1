# JARVIS — one-command Windows 11 setup
#
#   powershell -ExecutionPolicy Bypass -File scripts\setup_windows.ps1
#
# Creates a virtual environment, installs the server + desktop dependencies,
# optionally installs the voice pipeline, creates a .env from the template and
# adds a Start-menu shortcut. Re-runnable: it upgrades an existing install.

[CmdletBinding()]
param(
    [switch]$WithVoice,
    [switch]$SkipShortcut,
    [string]$Python = "python"
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
Set-Location $root

function Write-Step($message) { Write-Host "`n==> $message" -ForegroundColor Cyan }
function Write-Ok($message)   { Write-Host "    $message" -ForegroundColor Green }
function Write-Warn2($message) { Write-Host "    $message" -ForegroundColor Yellow }

Write-Step "Checking Python"
$version = & $Python -c "import sys;print(f'{sys.version_info.major}.{sys.version_info.minor}')"
if ([version]$version -lt [version]"3.10") {
    throw "Python 3.10+ is required (found $version). Install it from https://www.python.org/downloads/ and tick 'Add python.exe to PATH'."
}
Write-Ok "Python $version detected"

Write-Step "Creating virtual environment (.venv)"
if (-not (Test-Path ".venv")) {
    & $Python -m venv .venv
    Write-Ok "Created .venv"
} else {
    Write-Ok "Reusing existing .venv"
}
$py = Join-Path $root ".venv\Scripts\python.exe"

Write-Step "Upgrading pip"
& $py -m pip install --upgrade pip --quiet

Write-Step "Installing JARVIS server dependencies"
& $py -m pip install -r requirements.txt
Write-Ok "Server dependencies installed"

Write-Step "Installing desktop shell (PySide6, Windows automation)"
& $py -m pip install -r requirements-desktop.txt
Write-Ok "Desktop dependencies installed"

if ($WithVoice) {
    Write-Step "Installing voice pipeline (faster-whisper, wake word)"
    & $py -m pip install -r requirements-voice.txt
    Write-Ok "Voice dependencies installed"
} else {
    Write-Warn2 "Voice pipeline skipped. Re-run with -WithVoice to install speech recognition."
}

Write-Step "Preparing configuration"
if (-not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
    Write-Ok "Created .env from .env.example (add your API keys there or in Settings)"
} else {
    Write-Ok ".env already exists — left untouched"
}

if (-not $SkipShortcut) {
    Write-Step "Creating Start-menu shortcut"
    $shell = New-Object -ComObject WScript.Shell
    $startMenu = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs"
    $lnk = $shell.CreateShortcut((Join-Path $startMenu "JARVIS.lnk"))
    $lnk.TargetPath = $py
    $lnk.Arguments = "`"$(Join-Path $root 'run.py')`" --desktop"
    $lnk.WorkingDirectory = $root
    $lnk.Description = "JARVIS personal AI assistant"
    $lnk.Save()
    Write-Ok "Shortcut created: $startMenu\JARVIS.lnk"
}

Write-Step "Verifying the installation"
& $py -c "import jarvis, fastapi, uvicorn; print('    jarvis', jarvis.__version__, 'ready')"
try {
    & $py -c "from jarvis.desktop.window import shell_available; print('    desktop shell:', 'available' if shell_available() else 'browser fallback')"
} catch {
    Write-Warn2 "Desktop shell check failed; the browser interface will be used."
}

Write-Host ""
Write-Host "JARVIS is installed." -ForegroundColor Green
Write-Host "  Start it with:  .\.venv\Scripts\python.exe run.py --desktop"
Write-Host "  Or double-click: run_jarvis.bat"
Write-Host "  Phone pairing:  open the Devices screen and scan the QR code with the JARVIS app."
Write-Host ""
