# -*- coding: utf-8 -*-
"""
XiaoZhi ESP32-S3 Independent WebSocket Gateway (Port 8001 mặc định)
====================================================================
Hỗ trợ giao thức JSON (listen/user_text/stop/ping) và luồng audio binary PCM 16kHz
từ ESP32-S3 -> Faster-Whisper CUDA -> Ollama Qwen3.5 + 4 MCP Tools -> Edge-TTS PCM16.
(Lưu ý: Cloud_Dashboard/app.py trên cổng 8000 cũng tích hợp sẵn endpoints giọng nói /api/voice_pcm
và /api/voice_upload để chạy chung 1 cổng 8000 với Dashboard).
"""

import asyncio
import json
import os
import sys

import uvicorn
from fastapi import FastAPI, WebSocket, WebSocketDisconnect

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
VOICE_DIR = os.path.abspath(os.path.join(CURRENT_DIR, "..", "2_Voice_Pipeline"))
for d in (CURRENT_DIR, VOICE_DIR):
    if d not in sys.path:
        sys.path.insert(0, d)

from mcp_server import process_user_command, device_states, current_sensor_data  # noqa: E402
from stt_engine import STTEngine  # noqa: E402
from tts_engine import TTSEngine  # noqa: E402

app = FastAPI(title="XiaoZhi ESP32 AIoT Gateway (Independent Local Server)")
stt_engine = STTEngine()
tts_engine = TTSEngine()


@app.get("/")
def health_check():
    return {
        "status": "online",
        "service": "XiaoZhi AIoT Brain Gateway (VAD-STT-LLM-TTS)",
        "stt_model": stt_engine.model_size,
        "device_states": device_states,
        "sensors": current_sensor_data,
    }


async def _handle_text_turn(websocket: WebSocket, user_text: str) -> None:
    print(f'📥 [ESP32 Voice Command]: "{user_text}"')
    ai_reply = await asyncio.to_thread(process_user_command, user_text)
    print(f'🤖 [AI Brain Output]: "{ai_reply}"')

    _, pcm_bytes = await tts_engine.synthesize_mp3_and_pcm16(ai_reply)

    await websocket.send_text(
        json.dumps(
            {
                "type": "tts",
                "state": "start",
                "transcript": user_text,
                "text": ai_reply,
                "display_text": ai_reply,
                "audio_format": "pcm_s16le_16k",
                "audio_bytes": len(pcm_bytes),
            },
            ensure_ascii=False,
        )
    )

    chunk_size = 4096
    for i in range(0, len(pcm_bytes), chunk_size):
        await websocket.send_bytes(pcm_bytes[i : i + chunk_size])

    await websocket.send_text(json.dumps({"type": "tts", "state": "stop"}))


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    await websocket.accept()
    client_host = websocket.client.host if websocket.client else "unknown"
    print(f"\n📡 [XIAOZHI] ESP32-S3 đã kết nối từ IP: {client_host}")

    await websocket.send_text(
        json.dumps(
            {
                "type": "hello",
                "transport": "websocket",
                "audio_params": {"format": "pcm_s16le", "sample_rate": 16000, "channels": 1},
                "session_id": "hutech_aiot_local_01",
            }
        )
    )

    audio_buffer = bytearray()

    try:
        while True:
            message = await websocket.receive()

            if "text" in message:
                data = json.loads(message["text"])
                msg_type = data.get("type", "")

                if msg_type == "listen" and data.get("state") == "start":
                    audio_buffer.clear()
                elif msg_type == "listen" and data.get("state") == "stop":
                    pcm = bytes(audio_buffer)
                    audio_buffer.clear()
                    transcript = await asyncio.to_thread(stt_engine.transcribe_pcm16, pcm, 16000)
                    if transcript:
                        await _handle_text_turn(websocket, transcript)
                    else:
                        await websocket.send_text(
                            json.dumps({"type": "stt", "text": "", "error": "empty_speech"})
                        )
                elif msg_type in ["listen", "user_text"]:
                    user_text = data.get("text", "").strip()
                    if user_text:
                        await _handle_text_turn(websocket, user_text)
                elif msg_type == "ping":
                    await websocket.send_text(json.dumps({"type": "pong"}))

            elif "bytes" in message:
                audio_buffer.extend(message["bytes"])

    except WebSocketDisconnect:
        print(f"🔌 [XIAOZHI] ESP32 ({client_host}) đã ngắt kết nối.")
    except Exception as exc:
        print(f"❌ [XIAOZHI Lỗi WebSocket]: {exc}")


if __name__ == "__main__":
    print("=" * 65)
    print("🌐 XIAOZHI ESP32-S3 INDEPENDENT AIoT GATEWAY SERVER")
    print("   Pipeline: VAD + Faster-Whisper CUDA -> Ollama -> Edge-TTS")
    print("=" * 65)
    stt_engine.warmup()
    uvicorn.run(app, host="0.0.0.0", port=int(os.getenv("GATEWAY_PORT", "8001")))
