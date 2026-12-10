@echo off
rem Type this week's API and consensus crude figures.
rem The Windows reminder (scripts\install_reminder.ps1) starts this on Tuesday
rem at 5 pm and Wednesday at 9 am; you can also double-click it any time.
cd /d "%~dp0.."
".venv\Scripts\python.exe" -m run.enter_estimates %*
rem Exit code 3 means the week was already typed: close without waiting.
if errorlevel 3 if not errorlevel 4 exit /b 0
echo.
pause
