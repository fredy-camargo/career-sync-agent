@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\activate.bat" (
    echo [ERROR] No se encontro el entorno virtual .venv en "%~dp0".
    pause
    exit /b 1
)
call ".venv\Scripts\activate.bat"
python telegram_bot.py
pause
