@echo off
setlocal
cd /d "%~dp0"
docker info >nul 2>nul
if errorlevel 1 docker desktop start
docker compose up -d --wait
if errorlevel 1 goto failed
start "" "http://127.0.0.1:5185/"
exit /b 0
:failed
echo Please start Docker Desktop and try again.
pause
exit /b 1
