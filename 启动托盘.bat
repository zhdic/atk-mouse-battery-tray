@echo off
rem ATK 鼠标电量托盘监控 - 启动器
rem 双击本文件即可启动（在桌面使用时必须由用户直接启动）
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo [错误] 未找到虚拟环境，请先运行: python -m venv .venv
    pause
    exit /b 1
)
".venv\Scripts\python.exe" battery_tray.py
