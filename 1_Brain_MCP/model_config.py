# -*- coding: utf-8 -*-
"""Cấu hình model Ollama dùng chung cho toàn bộ đồ án AIoT.

Có thể override bằng biến môi trường:
    IOT_OLLAMA_MODEL=qwen-aiot:3b   # Hoặc qwen3.5:9b
    IOT_OLLAMA_THINK=0              # 0 = tắt thinking cho phản hồi nhanh
"""
import os

# Model mặc định cho máy RTX 5080 (16 GB VRAM): qwen3.5:9b (~6.6 GB) — trả lời chính xác cả IoT lẫn kiến thức đời sống.
# Override sang bản 3B fine-tune (RTX 3050 4 GB) bằng biến môi trường IOT_OLLAMA_MODEL=qwen-aiot:3b.
OLLAMA_MODEL = os.getenv("IOT_OLLAMA_MODEL", "qwen3.5:9b")

# Tắt thinking mặc định để giảm latency cho trợ lý giọng nói.
# Đặt IOT_OLLAMA_THINK=1 nếu muốn model suy luận sâu hơn.
OLLAMA_THINK = os.getenv("IOT_OLLAMA_THINK", "0").strip().lower() in (
    "1",
    "true",
    "yes",
    "on",
)

# Giữ model trong VRAM sau lần gọi cuối để tránh cold-start ~60s.
# "30m" = 30 phút; "-1" = giữ đến khi Ollama dừng.
OLLAMA_KEEP_ALIVE = os.getenv("IOT_OLLAMA_KEEP_ALIVE", "30m")
