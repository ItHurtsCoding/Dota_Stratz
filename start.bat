@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

echo ==================================================
echo   Dota 2 Meta ^& Team Tracker — Launcher
echo ==================================================

if not exist ".venv\Scripts\python.exe" (
    where python >nul 2>nul
    if errorlevel 1 (
        echo [!] Python 3.11+ ne nayden v PATH.
        echo     Skachayte Python s https://www.python.org/downloads/
        echo     i obyazatelno otmette galochku "Add python.exe to PATH".
        pause
        exit /b 1
    )
    echo [*] Sozdayem virtualnoye okruzheniye (.venv)...
    python -m venv .venv
    if errorlevel 1 (
        echo [!] Oshibka sozdaniya .venv.
        pause
        exit /b 1
    )
)

".venv\Scripts\python.exe" -c "import PySide6, requests, dotenv" >nul 2>nul
if errorlevel 1 (
    echo [*] Ustanavlivayem zavisimosti iz requirements.txt...
    ".venv\Scripts\pip.exe" install --upgrade pip
    ".venv\Scripts\pip.exe" install -r requirements.txt
    if errorlevel 1 (
        echo [!] Oshibka ustanovki zavisimostey.
        pause
        exit /b 1
    )
)

if not exist ".env" (
    if exist ".env.example" (
        copy ".env.example" ".env" >nul
        echo [*] Sozdan pustoy .env. Vvedite vash STRATZ API klyuch v prilozhenii.
    )
)

echo [*] Zapuskayem prilozheniye...
".venv\Scripts\python.exe" run.py
if errorlevel 1 (
    echo.
    echo [!] Prilozheniye zavershilos s oshibkoy.
    pause
)
