@echo off
chcp 65001 > nul
title AIoT HUTECH - Telemetry & Cloud Dashboard (Port 8000)
set "ROOT=%~dp0"
set "VENV_PY=%ROOT%.venv\Scripts\python.exe"

cls
echo =================================================================
echo        AIoT HUTECH - DASHBOARD GIAM SAT & SQLITE TELEMETRY
echo =================================================================
echo [*] Giai phong cong 8000 neu co phien ban cu dang chay...
for /f "tokens=5" %%a in ('netstat -ano ^| findstr ":8000 " ^| findstr "LISTENING"') do (
    taskkill /F /PID %%a > nul 2>&1
)
echo [*] Khoi dong FastAPI + SQLite + WebSocket tren cong 8000...
echo.
ping 127.0.0.1 -n 2 > nul
start http://localhost:8000

cd /d "%ROOT%5_IoT_Cloud\Cloud_Dashboard"
"%VENV_PY%" -m uvicorn app:app --host 0.0.0.0 --port 8000
pause
