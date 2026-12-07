@echo off
chcp 65001 > nul
title AIoT HUTECH - Local MQTT Broker (Port 1883 / WS 9001)
set "ROOT=%~dp0..\.."
set "MOSQ_EXE=C:\Program Files\mosquitto\mosquitto.exe"
set "MOSQ_CONF=%ROOT%\7_Infra_Server\mosquitto\mosquitto.conf"
set "VENV_PY=%ROOT%\.venv\Scripts\python.exe"

echo =================================================================
echo        KHOI DONG MQTT BROKER DOC LAP (PORT 1883 / WS 9001)
echo =================================================================
if exist "%MOSQ_EXE%" (
    echo [*] Su dung Eclipse Mosquitto: %MOSQ_EXE%
    echo [*] Cau hinh: %MOSQ_CONF%
    "%MOSQ_EXE%" -c "%MOSQ_CONF%" -v
) else (
    echo [!] Chua thay Eclipse Mosquitto tai "%MOSQ_EXE%".
    echo [*] Tu dong chuyen sang MQTT Broker noi bo Python (aMQTT)...
    "%VENV_PY%" "%ROOT%\1_Brain_MCP\mqtt_broker.py"
)
pause
