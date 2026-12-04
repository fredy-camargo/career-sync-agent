@echo off
setlocal enabledelayedexpansion
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo [ERROR] No se encontro el entorno virtual .venv en "%~dp0.venv".
    pause
    exit /b 1
)

call "%~dp0.venv\Scripts\activate.bat"

echo [INFO] Iniciando servidor local Career Sync Agent en http://127.0.0.1:8010 ...
start "Career Sync Agent API" /D "%~dp0" "%~dp0.venv\Scripts\python.exe" -m uvicorn app:app --host 127.0.0.1 --port 8010

set "HAS_TG_TOKEN="
if exist "%~dp0.env" (
    for /f "usebackq tokens=1,* delims==" %%A in ("%~dp0.env") do (
        set "KEY=%%A"
        set "VAL=%%B"
        if /I "!KEY!"=="TELEGRAM_BOT_TOKEN" (
            if not "!VAL!"=="" set "HAS_TG_TOKEN=1"
        )
    )
)

if defined HAS_TG_TOKEN (
    if exist "%~dp0telegram_bot.py" (
        echo [INFO] TELEGRAM_BOT_TOKEN detectado. Iniciando bot de Telegram...
        start "Career Sync Telegram Bot" /D "%~dp0" "%~dp0.venv\Scripts\python.exe" telegram_bot.py
    )
)

timeout /t 2 /nobreak >nul
start "" "http://127.0.0.1:8010"
echo [OK] Career Sync Agent iniciado.
exit /b 0
