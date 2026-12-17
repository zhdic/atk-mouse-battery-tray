@echo off
rem ATK mouse battery tray launcher
chcp 65001 >nul
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo [ERROR] venv not found
    pause
    exit /b 1
)
".venv\Scripts\python.exe" battery_tray.py
echo.
echo Program exited. Any error above is shown here.
pause
