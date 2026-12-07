"""
Cầu nối tạm thời: đọc dữ liệu cảm biến THẬT từ Board 2 qua USB serial (COM6)
và publish lên MQTT Cloud để kiểm thử dashboard.

Lưu ý: đây KHÔNG phải firmware Wi-Fi của ESP32. Firmware Wi-Fi đã build thành công
nhưng board chưa vào được download mode để nạp (cần nhấn giữ nút BOOT).
Nguồn dữ liệu được gắn nhãn "esp32-serial" để không nhầm với "esp32".
"""

from __future__ import annotations

import json
import re
import ssl
import time
import uuid
from datetime import datetime
from pathlib import Path

import paho.mqtt.client as mqtt
import serial

PORT = "COM6"
BAUD = 115200
HOST = "broker.hivemq.com"
MQTT_PORT = 8883
PREFIX = "hutech/aiot/23drta1"
NODE_ID = "esp32-node-02"

TOPIC_SENSORS = f"{PREFIX}/sensors"
TOPIC_STATUS = f"{PREFIX}/status"

RE_DHT = re.compile(r"Nhiet do:\s*([\d.]+)\s*C\s*\|\s*Do am:\s*([\d.]+)\s*%")
RE_LIGHT = re.compile(r"Anh sang:\s*([\d.]+)\s*lux")

client = mqtt.Client(
    mqtt.CallbackAPIVersion.VERSION2,
    client_id=f"serial-bridge-{uuid.uuid4().hex[:8]}",
    protocol=mqtt.MQTTv311,
)
client.tls_set(cert_reqs=ssl.CERT_REQUIRED, tls_version=ssl.PROTOCOL_TLS_CLIENT)
client.reconnect_delay_set(min_delay=1, max_delay=30)


def publish_status(online: bool) -> None:
    payload = {
        "node_id": NODE_ID,
        "online": online,
        "fw": "env-sensor-legacy",
        "ip": "USB-SERIAL",
        "rssi": None,
        "transport": "usb-serial",
        "devices": {"led": "N/A", "relay": "N/A"},
        "uptime_s": int(time.time() - started_at),
    }
    client.publish(TOPIC_STATUS, json.dumps(payload), qos=1, retain=True)
    print(f"[STATUS] online={online} ({TOPIC_STATUS})")


def on_connect(c, userdata, flags, reason_code, properties=None):
    print(f"[MQTT] connect rc={reason_code}")
    if reason_code == 0:
        publish_status(True)


client.on_connect = on_connect
started_at = time.time()
client.connect(HOST, MQTT_PORT, keepalive=30)
client.loop_start()

try:
    ser = serial.Serial(PORT, BAUD, timeout=1)
    print(f"[SERIAL] Đã mở {PORT} @ {BAUD}")
    ser.reset_input_buffer()

    pending = {}
    last_status = 0.0

    while True:
        line = ser.readline()
        if not line:
            if time.time() - last_status >= 30:
                last_status = time.time()
                publish_status(True)
            continue

        text = line.decode("utf-8", errors="replace").strip()
        if not text:
            continue

        m = RE_DHT.search(text)
        if m:
            pending["temperature"] = round(float(m.group(1)), 1)
            pending["humidity"] = round(float(m.group(2)), 1)
            print(f"[DHT] {pending['temperature']} C / {pending['humidity']} %")
            continue

        m = RE_LIGHT.search(text)
        if m:
            pending["light"] = round(float(m.group(1)))
            print(f"[BH1750] {pending['light']} lux")

            if "temperature" in pending and "humidity" in pending:
                payload = {
                    "node_id": NODE_ID,
                    "device_id": NODE_ID,
                    "source": "esp32-serial",
                    "temperature": pending["temperature"],
                    "humidity": pending["humidity"],
                    "light": pending.get("light"),
                    "dht_ok": True,
                    "light_ok": pending.get("light") is not None,
                    "rssi": None,
                    "transport": "usb-serial",
                    "timestamp": datetime.now().astimezone().isoformat(timespec="seconds"),
                }
                client.publish(TOPIC_SENSORS, json.dumps(payload), qos=1)
                print(f"[MQTT] {TOPIC_SENSORS} <- {json.dumps(payload, ensure_ascii=False)}")

            pending = {}

except KeyboardInterrupt:
    print("\nDừng cầu nối...")
finally:
    try:
        publish_status(False)
        time.sleep(0.5)
        client.disconnect()
        client.loop_stop()
    except Exception:
        pass
