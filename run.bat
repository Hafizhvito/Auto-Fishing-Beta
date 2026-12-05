@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\pythonw.exe" (
    echo Virtual environment belum ada. Jalankan "setup.bat" terlebih dahulu!
    pause
    exit /b 1
)
start "" ".venv\Scripts\pythonw.exe" "main.py"
