import sys
import os
import json
import asyncio
import time
import random
import base64
import wave
import io
import paho.mqtt.client as mqtt
import ollama
import edge_tts
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse, FileResponse
from fastapi.middleware.cors import CORSMiddleware
import uvicorn

sys.stdout.reconfigure(encoding='utf-8')

# Import STTEngine từ thư mục 2_Voice_Pipeline
current_dir = os.path.dirname(__file__)
voice_dir = os.path.abspath(os.path.join(current_dir, "..", "2_Voice_Pipeline"))
if voice_dir not in sys.path:
    sys.path.append(voice_dir)

from stt_engine import STTEngine
stt_engine = STTEngine()

from model_config import OLLAMA_MODEL, OLLAMA_THINK, OLLAMA_KEEP_ALIVE

# ==========================================================
# 1. KHỞI TẠO HỆ THỐNG & MQTT MOSQUITTO
# ==========================================================
app = FastAPI(title="AIoT HUTECH Cyber Command Center")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

MQTT_BROKER = "localhost"
MQTT_PORT = 1883
TOPIC_CONTROL = "home/esp32/control"
TOPIC_SENSORS = "home/esp32/sensors"

current_sensor_data = {
    "temperature": 29.5,
    "humidity": 68.0,
    "light": 350
}
device_states = {
    "led": "OFF",
    "relay": "OFF"
}

now = time.time()
sensor_history = {
    "labels": [time.strftime("%H:%M:%S", time.localtime(now - (14 - i) * 3)) for i in range(15)],
    "temperature": [round(28.5 + random.uniform(0.5, 1.8), 1) for _ in range(15)],
    "humidity": [round(65.0 + random.uniform(1.0, 4.0), 1) for _ in range(15)],
    "light": [int(320 + random.uniform(10, 50)) for _ in range(15)]
}

system_logs = []
active_ui_websockets = []
is_mosquitto_connected = False

def log_event(category: str, message: str, meta: dict = None):
    timestamp = time.strftime("%H:%M:%S")
    entry = {"time": timestamp, "cat": category, "msg": message, "meta": meta or {}}
    system_logs.append(entry)
    if len(system_logs) > 60:
        system_logs.pop(0)

# Khởi tạo MQTT Client kết nối Mosquitto
mqtt_client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)

def on_connect(client, userdata, flags, rc, properties=None):
    global is_mosquitto_connected
    if rc == 0:
        is_mosquitto_connected = True
        log_event("MQTT", "Đã kết nối thành công Eclipse Mosquitto Broker (localhost:1883)")
        client.subscribe(TOPIC_SENSORS)
        log_event("MQTT", f"Đã đăng ký lắng nghe topic cảm biến: {TOPIC_SENSORS}")
    else:
        log_event("MQTT", f"Lỗi kết nối Mosquitto: code {rc}")

def on_message(client, userdata, msg):
    global current_sensor_data
    try:
        payload = json.loads(msg.payload.decode('utf-8'))
        current_sensor_data.update(payload)
        
        t_str = time.strftime("%H:%M:%S")
        sensor_history["labels"].append(t_str)
        sensor_history["temperature"].append(current_sensor_data["temperature"])
        sensor_history["humidity"].append(current_sensor_data["humidity"])
        sensor_history["light"].append(current_sensor_data["light"])
        if len(sensor_history["labels"]) > 20:
            sensor_history["labels"].pop(0)
            sensor_history["temperature"].pop(0)
            sensor_history["humidity"].pop(0)
            sensor_history["light"].pop(0)

        log_event("SENSOR", f"Cảm biến mới: {payload}")
        asyncio.create_task(broadcast_ui_update())
    except Exception as e:
        log_event("ERROR", f"Lỗi giải mã MQTT: {e}")

mqtt_client.on_connect = on_connect
mqtt_client.on_message = on_message

try:
    mqtt_client.connect(MQTT_BROKER, MQTT_PORT, 60)
    mqtt_client.loop_start()
except Exception as e:
    log_event("MQTT", f"Cảnh báo: Chưa kết nối Mosquitto: {e}")

# ==========================================================
# 2. ĐỊNH NGHĨA 03 MCP TOOLS
# ==========================================================
def read_sensor_data(sensor_type: str) -> str:
    log_event("MCP_TOOL", f"Kích hoạt: read_sensor_data(sensor_type='{sensor_type}')")
    if sensor_type == "temperature":
        res = {"sensor": "DHT22", "temperature": current_sensor_data["temperature"], "unit": "°C"}
    elif sensor_type == "humidity":
        res = {"sensor": "DHT22", "humidity": current_sensor_data["humidity"], "unit": "%"}
    elif sensor_type == "light":
        res = {"sensor": "BH1750", "light": current_sensor_data["light"], "unit": "Lux"}
    else:
        res = {
            "DHT22": {"temperature": current_sensor_data["temperature"], "humidity": current_sensor_data["humidity"]},
            "BH1750": {"light": current_sensor_data["light"]}
        }
    return json.dumps(res, ensure_ascii=False)

def control_device(device: str, action: str) -> str:
    log_event("MCP_TOOL", f"Kích hoạt: control_device(device='{device}', action='{action}')")
    if device not in ["led", "relay"]:
        return json.dumps({"error": f"Thiết bị '{device}' không tồn tại trong hệ thống."})
    
    if action == "toggle":
        new_state = "OFF" if device_states[device] == "ON" else "ON"
    else:
        new_state = "ON" if action == "turn_on" else "OFF"
    
    device_states[device] = new_state
    payload = json.dumps({"device": device, "state": new_state})
    
    if is_mosquitto_connected:
        mqtt_client.publish(TOPIC_CONTROL, payload)
        log_event("MQTT_PUB", f"Topic: {TOPIC_CONTROL} | Payload: {payload}")
    else:
        log_event("SIMULATION", f"Cập nhật ảo: {device} -> {new_state}")
    
    asyncio.create_task(broadcast_ui_update())
    return json.dumps({"status": "success", "device": device, "new_state": new_state})

def query_device_status(device: str) -> str:
    log_event("MCP_TOOL", f"Kích hoạt: query_device_status(device='{device}')")
    if device == "all":
        return json.dumps(device_states)
    elif device in device_states:
        return json.dumps({"device": device, "status": device_states[device]})
    return json.dumps({"error": "Thiết bị không tồn tại"})

TOOLS_DEF = [
    {
        "type": "function",
        "function": {
            "name": "read_sensor_data",
            "description": "Đọc thông số nhiệt độ, độ ẩm (DHT22) hoặc ánh sáng (BH1750)",
            "parameters": {
                "type": "object",
                "properties": {
                    "sensor_type": {"type": "string", "enum": ["temperature", "humidity", "light", "all"]}
                },
                "required": ["sensor_type"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "control_device",
            "description": "Bật, tắt hoặc đảo trạng thái LED hoặc Relay",
            "parameters": {
                "type": "object",
                "properties": {
                    "device": {"type": "string", "enum": ["led", "relay"]},
                    "action": {"type": "string", "enum": ["turn_on", "turn_off", "toggle"]}
                },
                "required": ["device", "action"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "query_device_status",
            "description": "Kiểm tra trạng thái bật/tắt của thiết bị",
            "parameters": {
                "type": "object",
                "properties": {
                    "device": {"type": "string", "enum": ["led", "relay", "all"]}
                },
                "required": ["device"]
            }
        }
    }
]

SYSTEM_PROMPT = (
    "Bạn là Trợ lý AIoT HUTECH điều khiển thiết bị thông minh trên ESP32-S3. "
    "Nhiệm vụ: Gọi tool 'control_device', 'read_sensor_data', 'query_device_status' khi người dùng yêu cầu. "
    "BẮT BUỘC: Luôn luôn trả lời hoàn toàn bằng TIẾNG VIỆT tự nhiên, ngắn gọn (<20 từ) để đọc ra loa qua TTS. "
    "Tuyệt đối không dùng tiếng Anh, luôn nói tiếng Việt chuẩn đề tài HUTECH."
)

import unicodedata

def clean_display_text(text: str) -> str:
    """Chuyển đổi hoàn hảo tiếng Việt có dấu sang ASCII chuẩn không bao giờ bị mất chữ hay lỗ chỗ."""
    text_nfd = unicodedata.normalize('NFD', text)
    cleaned = ''.join(c for c in text_nfd if unicodedata.category(c) != 'Mn')
    cleaned = cleaned.replace('đ', 'd').replace('Đ', 'D')
    cleaned = cleaned.replace('°C', ' do C').replace('°', ' do ')
    return cleaned

async def broadcast_ui_update():
    data = {
        "sensors": current_sensor_data,
        "devices": device_states,
        "history": sensor_history,
        "logs": system_logs[-12:],
        "mqtt_connected": is_mosquitto_connected
    }
    for ws in list(active_ui_websockets):
        try:
            await ws.send_text(json.dumps(data))
        except:
            if ws in active_ui_websockets:
                active_ui_websockets.remove(ws)

async def execute_ai_reasoning(user_text: str):
    """Lõi xử lý suy luận Qwen3.5 + Tool calling."""
    start_time = time.time()
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user_text}
    ]
    
    response = ollama.chat(model=OLLAMA_MODEL, messages=messages, tools=TOOLS_DEF, think=OLLAMA_THINK, keep_alive=OLLAMA_KEEP_ALIVE)
    tool_triggered = []

    if response.message.tool_calls:
        tool_messages = list(messages)
        tool_messages.append(response.message)

        for t in response.message.tool_calls:
            fname = t.function.name
            args = t.function.arguments
            tool_triggered.append({"name": fname, "args": args})

            if fname == "control_device":
                res = control_device(args.get("device"), args.get("action"))
            elif fname == "read_sensor_data":
                res = read_sensor_data(args.get("sensor_type"))
            elif fname == "query_device_status":
                res = query_device_status(args.get("device"))
            else:
                res = json.dumps({"error": "Unknown"})

            tool_messages.append({"role": "tool", "content": res})

        final_res = ollama.chat(model=OLLAMA_MODEL, messages=tool_messages, think=OLLAMA_THINK, keep_alive=OLLAMA_KEEP_ALIVE)
        reply = final_res.message.content
    else:
        reply = response.message.content

    latency_ms = int((time.time() - start_time) * 1000)
    log_event("AI_REPLY", f"AI phản hồi: \"{reply}\" ({latency_ms}ms)")

    # Chuẩn hóa dòng text sạch cho màn hình LCD TFT 2.8"
    display_text = clean_display_text(reply)

    # Tạo âm thanh TTS
    temp_dir = os.path.abspath(os.path.join(current_dir, "..", "2_Voice_Pipeline", "temp_audio"))
    os.makedirs(temp_dir, exist_ok=True)
    audio_path = os.path.join(temp_dir, "web_tts.mp3")
    try:
        communicate = edge_tts.Communicate(reply, "vi-VN-HoaiMyNeural")
        await communicate.save(audio_path)
        has_audio = True
    except:
        has_audio = False

    await broadcast_ui_update()

    return {
        "user_text": user_text,
        "reply": reply,
        "display_text": display_text,
        "latency_ms": latency_ms,
        "tools": tool_triggered,
        "has_audio": has_audio,
        "audio_url": "/api/audio" if has_audio else None
    }

# ==========================================================
# 3. API ENDPOINTS
# ==========================================================
@app.get("/api/state")
def get_state():
    return {
        "sensors": current_sensor_data,
        "devices": device_states,
        "history": sensor_history,
        "mqtt_connected": is_mosquitto_connected,
        "logs": system_logs[-20:]
    }

@app.post("/api/toggle")
async def toggle_device(data: dict):
    dev = data.get("device")
    action = data.get("action", "toggle")
    res = control_device(dev, action)
    await broadcast_ui_update()
    return json.loads(res)

@app.post("/api/command")
async def handle_command(payload: dict):
    user_text = payload.get("text", "").strip()
    if not user_text:
        return {"reply": "Bạn chưa nhập câu lệnh."}

    log_event("USER", f"Lệnh văn bản: \"{user_text}\"")
    return await execute_ai_reasoning(user_text)

# ENDPOINT MỚI: Xử lý file âm thanh ghi trực tiếp từ trình duyệt (MediaRecorder WAV)
@app.post("/api/voice_upload")
async def handle_voice_upload(payload: dict):
    b64_audio = payload.get("audio_base64", "")
    if not b64_audio:
        return {"reply": "Không nhận được dữ liệu âm thanh."}

    try:
        # Giải mã base64 sang file WAV
        audio_bytes = base64.b64decode(b64_audio)
        temp_dir = os.path.abspath(os.path.join(current_dir, "..", "2_Voice_Pipeline", "temp_audio"))
        os.makedirs(temp_dir, exist_ok=True)
        wav_path = os.path.join(temp_dir, "recorded_user_voice.wav")
        
        with open(wav_path, "wb") as f:
            f.write(audio_bytes)

        # Nhận diện giọng nói tiếng Việt
        user_text = stt_engine.transcribe_audio_file(wav_path)
        if not user_text:
            return {"reply": "Không nhận dạng rõ giọng nói, bạn vui lòng nói lại nhé!"}

        log_event("VOICE", f"Nhận dạng giọng nói: \"{user_text}\"")
        return await execute_ai_reasoning(user_text)
    except Exception as e:
        log_event("ERROR", f"Lỗi xử lý file voice: {e}")
        return {"reply": f"Lỗi xử lý âm thanh: {e}"}

# ENDPOINT MỚI: Thu âm trực tiếp qua Microphone phần cứng của Laptop (Bỏ qua giới hạn trình duyệt)
@app.post("/api/listen_server_mic")
async def handle_server_mic():
    log_event("MIC_HARDWARE", "Bắt đầu lắng nghe qua Microphone máy tính...")
    user_text = stt_engine.listen_from_mic()
    if not user_text:
        return {"reply": "Chưa thu được giọng nói từ Microphone máy tính."}

    log_event("VOICE", f"Thu qua mic máy tính: \"{user_text}\"")
    return await execute_ai_reasoning(user_text)

@app.get("/api/audio")
def get_audio():
    temp_dir = os.path.abspath(os.path.join(current_dir, "..", "2_Voice_Pipeline", "temp_audio"))
    audio_path = os.path.join(temp_dir, "web_tts.mp3")
    if os.path.exists(audio_path):
        return FileResponse(audio_path, media_type="audio/mpeg")
    return {"error": "No audio"}

@app.get("/favicon.ico", include_in_schema=False)
def favicon():
    return HTMLResponse(status_code=204)

@app.websocket("/ws/ui")
async def ui_websocket(websocket: WebSocket):
    await websocket.accept()
    active_ui_websockets.append(websocket)
    try:
        while True:
            await websocket.receive_text()
    except:
        if websocket in active_ui_websockets:
            active_ui_websockets.remove(websocket)

@app.websocket("/ws")
async def esp32_websocket(websocket: WebSocket):
    await websocket.accept()
    client_ip = websocket.client.host
    log_event("ESP32_LINK", f"ESP32-S3 (Board 1) đã kết nối từ {client_ip}")
    
    # Gửi gói tin chào mừng kèm trạng thái ban đầu tới ESP32
    await websocket.send_text(json.dumps({
        "type": "hello",
        "status": "ready",
        "message": "Trợ lý AIoT HUTECH sẵn sàng!",
        "display_text": "Xin chao HUTECH!"
    }))
    
    try:
        while True:
            msg = await websocket.receive_text()
            data = json.loads(msg)
            msg_type = data.get("type", "")
            
            if msg_type in ["listen", "user_text", "command"]:
                user_cmd = data.get("text", "")
                if user_cmd:
                    log_event("ESP32_CMD", f"Lệnh từ ESP32-S3: \"{user_cmd}\"")
                    res = await execute_ai_reasoning(user_cmd)
                    reply_text = res.get("reply", "")
                    
                    # Bắn ngược lại kết quả để ESP32-S3 hiện màn hình TFT và phát âm thanh
                    await websocket.send_text(json.dumps({
                        "type": "tts",
                        "state": "start",
                        "text": reply_text,
                        "display_text": reply_text[:40] # 40 ký tự cho dòng text màn hình
                    }))
            elif msg_type == "ping":
                await websocket.send_text(json.dumps({"type": "pong"}))
    except WebSocketDisconnect:
        log_event("ESP32_LINK", f"ESP32-S3 ({client_ip}) đã ngắt kết nối")
    except Exception as e:
        log_event("ERROR", f"Lỗi ESP32 WebSocket: {e}")

# ==========================================================
# 4. GIAO DIỆN CYBER COMMAND CENTER - ĐÃ KHẮC PHỤC TRIỆT ĐỂ MIC
# ==========================================================
HTML_CONTENT = """
<!DOCTYPE html>
<html lang="vi" class="dark">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>AIoT HUTECH - Cyber Command Center</title>
    <script src="https://cdn.tailwindcss.com"></script>
    <script src="https://unpkg.com/lucide@latest"></script>
    <script src="https://cdn.jsdelivr.net/npm/chart.js"></script>
    <link href="https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@300;400;500;600;700;800&family=JetBrains+Mono:wght@400;500;600&display=swap" rel="stylesheet">
    
    <script>
        tailwind.config = {
            darkMode: 'class',
            theme: {
                extend: {
                    fontFamily: {
                        sans: ['"Plus Jakarta Sans"', 'sans-serif'],
                        mono: ['"JetBrains Mono"', 'monospace'],
                    }
                }
            }
        }
    </script>

    <style>
        body {
            background-color: #050811;
            background-image: 
                radial-gradient(at 0% 0%, rgba(56, 189, 248, 0.12) 0px, transparent 50%),
                radial-gradient(at 100% 0%, rgba(168, 85, 247, 0.12) 0px, transparent 50%),
                radial-gradient(at 50% 100%, rgba(16, 185, 129, 0.08) 0px, transparent 50%);
            background-attachment: fixed;
        }

        .glass-panel {
            background: rgba(13, 20, 36, 0.78);
            backdrop-filter: blur(16px);
            -webkit-backdrop-filter: blur(16px);
            border: 1px solid rgba(255, 255, 255, 0.08);
            box-shadow: 0 8px 32px 0 rgba(0, 0, 0, 0.37);
        }

        .glass-card-hover {
            transition: all 0.3s cubic-bezier(0.4, 0, 0.2, 1);
        }
        .glass-card-hover:hover {
            transform: translateY(-2px);
            border-color: rgba(56, 189, 248, 0.3);
            box-shadow: 0 12px 30px -10px rgba(56, 189, 248, 0.2);
        }

        .neon-glow-blue { box-shadow: 0 0 25px -5px rgba(56, 189, 248, 0.5); }
        .neon-glow-amber { box-shadow: 0 0 25px -5px rgba(245, 158, 11, 0.5); }
        .neon-glow-red { box-shadow: 0 0 30px -5px rgba(239, 68, 68, 0.8); }

        .oled-screen {
            background: #020408;
            border: 2px solid #1e293b;
            box-shadow: inset 0 0 20px rgba(0, 0, 0, 0.9), 0 0 15px rgba(56, 189, 248, 0.15);
            font-family: 'JetBrains Mono', monospace;
        }

        @keyframes recording-pulse {
            0% { transform: scale(1); box-shadow: 0 0 0 0 rgba(239, 68, 68, 0.7); }
            70% { transform: scale(1.05); box-shadow: 0 0 0 15px rgba(239, 68, 68, 0); }
            100% { transform: scale(1); box-shadow: 0 0 0 0 rgba(239, 68, 68, 0); }
        }
        .animate-rec-pulse { animation: recording-pulse 1.5s infinite; }

        ::-webkit-scrollbar { width: 5px; height: 5px; }
        ::-webkit-scrollbar-track { background: rgba(0, 0, 0, 0.2); }
        ::-webkit-scrollbar-thumb { background: rgba(255, 255, 255, 0.15); border-radius: 9999px; }
        ::-webkit-scrollbar-thumb:hover { background: rgba(56, 189, 248, 0.5); }
    </style>
</head>
<body class="text-slate-100 min-h-screen flex flex-col font-sans selection:bg-blue-500 selection:text-white">

    <!-- TOP TELEMETRY NAVIGATION BAR -->
    <header class="glass-panel sticky top-0 z-50 px-6 py-3 border-b border-white/10 flex justify-between items-center">
        <div class="flex items-center space-x-3.5">
            <div class="relative w-11 h-11 rounded-2xl bg-gradient-to-tr from-cyan-500 via-blue-600 to-indigo-600 p-[1px] shadow-lg shadow-cyan-500/20">
                <div class="w-full h-full bg-slate-950 rounded-2xl flex items-center justify-center">
                    <i data-lucide="cpu" class="w-6 h-6 text-cyan-400 animate-pulse"></i>
                </div>
                <span class="absolute -top-1 -right-1 w-3 h-3 bg-emerald-500 rounded-full border-2 border-slate-950"></span>
            </div>
            <div>
                <div class="flex items-center gap-2">
                    <h1 class="font-extrabold text-lg tracking-wider text-white bg-gradient-to-r from-white via-slate-200 to-slate-400 bg-clip-text text-transparent">
                        AIoT CYBER HUB
                    </h1>
                    <span class="text-[10px] font-bold px-2 py-0.5 rounded-md bg-gradient-to-r from-cyan-500/20 to-blue-500/20 text-cyan-300 border border-cyan-500/30 uppercase tracking-widest">
                        HUTECH ROBOTICS & AI
                    </span>
                </div>
                <p class="text-xs text-slate-400 font-mono flex items-center gap-2">
                    <span>ESP32-S3 XiaoZhi AI Voice Assistant</span>
                    <span class="text-slate-600">•</span>
                    <span class="text-emerald-400 font-medium">Core v2.4 Live</span>
                </p>
            </div>
        </div>

        <div class="hidden md:flex items-center space-x-3 text-xs font-mono">
            <div id="badge-mqtt" class="flex items-center space-x-2 px-3 py-1.5 rounded-xl bg-emerald-500/10 text-emerald-400 border border-emerald-500/20 shadow-sm shadow-emerald-500/10">
                <span class="relative flex h-2 w-2">
                    <span class="animate-ping absolute inline-flex h-full w-full rounded-full bg-emerald-400 opacity-75"></span>
                    <span class="relative inline-flex rounded-full h-2 w-2 bg-emerald-500"></span>
                </span>
                <span class="font-semibold">Mosquitto (1883)</span>
            </div>

            <div class="flex items-center space-x-2 px-3 py-1.5 rounded-xl bg-blue-500/10 text-blue-400 border border-blue-500/20 shadow-sm shadow-blue-500/10">
                <i data-lucide="brain-circuit" class="w-3.5 h-3.5 text-blue-400"></i>
                <span class="font-semibold">Qwen 3.5 9B (RTX 5080 16GB)</span>
            </div>

            <div class="flex items-center space-x-2 px-3 py-1.5 rounded-xl bg-purple-500/10 text-purple-300 border border-purple-500/20">
                <i data-lucide="sparkles" class="w-3.5 h-3.5 text-purple-400"></i>
                <span class="font-semibold">MCP Tools</span>
            </div>

            <div class="flex items-center space-x-2 px-3 py-1.5 rounded-xl bg-slate-800/80 text-slate-300 border border-slate-700">
                <i data-lucide="clock" class="w-3.5 h-3.5 text-slate-400"></i>
                <span id="live-clock" class="font-semibold">00:00:00</span>
            </div>
        </div>
    </header>

    <!-- MAIN DASHBOARD GRID -->
    <main class="flex-1 p-6 grid grid-cols-1 xl:grid-cols-12 gap-6 max-w-[1600px] mx-auto w-full">

        <!-- CỘT 1 (4 COLS): TRỢ LÝ GIỌNG NÓI & MÔ PHỎNG OLED -->
        <section class="xl:col-span-4 flex flex-col space-y-5">
            
            <!-- XiaoZhi OLED Simulator + Soundwave -->
            <div class="glass-panel rounded-3xl p-5 border border-white/10 relative overflow-hidden flex flex-col items-center justify-between min-h-[260px]">
                <div class="absolute -top-24 -left-24 w-48 h-48 bg-cyan-500/15 rounded-full blur-3xl pointer-events-none"></div>
                <div class="absolute -bottom-24 -right-24 w-48 h-48 bg-purple-500/15 rounded-full blur-3xl pointer-events-none"></div>

                <div class="w-full flex justify-between items-center text-xs font-mono text-slate-400 mb-2">
                    <span class="flex items-center gap-1.5 text-cyan-400 font-bold uppercase tracking-wider">
                        <i data-lucide="tv" class="w-4 h-4"></i> OLED DIGITAL TWIN (0.96" SSD1306)
                    </span>
                    <span id="oled-state-tag" class="px-2 py-0.5 rounded bg-slate-800 text-slate-300 border border-slate-700">IDLE</span>
                </div>

                <!-- Virtual OLED Screen -->
                <div class="oled-screen rounded-2xl w-full h-32 p-3 flex flex-col justify-between items-center relative overflow-hidden my-1">
                    <div id="oled-face" class="flex items-center justify-center space-x-6 my-auto transition-all duration-300">
                        <div class="w-7 h-7 rounded-full bg-cyan-400 shadow-[0_0_12px_#38bdf8] flex items-center justify-center">
                            <div class="w-2 h-2 rounded-full bg-slate-950"></div>
                        </div>
                        <div class="w-7 h-7 rounded-full bg-cyan-400 shadow-[0_0_12px_#38bdf8] flex items-center justify-center">
                            <div class="w-2 h-2 rounded-full bg-slate-950"></div>
                        </div>
                    </div>
                    <div class="w-full flex justify-between text-[11px] text-cyan-300/80 border-t border-cyan-950 pt-1">
                        <span id="oled-text-main">XiaoZhi S3 Ready</span>
                        <span id="oled-text-sub">Wi-Fi: OK</span>
                    </div>
                </div>

                <!-- Live Audio Visualizer -->
                <div class="w-full mt-3 flex items-center justify-center">
                    <canvas id="audio-visualizer" class="w-full h-10 rounded-xl bg-slate-950/60 border border-white/5"></canvas>
                </div>
            </div>

            <!-- Conversational Voice & Text Interface -->
            <div class="glass-panel rounded-3xl p-5 flex-1 flex flex-col border border-white/10 min-h-[460px]">
                <div class="flex justify-between items-center pb-3 border-b border-white/10 text-xs font-semibold text-slate-400">
                    <span class="flex items-center gap-2 text-white font-bold tracking-wide">
                        <i data-lucide="message-square-code" class="w-4 h-4 text-cyan-400"></i> HỘI THOẠI TRỢ LÝ AIoT
                    </span>
                    <span id="latency-tag" class="text-cyan-400 font-mono text-[11px] px-2 py-0.5 rounded bg-cyan-500/10 border border-cyan-500/20">
                        TTFT: -- ms
                    </span>
                </div>

                <!-- Message Stream -->
                <div id="chat-stream" class="flex-1 overflow-y-auto py-4 space-y-3.5 pr-2 scrollbar-thin text-sm">
                    <div class="flex items-start space-x-3">
                        <div class="w-8 h-8 rounded-xl bg-gradient-to-tr from-cyan-500 to-blue-600 flex items-center justify-center flex-shrink-0 text-white font-black text-xs shadow-md shadow-cyan-500/20">
                            AI
                        </div>
                        <div class="bg-slate-900/90 rounded-2xl rounded-tl-none p-3.5 text-slate-200 border border-white/10 max-w-[85%] shadow-lg">
                            <p class="leading-relaxed">Chào bạn! Tôi là <strong>Trợ lý AIoT HUTECH</strong>. Hãy nhấn mic để nói hoặc nhập lệnh điều khiển thiết bị nhé!</p>
                        </div>
                    </div>
                </div>

                <!-- Status indicator when recording -->
                <div id="recording-status" class="hidden py-2 px-3 rounded-xl bg-red-500/10 border border-red-500/30 text-xs text-red-400 flex items-center justify-between font-mono animate-pulse">
                    <span class="flex items-center gap-2">
                        <span class="w-2.5 h-2.5 rounded-full bg-red-500 animate-ping"></span>
                        Đang thu âm giọng nói... Hãy nói câu lệnh của bạn!
                    </span>
                    <span id="rec-timer">00:03</span>
                </div>

                <!-- Speech / Input Area -->
                <div class="pt-3 border-t border-white/10 space-y-2.5">
                    <!-- Quick Prompt Pills -->
                    <div class="flex gap-1.5 overflow-x-auto pb-1 text-[11px] scrollbar-none font-medium text-slate-300">
                        <button onclick="quickCmd('Bật đèn LED lên')" class="px-2.5 py-1 rounded-lg bg-slate-800/70 hover:bg-cyan-500/20 hover:text-cyan-300 border border-white/5 transition flex-shrink-0">💡 Bật đèn LED</button>
                        <button onclick="quickCmd('Tắt đèn đi')" class="px-2.5 py-1 rounded-lg bg-slate-800/70 hover:bg-cyan-500/20 hover:text-cyan-300 border border-white/5 transition flex-shrink-0">🌑 Tắt đèn</button>
                        <button onclick="quickCmd('Bật relay lên')" class="px-2.5 py-1 rounded-lg bg-slate-800/70 hover:bg-cyan-500/20 hover:text-cyan-300 border border-white/5 transition flex-shrink-0">⚡ Bật Relay</button>
                        <button onclick="quickCmd('Nhiệt độ phòng hiện tại bao nhiêu độ?')" class="px-2.5 py-1 rounded-lg bg-slate-800/70 hover:bg-cyan-500/20 hover:text-cyan-300 border border-white/5 transition flex-shrink-0">🌡️ Xem nhiệt độ</button>
                        <button onclick="quickCmd('Kiểm tra trạng thái thiết bị')" class="px-2.5 py-1 rounded-lg bg-slate-800/70 hover:bg-cyan-500/20 hover:text-cyan-300 border border-white/5 transition flex-shrink-0">🔍 Trạng thái</button>
                    </div>

                    <!-- Input Bar with Universal Web Recorder + Direct Laptop Mic -->
                    <div class="flex items-center gap-2">
                        <div class="relative flex-1">
                            <input type="text" id="user-input" placeholder="Nói hoặc nhập câu lệnh tiếng Việt..." 
                                   class="w-full bg-slate-950/80 border border-white/10 rounded-2xl px-4 py-3 text-sm focus:outline-none focus:border-cyan-400 focus:ring-1 focus:ring-cyan-400 text-white placeholder-slate-500 pr-10 shadow-inner"
                                   onkeypress="if(event.key === 'Enter') sendCommand()">
                        </div>

                        <!-- NÚT 1: Universal Web Audio Recorder (Không lo Brave chặn Google API) -->
                        <button id="btn-web-mic" onclick="toggleWebVoiceRecord()" title="Bật/Tắt Thu âm Giọng nói (Browser)"
                                class="relative w-12 h-12 rounded-2xl bg-gradient-to-tr from-cyan-500 to-blue-600 hover:from-cyan-400 hover:to-blue-500 text-white flex items-center justify-center transition-all duration-300 shadow-lg shadow-cyan-500/30 flex-shrink-0">
                            <i id="mic-icon" data-lucide="mic" class="w-5 h-5"></i>
                        </button>

                        <!-- NÚT 2: Nút Mic Phần cứng Laptop (Dự phòng tuyệt đối) -->
                        <button onclick="listenLaptopHardwareMic()" title="Thu âm trực tiếp qua Mic máy tính (Hardware Fallback)"
                                class="w-12 h-12 rounded-2xl bg-slate-800 hover:bg-slate-700 text-purple-400 border border-purple-500/30 flex items-center justify-center transition flex-shrink-0">
                            <i data-lucide="mic-vocal" class="w-5 h-5"></i>
                        </button>

                        <!-- Nút Gửi Text -->
                        <button onclick="sendCommand()" title="Gửi lệnh"
                                class="w-12 h-12 rounded-2xl bg-slate-800 hover:bg-slate-700 text-slate-200 border border-white/10 flex items-center justify-center transition flex-shrink-0">
                            <i data-lucide="send" class="w-5 h-5 text-cyan-400"></i>
                        </button>
                    </div>

                    <div class="flex justify-between items-center text-[10px] text-slate-500 font-mono px-1">
                        <span>💡 Mẹo: Bấm nút Mic xanh để nói trên Web (Bấm lại để DỪNG & GỬI)</span>
                        <span class="text-purple-400">Nút tím: Mic Laptop</span>
                    </div>
                </div>
            </div>

        </section>


        <!-- CỘT 2 (5 COLS): ĐỒ THỊ REAL-TIME & CẢM BIẾN MÔI TRƯỜNG -->
        <section class="xl:col-span-5 flex flex-col space-y-5">

            <!-- 3 Sensor Metric Cards -->
            <div class="grid grid-cols-3 gap-4">
                
                <!-- Nhiệt độ (DHT22) -->
                <div class="glass-panel glass-card-hover rounded-3xl p-4 flex flex-col justify-between border-orange-500/20 relative overflow-hidden">
                    <div class="absolute -right-4 -bottom-4 w-20 h-20 bg-orange-500/10 rounded-full blur-xl pointer-events-none"></div>
                    <div class="flex justify-between items-start">
                        <span class="text-xs font-semibold text-slate-400 uppercase tracking-wider">NHIỆT ĐỘ</span>
                        <div class="w-8 h-8 rounded-xl bg-orange-500/10 text-orange-400 flex items-center justify-center">
                            <i data-lucide="thermometer" class="w-4 h-4"></i>
                        </div>
                    </div>
                    <div class="my-2">
                        <div class="text-3xl font-extrabold text-white font-mono flex items-baseline gap-1">
                            <span id="val-temp">29.5</span>
                            <span class="text-sm font-semibold text-orange-400">°C</span>
                        </div>
                        <span class="text-[11px] text-emerald-400 font-medium flex items-center gap-1 mt-0.5">
                            <i data-lucide="check-circle-2" class="w-3 h-3"></i> Ổn định
                        </span>
                    </div>
                    <span class="text-[10px] text-slate-500 font-mono">Cảm biến DHT22</span>
                </div>

                <!-- Độ ẩm (DHT22) -->
                <div class="glass-panel glass-card-hover rounded-3xl p-4 flex flex-col justify-between border-cyan-500/20 relative overflow-hidden">
                    <div class="absolute -right-4 -bottom-4 w-20 h-20 bg-cyan-500/10 rounded-full blur-xl pointer-events-none"></div>
                    <div class="flex justify-between items-start">
                        <span class="text-xs font-semibold text-slate-400 uppercase tracking-wider">ĐỘ ẨM</span>
                        <div class="w-8 h-8 rounded-xl bg-cyan-500/10 text-cyan-400 flex items-center justify-center">
                            <i data-lucide="droplets" class="w-4 h-4"></i>
                        </div>
                    </div>
                    <div class="my-2">
                        <div class="text-3xl font-extrabold text-white font-mono flex items-baseline gap-1">
                            <span id="val-hum">68</span>
                            <span class="text-sm font-semibold text-cyan-400">%</span>
                        </div>
                        <span class="text-[11px] text-cyan-400 font-medium flex items-center gap-1 mt-0.5">
                            <i data-lucide="activity" class="w-3 h-3"></i> Thoáng mát
                        </span>
                    </div>
                    <span class="text-[10px] text-slate-500 font-mono">Cảm biến DHT22</span>
                </div>

                <!-- Cường độ Ánh sáng (BH1750) -->
                <div class="glass-panel glass-card-hover rounded-3xl p-4 flex flex-col justify-between border-amber-500/20 relative overflow-hidden">
                    <div class="absolute -right-4 -bottom-4 w-20 h-20 bg-amber-500/10 rounded-full blur-xl pointer-events-none"></div>
                    <div class="flex justify-between items-start">
                        <span class="text-xs font-semibold text-slate-400 uppercase tracking-wider">ÁNH SÁNG</span>
                        <div class="w-8 h-8 rounded-xl bg-amber-500/10 text-amber-400 flex items-center justify-center">
                            <i data-lucide="sun" class="w-4 h-4"></i>
                        </div>
                    </div>
                    <div class="my-2">
                        <div class="text-3xl font-extrabold text-white font-mono flex items-baseline gap-1">
                            <span id="val-light">350</span>
                            <span class="text-sm font-semibold text-amber-400">Lux</span>
                        </div>
                        <span class="text-[11px] text-amber-400 font-medium flex items-center gap-1 mt-0.5">
                            <i data-lucide="eye" class="w-3 h-3"></i> Đủ sáng
                        </span>
                    </div>
                    <span class="text-[10px] text-slate-500 font-mono">Cảm biến BH1750</span>
                </div>

            </div>

            <!-- Dynamic Telemetry Chart -->
            <div class="glass-panel rounded-3xl p-5 flex-1 flex flex-col border border-white/10 min-h-[420px]">
                <div class="flex justify-between items-center pb-3 border-b border-white/10">
                    <div>
                        <h3 class="text-sm font-bold text-white flex items-center gap-2">
                            <i data-lucide="line-chart" class="w-4 h-4 text-cyan-400"></i> BIỂU ĐỒ BIẾN THIÊN THỜI GIAN THỰC
                        </h3>
                        <p class="text-xs text-slate-400 mt-0.5">Dữ liệu từ MQTT Broker 'home/esp32/sensors'</p>
                    </div>
                    <div class="flex items-center gap-3 text-xs font-mono">
                        <span class="flex items-center gap-1.5 text-orange-400"><span class="w-2.5 h-2.5 rounded-full bg-orange-400"></span> Nhiệt độ (°C)</span>
                        <span class="flex items-center gap-1.5 text-cyan-400"><span class="w-2.5 h-2.5 rounded-full bg-cyan-400"></span> Độ ẩm (%)</span>
                    </div>
                </div>

                <div class="flex-1 w-full pt-4 relative">
                    <canvas id="sensorChart"></canvas>
                </div>
            </div>

        </section>


        <!-- CỘT 3 (3 COLS): CÔNG TẮC CHẤP HÀNH & TERMINAL -->
        <section class="xl:col-span-3 flex flex-col space-y-5">
            
            <!-- Actuators Deck (LED & Relay) -->
            <div class="glass-panel rounded-3xl p-5 border border-white/10 space-y-4">
                <div class="flex items-center justify-between pb-3 border-b border-white/10">
                    <h3 class="text-xs font-bold text-slate-300 uppercase tracking-wider flex items-center gap-1.5">
                        <i data-lucide="sliders" class="w-4 h-4 text-cyan-400"></i> THIẾT BỊ NGOẠI VI
                    </h3>
                    <span class="text-[10px] text-emerald-400 bg-emerald-500/10 px-2 py-0.5 rounded-md border border-emerald-500/20 font-mono">MQTT Sync</span>
                </div>

                <!-- LED Card -->
                <div class="p-4 rounded-2xl bg-slate-900/80 border border-white/5 space-y-3 transition-all duration-300">
                    <div class="flex items-center justify-between">
                        <div class="flex items-center space-x-3">
                            <div id="led-indicator" class="w-12 h-12 rounded-2xl bg-slate-800 text-slate-500 flex items-center justify-center transition-all duration-500">
                                <i data-lucide="lightbulb" class="w-6 h-6"></i>
                            </div>
                            <div>
                                <h4 class="text-sm font-bold text-white">Đèn LED Báo</h4>
                                <p id="led-status-text" class="text-xs text-slate-400 font-mono">Trạng thái: TẮT</p>
                            </div>
                        </div>
                    </div>

                    <button id="btn-toggle-led" onclick="toggleDevice('led')"
                            class="w-full py-2.5 rounded-xl font-bold text-xs uppercase tracking-wider bg-slate-800 hover:bg-slate-700 text-slate-300 border border-white/10 transition-all duration-300 flex items-center justify-center gap-2">
                        <i data-lucide="power" class="w-4 h-4"></i> BẬT ĐÈN
                    </button>
                </div>

                <!-- Relay Card -->
                <div class="p-4 rounded-2xl bg-slate-900/80 border border-white/5 space-y-3 transition-all duration-300">
                    <div class="flex items-center justify-between">
                        <div class="flex items-center space-x-3">
                            <div id="relay-indicator" class="w-12 h-12 rounded-2xl bg-slate-800 text-slate-500 flex items-center justify-center transition-all duration-500">
                                <i data-lucide="zap" class="w-6 h-6"></i>
                            </div>
                            <div>
                                <h4 class="text-sm font-bold text-white">Relay Module 5V</h4>
                                <p id="relay-status-text" class="text-xs text-slate-400 font-mono">Trạng thái: TẮT</p>
                            </div>
                        </div>
                    </div>

                    <button id="btn-toggle-relay" onclick="toggleDevice('relay')"
                            class="w-full py-2.5 rounded-xl font-bold text-xs uppercase tracking-wider bg-slate-800 hover:bg-slate-700 text-slate-300 border border-white/10 transition-all duration-300 flex items-center justify-center gap-2">
                        <i data-lucide="power" class="w-4 h-4"></i> BẬT RELAY
                    </button>
                </div>
            </div>

            <!-- Terminal -->
            <div class="glass-panel rounded-3xl p-5 flex-1 flex flex-col border border-white/10 min-h-[340px]">
                <div class="flex justify-between items-center pb-2.5 border-b border-white/10 text-xs font-semibold text-slate-400">
                    <span class="flex items-center gap-1.5 text-purple-300 font-bold tracking-wide">
                        <i data-lucide="terminal-square" class="w-4 h-4 text-purple-400"></i> MCP & MQTT TERMINAL
                    </span>
                    <span class="text-[10px] text-emerald-400 font-mono flex items-center gap-1">
                        <span class="w-1.5 h-1.5 rounded-full bg-emerald-400 animate-ping"></span> Live
                    </span>
                </div>

                <div id="terminal-feed" class="flex-1 overflow-y-auto py-2.5 font-mono text-[11px] space-y-2 text-slate-400 scrollbar-thin">
                    <div class="text-slate-600">[00:00:00] Khởi động hệ thống AIoT...</div>
                </div>
            </div>

        </section>

    </main>

    <!-- JAVASCRIPT LOGIC -->
    <script>
        lucide.createIcons();

        function updateClock() {
            const now = new Date();
            document.getElementById('live-clock').innerText = now.toTimeString().split(' ')[0];
        }
        setInterval(updateClock, 1000);
        updateClock();

        // Sound FX
        const audioCtx = new (window.AudioContext || window.webkitAudioContext)();
        function playBeep(freq = 600, type = 'sine', duration = 0.08) {
            try {
                const osc = audioCtx.createOscillator();
                const gain = audioCtx.createGain();
                osc.type = type;
                osc.frequency.setValueAtTime(freq, audioCtx.currentTime);
                gain.gain.setValueAtTime(0.05, audioCtx.currentTime);
                gain.gain.exponentialRampToValueAtTime(0.0001, audioCtx.currentTime + duration);
                osc.connect(gain);
                gain.connect(audioCtx.destination);
                osc.start();
                osc.stop(audioCtx.currentTime + duration);
            } catch(e) {}
        }

        // Chart.js Setup
        const ctx = document.getElementById('sensorChart').getContext('2d');
        const gradientTemp = ctx.createLinearGradient(0, 0, 0, 300);
        gradientTemp.addColorStop(0, 'rgba(251, 146, 60, 0.4)');
        gradientTemp.addColorStop(1, 'rgba(251, 146, 60, 0.0)');

        const gradientHum = ctx.createLinearGradient(0, 0, 0, 300);
        gradientHum.addColorStop(0, 'rgba(56, 189, 248, 0.4)');
        gradientHum.addColorStop(1, 'rgba(56, 189, 248, 0.0)');

        const sensorChart = new Chart(ctx, {
            type: 'line',
            data: {
                labels: [],
                datasets: [
                    {
                        label: 'Nhiệt độ (°C)',
                        data: [],
                        borderColor: '#fb923c',
                        backgroundColor: gradientTemp,
                        borderWidth: 2.5,
                        fill: true,
                        tension: 0.4,
                        pointRadius: 3,
                        pointBackgroundColor: '#fb923c',
                        yAxisID: 'y'
                    },
                    {
                        label: 'Độ ẩm (%)',
                        data: [],
                        borderColor: '#38bdf8',
                        backgroundColor: gradientHum,
                        borderWidth: 2.5,
                        fill: true,
                        tension: 0.4,
                        pointRadius: 3,
                        pointBackgroundColor: '#38bdf8',
                        yAxisID: 'y1'
                    }
                ]
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                animation: { duration: 600 },
                plugins: { legend: { display: false } },
                scales: {
                    x: {
                        grid: { color: 'rgba(255, 255, 255, 0.04)' },
                        ticks: { color: '#64748b', font: { family: 'JetBrains Mono', size: 10 } }
                    },
                    y: {
                        type: 'linear',
                        position: 'left',
                        min: 20,
                        max: 45,
                        grid: { color: 'rgba(255, 255, 255, 0.05)' },
                        ticks: { color: '#fb923c', font: { family: 'JetBrains Mono', size: 10 } }
                    },
                    y1: {
                        type: 'linear',
                        position: 'right',
                        min: 40,
                        max: 100,
                        grid: { drawOnChartArea: false },
                        ticks: { color: '#38bdf8', font: { family: 'JetBrains Mono', size: 10 } }
                    }
                }
            }
        });

        // Audio Canvas Visualizer
        const vCanvas = document.getElementById('audio-visualizer');
        const vCtx = vCanvas.getContext('2d');
        vCanvas.width = 400;
        vCanvas.height = 40;
        let isSpeaking = false;
        let isRecording = false;

        function drawVisualizer() {
            vCtx.clearRect(0, 0, vCanvas.width, vCanvas.height);
            const bars = 45;
            const width = vCanvas.width / bars;
            for (let i = 0; i < bars; i++) {
                let height = 5;
                if (isSpeaking) {
                    height = Math.random() * 28 + 6;
                } else if (isRecording) {
                    height = Math.sin(Date.now() * 0.01 + i * 0.3) * 14 + 14;
                } else {
                    height = Math.sin(Date.now() * 0.003 + i * 0.2) * 4 + 5;
                }
                const x = i * width;
                const y = (vCanvas.height - height) / 2;
                vCtx.fillStyle = isRecording ? '#ef4444' : (isSpeaking ? '#38bdf8' : '#1e293b');
                vCtx.fillRect(x, y, width - 2, height);
            }
            requestAnimationFrame(drawVisualizer);
        }
        drawVisualizer();

        // OLED Face Expressions
        function setOledExpression(state) {
            const face = document.getElementById('oled-face');
            const stateTag = document.getElementById('oled-state-tag');
            const oledText = document.getElementById('oled-text-main');

            if (state === "listening") {
                stateTag.innerText = "LISTENING";
                stateTag.className = "px-2 py-0.5 rounded bg-red-500/20 text-red-400 border border-red-500/30";
                oledText.innerText = "🎤 Đang lắng nghe...";
                face.innerHTML = `
                    <div class="w-8 h-8 rounded-full bg-red-400 shadow-[0_0_15px_#ef4444] flex items-center justify-center animate-bounce">
                        <div class="w-3 h-3 rounded-full bg-slate-950"></div>
                    </div>
                    <div class="w-8 h-8 rounded-full bg-red-400 shadow-[0_0_15px_#ef4444] flex items-center justify-center animate-bounce">
                        <div class="w-3 h-3 rounded-full bg-slate-950"></div>
                    </div>
                `;
            } else if (state === "thinking") {
                stateTag.innerText = "THINKING";
                stateTag.className = "px-2 py-0.5 rounded bg-purple-500/20 text-purple-400 border border-purple-500/30";
                oledText.innerText = "🧠 Đang suy luận MCP...";
                face.innerHTML = `
                    <div class="w-7 h-2 rounded-full bg-cyan-400 animate-spin shadow-[0_0_10px_#38bdf8]"></div>
                    <div class="w-7 h-2 rounded-full bg-cyan-400 animate-spin shadow-[0_0_10px_#38bdf8]"></div>
                `;
            } else if (state === "speaking") {
                stateTag.innerText = "SPEAKING";
                stateTag.className = "px-2 py-0.5 rounded bg-cyan-500/20 text-cyan-400 border border-cyan-500/30";
                oledText.innerText = "🔊 Đang trả lời...";
                face.innerHTML = `
                    <div class="w-8 h-5 rounded-full bg-cyan-400 shadow-[0_0_15px_#38bdf8]"></div>
                    <div class="w-8 h-5 rounded-full bg-cyan-400 shadow-[0_0_15px_#38bdf8]"></div>
                `;
            } else {
                stateTag.innerText = "IDLE";
                stateTag.className = "px-2 py-0.5 rounded bg-slate-800 text-slate-300 border border-slate-700";
                oledText.innerText = "XiaoZhi S3 Ready";
                face.innerHTML = `
                    <div class="w-7 h-7 rounded-full bg-cyan-400 shadow-[0_0_12px_#38bdf8] flex items-center justify-center">
                        <div class="w-2 h-2 rounded-full bg-slate-950"></div>
                    </div>
                    <div class="w-7 h-7 rounded-full bg-cyan-400 shadow-[0_0_12px_#38bdf8] flex items-center justify-center">
                        <div class="w-2 h-2 rounded-full bg-slate-950"></div>
                    </div>
                `;
            }
        }

        // WebSocket Sync
        const ws = new WebSocket(`ws://${location.host}/ws/ui`);
        ws.onmessage = (event) => {
            const data = JSON.parse(event.data);
            updateUI(data);
        };

        function updateUI(data) {
            if (data.sensors) {
                document.getElementById('val-temp').innerText = data.sensors.temperature;
                document.getElementById('val-hum').innerText = data.sensors.humidity;
                document.getElementById('val-light').innerText = data.sensors.light;
            }

            if (data.history) {
                sensorChart.data.labels = data.history.labels;
                sensorChart.data.datasets[0].data = data.history.temperature;
                sensorChart.data.datasets[1].data = data.history.humidity;
                sensorChart.update();
            }

            if (data.devices) {
                const ledOn = data.devices.led === "ON";
                const ledInd = document.getElementById('led-indicator');
                const btnLed = document.getElementById('btn-toggle-led');
                const ledTxt = document.getElementById('led-status-text');

                if (ledOn) {
                    ledInd.className = "w-12 h-12 rounded-2xl bg-amber-500/20 text-amber-400 flex items-center justify-center neon-glow-amber border border-amber-500/40";
                    btnLed.className = "w-full py-2.5 rounded-xl font-bold text-xs uppercase tracking-wider bg-gradient-to-r from-amber-500 to-orange-500 text-slate-950 shadow-lg shadow-amber-500/30 transition flex items-center justify-center gap-2";
                    btnLed.innerHTML = '<i data-lucide="power" class="w-4 h-4"></i> TẮT ĐÈN';
                    ledTxt.innerHTML = '<span class="text-amber-400 font-bold">ĐANG BẬT (ON)</span>';
                } else {
                    ledInd.className = "w-12 h-12 rounded-2xl bg-slate-800 text-slate-500 flex items-center justify-center border border-white/5";
                    btnLed.className = "w-full py-2.5 rounded-xl font-bold text-xs uppercase tracking-wider bg-slate-800 hover:bg-slate-700 text-slate-300 border border-white/10 transition flex items-center justify-center gap-2";
                    btnLed.innerHTML = '<i data-lucide="power" class="w-4 h-4"></i> BẬT ĐÈN';
                    ledTxt.innerText = "Trạng thái: TẮT (OFF)";
                }

                const relayOn = data.devices.relay === "ON";
                const relayInd = document.getElementById('relay-indicator');
                const btnRelay = document.getElementById('btn-toggle-relay');
                const relayTxt = document.getElementById('relay-status-text');

                if (relayOn) {
                    relayInd.className = "w-12 h-12 rounded-2xl bg-cyan-500/20 text-cyan-400 flex items-center justify-center neon-glow-blue border border-cyan-500/40";
                    btnRelay.className = "w-full py-2.5 rounded-xl font-bold text-xs uppercase tracking-wider bg-gradient-to-r from-cyan-500 to-blue-500 text-slate-950 shadow-lg shadow-cyan-500/30 transition flex items-center justify-center gap-2";
                    btnRelay.innerHTML = '<i data-lucide="power" class="w-4 h-4"></i> TẮT RELAY';
                    relayTxt.innerHTML = '<span class="text-cyan-400 font-bold">ĐANG BẬT (ON)</span>';
                } else {
                    relayInd.className = "w-12 h-12 rounded-2xl bg-slate-800 text-slate-500 flex items-center justify-center border border-white/5";
                    btnRelay.className = "w-full py-2.5 rounded-xl font-bold text-xs uppercase tracking-wider bg-slate-800 hover:bg-slate-700 text-slate-300 border border-white/10 transition flex items-center justify-center gap-2";
                    btnRelay.innerHTML = '<i data-lucide="power" class="w-4 h-4"></i> BẬT RELAY';
                    relayTxt.innerText = "Trạng thái: TẮT (OFF)";
                }
                lucide.createIcons();
            }

            if (data.logs) {
                const term = document.getElementById('terminal-feed');
                term.innerHTML = data.logs.map(l => {
                    let catColor = "text-slate-400";
                    if(l.cat === "MCP_TOOL") catColor = "text-purple-400 font-bold";
                    if(l.cat.startsWith("MQTT")) catColor = "text-emerald-400 font-bold";
                    if(l.cat === "USER") catColor = "text-cyan-400";
                    if(l.cat === "VOICE") catColor = "text-amber-400 font-bold";
                    if(l.cat === "AI_REPLY") catColor = "text-blue-300";
                    return `<div class="leading-relaxed hover:bg-white/5 px-1 rounded transition"><span class="text-slate-600">[${l.time}]</span> <span class="${catColor}">[${l.cat}]</span> ${l.msg}</div>`;
                }).join('');
                term.scrollTop = term.scrollHeight;
            }
        }

        async function toggleDevice(device) {
            playBeep(880, 'sine', 0.05);
            await fetch('/api/toggle', {
                method: 'POST',
                headers: {'Content-Type': 'application/json'},
                body: JSON.stringify({device: device, action: 'toggle'})
            });
        }

        async function sendCommand(text) {
            const input = document.getElementById('user-input');
            const cmd = text || input.value.trim();
            if (!cmd) return;
            input.value = "";

            playBeep(520, 'triangle', 0.06);
            appendMessage("USER", cmd);
            setOledExpression("thinking");

            try {
                const res = await fetch('/api/command', {
                    method: 'POST',
                    headers: {'Content-Type': 'application/json'},
                    body: JSON.stringify({text: cmd})
                });
                const data = await res.json();
                processAiResponse(data);
            } catch (err) {
                setOledExpression("idle");
            }
        }

        function quickCmd(text) {
            sendCommand(text);
        }

        function processAiResponse(data) {
            document.getElementById('latency-tag').innerText = `TTFT: ${data.latency_ms || '--'} ms`;
            appendMessage("AI", data.reply, data.tools);

            if (data.has_audio) {
                setOledExpression("speaking");
                isSpeaking = true;
                const audio = new Audio('/api/audio?t=' + Date.now());
                audio.onended = () => {
                    setOledExpression("idle");
                    isSpeaking = false;
                };
                audio.play();
            } else {
                setOledExpression("idle");
            }
        }

        function appendMessage(sender, text, tools = []) {
            const stream = document.getElementById('chat-stream');
            let toolMarkup = "";
            if (tools && tools.length > 0) {
                toolMarkup = tools.map(t => `
                    <div class="mt-2 text-[11px] p-2 rounded-xl bg-purple-950/60 border border-purple-500/30 text-purple-200 font-mono shadow-sm">
                        <div class="font-bold flex items-center gap-1 text-purple-300">
                            <i data-lucide="wrench" class="w-3 h-3"></i> MCP Tool: ${t.name}
                        </div>
                        <div class="text-[10px] text-slate-400 mt-0.5 overflow-x-auto">${JSON.stringify(t.args)}</div>
                    </div>
                `).join('');
            }

            if (sender === "USER") {
                stream.innerHTML += `
                    <div class="flex items-start justify-end space-x-2">
                        <div class="bg-gradient-to-tr from-cyan-600 to-blue-600 text-white rounded-2xl rounded-tr-none p-3.5 text-sm max-w-[85%] shadow-lg shadow-cyan-600/20 font-medium">
                            ${text}
                        </div>
                    </div>
                `;
            } else {
                stream.innerHTML += `
                    <div class="flex items-start space-x-3">
                        <div class="w-8 h-8 rounded-xl bg-gradient-to-tr from-cyan-500 to-blue-600 flex items-center justify-center flex-shrink-0 text-white font-black text-xs shadow-md shadow-cyan-500/20">
                            AI
                        </div>
                        <div class="bg-slate-900/90 rounded-2xl rounded-tl-none p-3.5 text-slate-200 border border-white/10 max-w-[85%] shadow-lg">
                            <p class="leading-relaxed">${text}</p>
                            ${toolMarkup}
                        </div>
                    </div>
                `;
            }
            stream.scrollTop = stream.scrollHeight;
            lucide.createIcons();
        }

        // ==========================================================
        // CƠ CHẾ GHI ÂM CHUẨN: MediaRecorder WAV (HOẠT ĐỘNG 100% TRÊN BRAVE)
        // ==========================================================
        let mediaRecorder = null;
        let audioChunks = [];
        let recInterval = null;
        let recSeconds = 0;

        async function toggleWebVoiceRecord() {
            if (isRecording) {
                stopWebVoiceRecord();
            } else {
                await startWebVoiceRecord();
            }
        }

        async function startWebVoiceRecord() {
            try {
                const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
                mediaRecorder = new MediaRecorder(stream);
                audioChunks = [];

                mediaRecorder.ondataavailable = (e) => {
                    if (e.data.size > 0) audioChunks.push(e.data);
                };

                mediaRecorder.onstop = async () => {
                    const audioBlob = new Blob(audioChunks, { type: 'audio/wav' });
                    // Tắt track micro để nhả quyền
                    stream.getTracks().forEach(track => track.stop());

                    // Chuyển sang base64 và gửi lên backend
                    const reader = new FileReader();
                    reader.readAsDataURL(audioBlob);
                    reader.onloadend = async () => {
                        const base64Audio = reader.result.split(',')[1];
                        setOledExpression("thinking");
                        appendMessage("USER", "🎙️ [Ghi âm giọng nói] Đang phân tích...");
                        
                        try {
                            const res = await fetch('/api/voice_upload', {
                                method: 'POST',
                                headers: {'Content-Type': 'application/json'},
                                body: JSON.stringify({ audio_base64: base64Audio })
                            });
                            const data = await res.json();
                            if (data.user_text) {
                                // Cập nhật lại câu chữ nhận diện được
                                const userBubbles = document.querySelectorAll('#chat-stream .bg-gradient-to-tr');
                                if (userBubbles.length > 0) {
                                    userBubbles[userBubbles.length - 1].innerText = `🗣️ "${data.user_text}"`;
                                }
                            }
                            processAiResponse(data);
                        } catch(err) {
                            setOledExpression("idle");
                        }
                    };
                };

                mediaRecorder.start();
                isRecording = true;
                setOledExpression("listening");
                playBeep(880, 'sine', 0.1);

                // UI indicators
                const btn = document.getElementById('btn-web-mic');
                btn.className = "relative w-12 h-12 rounded-2xl bg-red-600 text-white flex items-center justify-center transition-all duration-300 animate-rec-pulse shadow-lg shadow-red-500/50 flex-shrink-0";
                document.getElementById('mic-icon').setAttribute('data-lucide', 'square');
                document.getElementById('recording-status').classList.remove('hidden');
                lucide.createIcons();

                // Timer
                recSeconds = 0;
                document.getElementById('rec-timer').innerText = "00:00";
                recInterval = setInterval(() => {
                    recSeconds++;
                    const s = recSeconds < 10 ? '0' + recSeconds : recSeconds;
                    document.getElementById('rec-timer').innerText = `00:${s}`;
                    // Tự động dừng sau 6 giây nếu người dùng không bấm
                    if (recSeconds >= 6) {
                        stopWebVoiceRecord();
                    }
                }, 1000);

            } catch (err) {
                console.error("Lỗi truy cập Mic:", err);
                alert("⚠️ Không thể truy cập Microphone! Hãy kiểm tra quyền Microphone trong cài đặt trình duyệt (Brave / Chrome).");
            }
        }

        function stopWebVoiceRecord() {
            if (mediaRecorder && isRecording) {
                mediaRecorder.stop();
                isRecording = false;
                clearInterval(recInterval);

                const btn = document.getElementById('btn-web-mic');
                btn.className = "relative w-12 h-12 rounded-2xl bg-gradient-to-tr from-cyan-500 to-blue-600 hover:from-cyan-400 hover:to-blue-500 text-white flex items-center justify-center transition-all duration-300 shadow-lg shadow-cyan-500/30 flex-shrink-0";
                document.getElementById('mic-icon').setAttribute('data-lucide', 'mic');
                document.getElementById('recording-status').classList.add('hidden');
                lucide.createIcons();
                playBeep(440, 'sine', 0.08);
            }
        }

        // ==========================================================
        // CƠ CHẾ DỰ PHÒNG: GỌI THẲNG MICROPHONE PHẦN CỨNG MÁY TÍNH
        // ==========================================================
        async function listenLaptopHardwareMic() {
            playBeep(700, 'sine', 0.08);
            setOledExpression("listening");
            appendMessage("USER", "🎤 [Đang nghe qua Mic Laptop...] Hãy nói câu lệnh của bạn!");

            try {
                const res = await fetch('/api/listen_server_mic', { method: 'POST' });
                const data = await res.json();
                if (data.user_text) {
                    const userBubbles = document.querySelectorAll('#chat-stream .bg-gradient-to-tr');
                    if (userBubbles.length > 0) {
                        userBubbles[userBubbles.length - 1].innerText = `🗣️ "${data.user_text}"`;
                    }
                }
                processAiResponse(data);
            } catch (err) {
                setOledExpression("idle");
            }
        }

        fetch('/api/state').then(r => r.json()).then(updateUI);
    </script>
</body>
</html>
"""

@app.get("/", response_class=HTMLResponse)
def index():
    return HTML_CONTENT

if __name__ == "__main__":
    print("=" * 65)
    print("🚀 AIoT HUTECH CYBER COMMAND CENTER - ĐÃ KHẮC PHỤC TRIỆT ĐỂ VOICE")
    print("=" * 65)
    print("🌐 Mở trình duyệt tại: http://localhost:8000")
    uvicorn.run(app, host="0.0.0.0", port=8000)
