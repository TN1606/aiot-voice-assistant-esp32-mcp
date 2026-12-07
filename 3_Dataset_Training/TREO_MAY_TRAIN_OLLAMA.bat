@echo off
chcp 65001 > nul
title AIoT HUTECH - Treo May Train QLoRA -> Nap Ollama (RTX 5080)
set "TRAIN_PY=E:\AI\venvs\iot-train\Scripts\python.exe"
set "ROOT=%~dp0"
set "LOG=%ROOT%train_overnight.log"

set "PYTHONIOENCODING=utf-8"
set "HF_HOME=E:\AI\Models\HuggingFace"
set "HF_HUB_CACHE=E:\AI\Models\HuggingFace\hub"
set "TORCH_HOME=E:\AI\Models\Torch"

echo ========================================================================
echo   TREO MAY TRAIN QLORA 4.000 MAU (3 EPOCHS) + TU DONG NAP OLLAMA
echo ========================================================================
echo [!] Luu y: hay cam sac AC lien tuc va tat Dashboard port 8000 neu can
echo     them VRAM trong toi da.
echo.

if not exist "%TRAIN_PY%" (
    echo [!] Khong tim thay moi truong %TRAIN_PY%
    pause
    exit /b 1
)

echo [*] Chan Windows tu ngu khi cam sac...
powercfg /change standby-timeout-ac 0 >nul 2>&1
powercfg /change hibernate-timeout-ac 0 >nul 2>&1

echo [*] Xa cac model Ollama khoi VRAM...
ollama stop qwen3.5:9b >nul 2>&1
ollama stop qwen-aiot:3b >nul 2>&1
ollama stop qwen2.5:3b >nul 2>&1

echo [*] Trang thai GPU truoc khi chay:
nvidia-smi --query-gpu=name,memory.used,memory.free --format=csv,noheader

echo.
echo [*] Bat dau pipeline overnight (ghi log: %LOG%)...
powershell -NoProfile -Command "$ec = 0; & { & '%TRAIN_PY%' -u '%ROOT%generate_dataset.py' --total 4000; if ($LASTEXITCODE -ne 0) { $ec = $LASTEXITCODE; return }; & '%TRAIN_PY%' -u '%ROOT%validate_and_split.py' --train-ratio 0.85 --val-ratio 0.05; if ($LASTEXITCODE -ne 0) { $ec = $LASTEXITCODE; return }; & '%TRAIN_PY%' -u '%ROOT%train_qwen.py' --epochs 3 --eval-steps 100 --save-steps 100 --output-dir '%ROOT%results_qwen_aiot_overnight'; if ($LASTEXITCODE -ne 0) { $ec = $LASTEXITCODE; return }; & '%TRAIN_PY%' -u '%ROOT%merge_to_ollama.py' --model-name qwen-aiot:3b; if ($LASTEXITCODE -ne 0) { $ec = $LASTEXITCODE; return } } *>&1 | Tee-Object -FilePath '%LOG%'; exit $ec"
set "PIPE_RC=%errorlevel%"

echo.
if "%PIPE_RC%"=="0" (
    echo ========================================================================
    echo   HOAN TAT TOAN BO! Model 'qwen-aiot:3b' da san sang trong Ollama.
    echo   Dung cho AIoT: set IOT_OLLAMA_MODEL=qwen-aiot:3b
    echo ========================================================================
) else (
    echo [!] Co loi xay ra - ma %PIPE_RC%. Xem chi tiet tai: %LOG%
)
pause
