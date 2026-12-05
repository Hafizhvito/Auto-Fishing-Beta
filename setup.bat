@echo off
setlocal EnableExtensions
title Auto-FISCH Setup
cd /d "%~dp0"

echo ============================================
echo   Auto-FISCH [BETA] - First-Time Setup
echo ============================================
echo.

set "PY_CMD="
set "PY_ARGS="
call :find_python

if not defined PY_CMD (
    echo [INFO] Python 3.10+ belum ditemukan di PC ini.
    where winget >nul 2>nul
    if not errorlevel 1 (
        echo [INFO] Menginstall Python 3.12 otomatis via Windows winget...
        echo        (Mohon tunggu 1-2 menit, jangan tutup jendela ini^)
        echo.
        winget install --id Python.Python.3.12 -e --source winget --accept-package-agreements --accept-source-agreements
        echo.
        call :find_python
    )
)

if not defined PY_CMD (
    echo [ERROR] Python 3.10+ belum terinstall atau gagal diinstall otomatis.
    echo.
    echo Silakan install manual dari: https://www.python.org/downloads/
    echo PENTING: Centang "Add Python to PATH" saat install, lalu jalankan setup.bat lagi.
    echo.
    pause
    exit /b 1
)

echo [OK] Python ditemukan: %PY_CMD% %PY_ARGS%
echo.

if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -c "import sys" >nul 2>nul
    if not errorlevel 1 (
        echo [1/3] Virtual environment (.venv^) sudah ada, lanjut update library...
    ) else (
        echo [1/3] Membuat ulang virtual environment (.venv^)...
        rmdir /s /q ".venv" 2>nul
        "%PY_CMD%" %PY_ARGS% -m venv .venv
    )
) else (
    echo [1/3] Membuat virtual environment (.venv^)...
    "%PY_CMD%" %PY_ARGS% -m venv .venv
)

if not exist ".venv\Scripts\python.exe" (
    echo [ERROR] Gagal membuat virtual environment (.venv^).
    pause
    exit /b 1
)

echo [2/3] Menginstall library ringan (mss + numpy ~20 MB^)...
".venv\Scripts\python.exe" -m pip install --upgrade pip --quiet
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if %errorlevel% neq 0 (
    echo [ERROR] Gagal menginstall dependencies. Cek koneksi internet lalu coba lagi.
    pause
    exit /b 1
)

echo [3/3] Verifikasi instalasi...
".venv\Scripts\python.exe" -c "import mss, numpy, tkinter; print('      Semua library siap!')"
if %errorlevel% neq 0 (
    echo [ERROR] Verifikasi library gagal.
    pause
    exit /b 1
)

echo.
echo ============================================
echo   Setup selesai!
echo   Double-click "run.bat" untuk mulai.
echo ============================================
echo.
pause
exit /b 0

:: -----------------------------------------------------------------
:: Detect a real Python 3.10+ installation (ignores MS Store stubs)
:: -----------------------------------------------------------------
:find_python
set "PY_CMD="
set "PY_ARGS="

:: 1. Check python in PATH
python -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul
if %errorlevel% equ 0 (
    set "PY_CMD=python"
    exit /b 0
)

:: 2. Check Windows Python Launcher (works even if "Add to PATH" wasn't checked)
py -3 -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul
if %errorlevel% equ 0 (
    set "PY_CMD=py"
    set "PY_ARGS=-3"
    exit /b 0
)

:: 3. Check standard per-user & system install paths (covers fresh winget install before PATH refresh)
for %%V in (314 313 312 311 310) do (
    if exist "%LocalAppData%\Programs\Python\Python%%V\python.exe" (
        "%LocalAppData%\Programs\Python\Python%%V\python.exe" -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul
        if not errorlevel 1 (
            set "PY_CMD=%LocalAppData%\Programs\Python\Python%%V\python.exe"
            exit /b 0
        )
    )
    if exist "%ProgramFiles%\Python%%V\python.exe" (
        "%ProgramFiles%\Python%%V\python.exe" -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>nul
        if not errorlevel 1 (
            set "PY_CMD=%ProgramFiles%\Python%%V\python.exe"
            exit /b 0
        )
    )
)
exit /b 1
