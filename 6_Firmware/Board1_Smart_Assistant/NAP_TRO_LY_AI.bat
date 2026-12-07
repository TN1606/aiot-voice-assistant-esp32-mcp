@echo off
chcp 65001 >nul
echo ==========================================================
echo   DANG NAP MUC TIEU: TRO LY AIoT ESP32-S3 (PLATFORMIO)
echo   Ket noi May chu RTX 5080 16GB + Web Dashboard
echo ==========================================================
cd /d "%~dp0"
set "PIO=%~dp0..\..\.venv\Scripts\pio.exe"
if not exist "%PIO%" set "PIO=%USERPROFILE%\.platformio\penv\Scripts\pio.exe"

"%PIO%" run -e esp32s3_ai_client -t upload -t monitor
pause
