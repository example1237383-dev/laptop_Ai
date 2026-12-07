@echo off
REM ---------------------------------------------------------------------------
REM  JARVIS launcher (Windows 11)
REM  Double-click this file, or pin it to the Start menu / taskbar.
REM  It prefers the packaged JARVIS.exe and falls back to the venv or system
REM  Python so a source install and an installed build both work.
REM ---------------------------------------------------------------------------
setlocal
cd /d "%~dp0"

if exist "%~dp0JARVIS\JARVIS.exe" (
    start "" "%~dp0JARVIS\JARVIS.exe"
    exit /b 0
)

if exist "%~dp0.venv\Scripts\pythonw.exe" (
    start "" "%~dp0.venv\Scripts\pythonw.exe" "%~dp0run.py" --desktop
    exit /b 0
)

if exist "%~dp0.venv\Scripts\python.exe" (
    "%~dp0.venv\Scripts\python.exe" "%~dp0run.py" --desktop
    exit /b %errorlevel%
)

echo.
echo   JARVIS is not installed yet.
echo   Run this once:  powershell -ExecutionPolicy Bypass -File scripts\setup_windows.ps1
echo.
pause
exit /b 1
