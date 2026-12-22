@echo off
cd /d "%~dp0"
set PYTHONUTF8=1
if not exist .venv\Scripts\python.exe (
    py -3.12 -m venv .venv || goto fail
)
".venv\Scripts\python.exe" -m pip install --only-binary=:all: -r requirements.txt || goto fail
if not exist .env copy .env.example .env >nul
".venv\Scripts\python.exe" -m unittest -v || goto fail
".venv\Scripts\python.exe" bot.py model || goto fail
echo Ready. Configure .env and start run.cmd
exit /b 0
:fail
echo Setup failed. See README.md
pause
exit /b 1
