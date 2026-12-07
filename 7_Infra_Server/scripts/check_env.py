# -*- coding: utf-8 -*-
"""Kiểm tra nhanh toàn bộ môi trường Máy chủ AIoT Độc lập (E:\\DoAn_Robot_AI\\IOT)."""
import importlib
import os
import shutil
import socket
import sys
import urllib.request
import json

sys.stdout.reconfigure(encoding="utf-8")

REQUIRED_PACKAGES = [
    ("fastapi", "FastAPI Web/API"),
    ("uvicorn", "Uvicorn ASGI Server"),
    ("websockets", "WebSocket Server (XiaoZhi)"),
    ("paho.mqtt.client", "Paho MQTT Client"),
    ("amqtt", "aMQTT Fallback Broker"),
    ("ollama", "Ollama Python SDK"),
    ("mcp", "Model Context Protocol SDK"),
    ("faster_whisper", "Faster-Whisper Local STT"),
    ("onnxruntime", "ONNX Runtime (VAD)"),
    ("edge_tts", "Edge TTS (Vietnamese Neural)"),
    ("speech_recognition", "SpeechRecognition"),
    ("sounddevice", "SoundDevice Audio I/O"),
    ("pygame", "Pygame Audio Playback"),
    ("serial", "PySerial Bridge"),
    ("docx", "python-docx Report Tool"),
]

print("=" * 68)
print("  KIEM TRA MOI TRUONG MAY CHU AIoT DOC LAP - HUTECH (23DRTA1)")
print("=" * 68)
print(f"Python executable : {sys.executable}")
print(f"Python version    : {sys.version.split()[0]}")
print()

print("[1] Thu vien Python (.venv):")
ok_count = 0
for mod_name, label in REQUIRED_PACKAGES:
    try:
        importlib.import_module(mod_name)
        print(f"  [OK]   {label:<32} ({mod_name})")
        ok_count += 1
    except Exception as exc:
        print(f"  [MISS] {label:<32} ({mod_name}) -> {exc}")
print(f"  => Dat {ok_count}/{len(REQUIRED_PACKAGES)} thu vien.\n")

print("[2] Ollama Server (http://127.0.0.1:11434):")
try:
    with urllib.request.urlopen("http://127.0.0.1:11434/api/tags", timeout=3) as resp:
        data = json.loads(resp.read().decode("utf-8"))
        models = [m["name"] for m in data.get("models", [])]
        print(f"  [OK]   Ollama dang chay | Models: {', '.join(models)}")
except Exception as exc:
    print(f"  [WARN] Khong ket noi duoc Ollama: {exc}")

print("\n[3] MQTT Broker:")
mosq_paths = [
    shutil.which("mosquitto"),
    r"C:\Program Files\mosquitto\mosquitto.exe",
]
mosq_bin = next((p for p in mosq_paths if p and os.path.exists(p)), None)
if mosq_bin:
    print(f"  [OK]   Eclipse Mosquitto: {mosq_bin}")
else:
    print("  [INFO] Chua cai Eclipse Mosquitto -> co the dung broker du phong aMQTT (port 1883/9001).")

sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
sock.settimeout(1.0)
if sock.connect_ex(("127.0.0.1", 1883)) == 0:
    print("  [OK]   Cong MQTT 1883 dang lang nghe.")
else:
    print("  [INFO] Cong MQTT 1883 chua bat (chay 7_Infra_Server\\scripts\\start_mosquitto.bat).")
sock.close()

print("\n[4] Bien moi truong kho model (O E:):")
for var in ("OLLAMA_MODELS", "HF_HOME", "HF_HUB_CACHE", "TORCH_HOME"):
    print(f"  {var:<15} = {os.getenv(var, '(chua dat)')}")
print("=" * 68)
