@echo off
chcp 65001 >nul
echo ==========================================================
echo   DANG NAP MUC TIEU: TEST PHAN CUNG BOARD 1 (PLATFORMIO)
echo   Man hinh 2.8" ILI9341 + Loa MAX98357A + Mic INMP441
echo ==========================================================
cd /d "%~dp0"
set "PIO=%~dp0..\..\.venv\Scripts\pio.exe"
if not exist "%PIO%" set "PIO=%USERPROFILE%\.platformio\penv\Scripts\pio.exe"

"%PIO%" run -e esp32s3_hardware_test -t upload -t monitor
pause
