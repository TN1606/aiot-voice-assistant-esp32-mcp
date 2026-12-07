# HỆ THỐNG TRỢ LÝ AIoT ĐIỀU KHIỂN & GIÁM SÁT THIẾT BỊ BẰNG GIỌNG NÓI TRÊN ESP32-S3 (MÁY CHỦ AI ĐỘC LẬP)

Hệ thống trợ lý giọng nói AIoT chạy máy chủ AI độc lập (Ollama + MCP + FastAPI + MQTT) tích hợp phần cứng ESP32-S3 và nút cảm biến môi trường ESP32.

---

## 📁 CẤU TRÚC THƯ MỤC CHUẨN (`E:\DoAn_Robot_AI\IOT\`)

```text
E:\DoAn_Robot_AI\IOT\
├── .venv\                            # Môi trường Python 3.12 riêng cho toàn bộ hệ thống AIoT
├── CHAY_GIAO_DIEN_AIOT.bat           # 1-Click chạy AIoT Cyber Dashboard (Brain + MCP + Voice)
├── CHAY_CLOUD_DASHBOARD.bat          # 1-Click chạy Telemetry Dashboard (FastAPI + SQLite + MQTT)
├── requirements.txt                  # Danh sách thư viện chuẩn cho máy chủ độc lập
├── README.md                         # Tài liệu tổng quan dự án
│
├── 1_Brain_MCP\                      # PHÂN HỆ NÃO BỘ AI (OLLAMA) & MCP SERVER
│   ├── model_config.py               # Cấu hình chung Ollama (qwen3.5:9b, think=0, keep_alive=30m)
│   ├── mcp_server.py                 # MCP Tools + Function Calling + MQTT
│   ├── xiaozhi_gateway.py            # Cổng WebSocket đón kết nối từ ESP32-S3
│   ├── web_app.py                    # Cyber Dashboard + Voice + MQTT
│   └── mqtt_broker.py                # MQTT Broker nội bộ dự phòng (aMQTT)
│
├── 2_Voice_Pipeline\                 # PHÂN HỆ ÂM THANH (VAD - STT - TTS)
│   ├── stt_engine.py                 # Nhận diện giọng nói tiếng Việt
│   ├── tts_engine.py                 # Tổng hợp giọng nói tiếng Việt (Edge-TTS Neural)
│   ├── voice_assistant.py            # Trợ lý giọng nói 2 chiều trên PC
│   └── temp_audio\                   # File âm thanh tạm
│
├── 3_Dataset_Training\               # PHÂN HỆ DỮ LIỆU & HUẤN LUYỆN AI
│   ├── generate_dataset.py           # Sinh 1.000 mẫu hội thoại tiếng Việt
│   ├── validate_and_split.py         # Chia train/val/test = 800/100/100
│   ├── train_qwen.py                 # QLoRA 4-bit trên Qwen2.5-3B-Instruct
│   ├── benchmark_eval.py             # Đo Tool Acc, Param Acc, Latency trên tập Test
│   └── data\                         # dataset_iot_1000.jsonl, train/val/test.jsonl
│
├── 4_Docs_BaoCao\                    # TÀI LIỆU THIẾT KẾ PHẦN CỨNG, BENCHMARK & HÌNH ẢNH
│   ├── ThietKe_PhanCung\             # Tài liệu thiết kế phần cứng ESP32-S3 & sơ đồ chân
│   ├── HinhAnh_PhanCung\             # Ảnh chụp mạch thực tế Board 1 & Board 2
│   ├── assets\                       # Ảnh dashboard & sơ đồ luồng dữ liệu
│   └── KET_QUA_BENCHMARK_QWEN3.5_9B.md
│
├── 5_IoT_Cloud\                      # PHÂN HỆ TELEMETRY, SQLITE & CLOUD DASHBOARD
│   ├── Cloud_Dashboard\              # FastAPI + SQLite (telemetry.db) + WebSocket + UI
│   ├── serial_bridge.py              # Cầu nối Serial -> MQTT
│   └── simulate_node.py              # Giả lập nút cảm biến để test
│
├── 6_Firmware\                       # PHÂN HỆ FIRMWARE PHẦN CỨNG (ESP32-S3 & ESP32-DevKit)
│   ├── Board1_Smart_Assistant\       # ESP32-S3-N16R8: INMP441 + MAX98357A + TFT 2.8" ILI9341/XPT2046
│   ├── ESP32_EnvSensor_MQTT\         # ESP32-DevKitC-1: DHT22 (GPIO 4) + BH1750 (SDA 15/SCL 5) + MQTT
│   └── Board2_ESP32_Node\            # Bản firmware .ino tham khảo của Board 2
│
└── 7_Infra_Server\                   # HẠ TẦNG MÁY CHỦ ĐỘC LẬP
    ├── mosquitto\                    # mosquitto.conf (1883 / WS 9001), data\, logs\
    └── scripts\                      # check_env.py, start_mosquitto.bat
```

---

## 🤖 CẤU HÌNH AI TRÊN RTX 5080 LAPTOP 16GB VRAM / 64GB RAM

Toàn bộ model lưu tại `E:\AI\Models\` (không tốn ổ `C:`):

| Thành phần | Công nghệ / Model | VRAM ước tính | Ghi chú |
|---|---|---:|---|
| **LLM chính** | `qwen3.5:9b` (Ollama, `think=0`) | ~6.6 GB | Tool Acc **91,00%**, Param Acc **86,00%**, Latency **714,59 ms** |
| **LLM dự phòng** | `qwen2.5:3b` (Ollama) | ~1.9 GB | Phản hồi siêu nhanh (~294 ms) |
| **STT Local** | `faster-whisper` (`small`/`medium`/`large-v3-turbo`) | ~1.5–3.0 GB | Nhận diện tiếng Việt độc lập trên GPU |
| **VAD** | `Silero VAD` / `onnxruntime` | CPU (<50 MB) | Phát hiện giọng nói thời gian thực |
| **TTS** | `edge-tts` (`vi-VN-HoaiMyNeural`) | Nhẹ | Giọng tiếng Việt tự nhiên |

---

## 🛠️ LỆNH KIỂM TRA & VẬN HÀNH NHANH

```powershell
# 1. Kiểm tra toàn bộ môi trường (.venv, thư viện, Ollama, MQTT)
E:\DoAn_Robot_AI\IOT\.venv\Scripts\python.exe E:\DoAn_Robot_AI\IOT\7_Infra_Server\scripts\check_env.py

# 2. Khởi động MQTT Broker độc lập (Eclipse Mosquitto hoặc aMQTT dự phòng)
E:\DoAn_Robot_AI\IOT\7_Infra_Server\scripts\start_mosquitto.bat

# 3. Chạy Giao diện AIoT Cyber Dashboard (1-Click)
E:\DoAn_Robot_AI\IOT\CHAY_GIAO_DIEN_AIOT.bat

# 4. Chạy Telemetry Dashboard SQLite (1-Click)
E:\DoAn_Robot_AI\IOT\CHAY_CLOUD_DASHBOARD.bat

# 5. Chạy Benchmark 100 mẫu tập Test
E:\DoAn_Robot_AI\IOT\.venv\Scripts\python.exe E:\DoAn_Robot_AI\IOT\3_Dataset_Training\benchmark_eval.py
```
