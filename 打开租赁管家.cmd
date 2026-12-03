@echo off
setlocal
cd /d "%~dp0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0Start-Playlog.ps1"
if errorlevel 1 goto failed
start "" "http://127.0.0.1:5185/"
exit /b 0
:failed
echo Please start Docker Desktop and try again.
pause
exit /b 1
