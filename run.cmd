@echo off
cd /d "%~dp0"
set PYTHONUTF8=1
if not exist .env copy .env.example .env >nul
".venv\Scripts\python.exe" bot.py %*
if errorlevel 1 pause
