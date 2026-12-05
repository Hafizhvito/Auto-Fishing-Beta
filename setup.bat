@echo off
title Auto-FISCH Setup
cd /d "%~dp0"

echo ============================================
echo   Auto-FISCH [BETA] - First-Time Setup
echo ============================================
echo.

where python >nul 2>nul
if %errorlevel% neq 0 (
    echo [ERROR] Python 3.10+ tidak ditemukan di PATH.
    echo Silakan install Python dari https://www.python.org/downloads/
    echo Pastikan centang "Add Python to PATH" saat install.
    echo.
    pause
    exit /b 1
)

echo [1/3] Membuat virtual environment (.venv)...
python -m venv .venv
if %errorlevel% neq 0 (
    echo [ERROR] Gagal membuat virtual environment.
    pause
    exit /b 1
)

echo [2/3] Menginstall library ringan (mss + numpy ~20 MB)...
".venv\Scripts\python.exe" -m pip install --upgrade pip --quiet
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if %errorlevel% neq 0 (
    echo [ERROR] Gagal menginstall dependencies.
    pause
    exit /b 1
)

echo.
echo [3/3] Setup selesai!
echo Jalankan "run.bat" untuk membuka Auto-FISCH.
echo.
pause
