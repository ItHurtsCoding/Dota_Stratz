@echo off
setlocal
cd /d "%~dp0"

echo ==================================================
echo   Dota 2 Meta ^& Team Tracker - Launcher
echo ==================================================

if exist ".venv\Scripts\python.exe" goto :check_deps

set "PY_CMD="
where python >nul 2>nul
if not errorlevel 1 set "PY_CMD=python"
if defined PY_CMD goto :create_venv

where py >nul 2>nul
if not errorlevel 1 set "PY_CMD=py -3"
if defined PY_CMD goto :create_venv

echo [!] Python 3.11+ not found in PATH.
echo     Download Python from https://www.python.org/downloads/
echo     and check "Add python.exe to PATH" during installation.
pause
exit /b 1

:create_venv
echo [*] Creating virtual environment (.venv) using %PY_CMD%...
%PY_CMD% -m venv .venv
if errorlevel 1 (
    echo [!] Failed to create .venv.
    pause
    exit /b 1
)

:check_deps
".venv\Scripts\python.exe" -c "import PySide6, requests, dotenv, numpy, scipy, sklearn" >nul 2>nul
if not errorlevel 1 goto :check_env

echo [*] Installing dependencies from requirements.txt...
".venv\Scripts\python.exe" -m pip install --upgrade pip
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 (
    echo [!] Failed to install dependencies.
    pause
    exit /b 1
)

:check_env
if not exist ".env" if exist ".env.example" (
    copy ".env.example" ".env" >nul
    echo [*] Created .env template. Enter your STRATZ API key in the app.
)

echo [*] Launching Dota 2 Meta ^& Team Tracker...
".venv\Scripts\python.exe" run.py
if errorlevel 1 (
    echo.
    echo [!] App exited with an error.
    pause
)
endlocal
