@echo off
chcp 65001 > nul
title AIoT HUTECH - Train Local QLoRA (RTX 5080 16GB)
set "TRAIN_PY=E:\AI\venvs\iot-train\Scripts\python.exe"
set "ROOT=%~dp0"

echo =================================================================
echo   HUAN LUYEN QLORA LOCAL QWEN2.5-3B-INSTRUCT (RTX 5080 16GB)
echo =================================================================
if not exist "%TRAIN_PY%" (
    echo [!] Chua thay moi truong E:\AI\venvs\iot-train
    pause
    exit /b 1
)

echo [*] Sinh lai dataset 03 MCP tools (1000 mau) va chia 800/100/100...
"%TRAIN_PY%" "%ROOT%generate_dataset.py"
"%TRAIN_PY%" "%ROOT%validate_and_split.py"

echo.
echo [*] Bat dau train QLoRA 4-bit tren GPU RTX 5080...
"%TRAIN_PY%" "%ROOT%train_qwen.py"
pause
