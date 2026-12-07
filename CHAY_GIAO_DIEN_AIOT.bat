@echo off
chcp 65001 > nul
title AIoT Cyber Command Center
set "ROOT=%~dp0"
set "VENV_PY=%ROOT%.venv\Scripts\python.exe"

cls
echo =================================================================
echo        HE THONG TRO LY AIoT DIEU KHIEN VA GIAM SAT THIET BI
echo              AIoT VOICE ASSISTANT - CYBER COMMAND CENTER
echo =================================================================
echo.
echo [*] Moi truong Python: %VENV_PY%
echo [*] Ket noi Ollama qwen-aiot:3b (Fine-tuned AIoT - NVIDIA RTX 5080 16GB)...
echo [*] Ket noi MQTT Broker (localhost:1883)...
echo.

set "IOT_OLLAMA_MODEL=qwen-aiot:3b"
set "IOT_OLLAMA_THINK=0"
set "IOT_OLLAMA_KEEP_ALIVE=30m"

ping 127.0.0.1 -n 3 > nul
start http://localhost:8000

"%VENV_PY%" "%ROOT%1_Brain_MCP\web_app.py"
pause
