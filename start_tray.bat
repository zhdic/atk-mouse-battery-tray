@echo off
rem ATK mouse battery tray launcher
cd /d "%~dp0"
".venv\Scripts\python.exe" battery_tray.py > launch.log 2>&1
echo Done. See launch.log
