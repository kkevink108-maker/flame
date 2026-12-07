@echo off
rem Starts the bot without a console window (messages go to bot.log).
rem Use start_with_console.bat to see them live instead.
cd /d "%~dp0"
where pythonw >nul 2>nul && (start "" pythonw bot.py %* & exit /b)
python bot.py %*
if errorlevel 1 pause
