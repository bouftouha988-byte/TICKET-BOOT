@echo off
cd /d "%~dp0"
where py >nul 2>nul || (echo Install Python from python.org first & pause & exit /b 1)
if not exist .venv py -m venv .venv
.venv\Scripts\python -m pip install -q -r requirements.txt
if not defined DISCORD_TOKEN set /p DISCORD_TOKEN=Paste your bot token: 
.venv\Scripts\python bot.py
pause
