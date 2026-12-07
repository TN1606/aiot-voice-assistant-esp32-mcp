"""
Bộ mô phỏng nút cảm biến ESP32 (dùng cho kiểm thử luồng IoT Cloud)
==================================================================
Script này đóng vai Board 2: publish dữ liệu cảm biến lên MQTT Cloud và
subscribe topic điều khiển, sau đó gửi ACK — giống hệt firmware thật.

Dùng để kiểm thử dashboard khi chưa kết nối Board 2 với máy chủ.

Chạy:
    py simulate_node.py --interval 3
    py simulate_node.py --host broker.hivemq.com --port 8883 --prefix hutech/aiot/23drta1
"""

from __future__ import annotations

import argparse
import json
import math
import random
import signal
import ssl
import sys
import threading
import time
import uuid
from datetime import datetime

import paho.mqtt.client as mqtt

stop_event = threading.Event()
devices = {"led": "OFF", "relay": "OFF"}
lock = threading.Lock()


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Mô phỏng nút cảm biến ESP32 trên MQTT Cloud")
    parser.add_argument("--host", default="broker.hivemq.com")
    parser.add_argument("--port", type=int, default=8883)
    parser.add_argument("--no-tls", action="store_true")
    parser.add_argument("--prefix", default="hutech/aiot/23drta1")
    parser.add_argument("--node-id", default="sim-node-02")
    parser.add_argument("--interval", type=float, default=3.0)
    return parser


def main() -> int:
    args = build_parser().parse_args()
    sensors_topic = f"{args.prefix}/sensors"
    control_topic = f"{args.prefix}/control"
    status_topic = f"{args.prefix}/status"
    ack_topic = f"{args.prefix}/ack"

    client = mqtt.Client(
        mqtt.CallbackAPIVersion.VERSION2,
        client_id=f"sim-node-{uuid.uuid4().hex[:8]}",
        protocol=mqtt.MQTTv311,
    )
    if not args.no_tls:
        client.tls_set(cert_reqs=ssl.CERT_REQUIRED, tls_version=ssl.PROTOCOL_TLS_CLIENT)
    client.reconnect_delay_set(min_delay=1, max_delay=30)

    def publish_status(online: bool) -> None:
        payload = {
            "node_id": args.node_id,
            "online": online,
            "fw": "sim-1.0.0-week5",
            "ip": "127.0.0.1",
            "rssi": -57,
            "uptime_s": int(time.time() - started_at),
            "devices": dict(devices),
        }
        client.publish(status_topic, json.dumps(payload), qos=1, retain=True)
        print(f"[STATUS] online={online} devices={devices}")

    def publish_ack(request_id: str, device: str, state: str, result: str, error: str | None = None) -> None:
        payload = {
            "request_id": request_id,
            "node_id": args.node_id,
            "device": device,
            "state": state,
            "result": result,
            "acked_at": now_iso(),
            "uptime_ms": int((time.time() - started_at) * 1000),
        }
        if error:
            payload["error"] = error
        client.publish(ack_topic, json.dumps(payload), qos=1)
        print(f"[ACK] {device}={state} result={result} request={request_id}")

    def on_connect(c, userdata, flags, reason_code, properties=None):
        if reason_code != 0:
            print(f"[MQTT] Kết nối thất bại: {reason_code}")
            return
        print(f"[MQTT] Đã kết nối {args.host}:{args.port}")
        c.subscribe([(control_topic, 1)])
        publish_status(True)

    def on_message(c, userdata, msg: mqtt.MQTTMessage):
        raw = msg.payload.decode("utf-8", errors="replace")
        print(f"[CMD] {msg.topic} -> {raw}")
        try:
            cmd = json.loads(raw)
        except json.JSONDecodeError:
            publish_ack("unknown", "unknown", "unknown", "error", "invalid_json")
            return

        request_id = str(cmd.get("request_id", "no-request-id"))
        device = str(cmd.get("device", "")).lower()
        state = str(cmd.get("state", "")).upper()

        if device not in ("led", "relay"):
            publish_ack(request_id, device, state, "error", "unknown_device")
            return
        if state not in ("ON", "OFF"):
            publish_ack(request_id, device, state, "error", "invalid_state")
            return

        with lock:
            devices[device] = state

        # Giả lập độ trễ xử lý phần cứng 120–260 ms, sau đó ACK
        def ack_later() -> None:
            time.sleep(random.uniform(0.12, 0.26))
            publish_ack(request_id, device, state, "ok")
            publish_status(True)

        threading.Thread(target=ack_later, daemon=True).start()

    client.on_connect = on_connect
    client.on_message = on_message

    started_at = time.time()
    client.connect(args.host, args.port, keepalive=30)
    client.loop_start()

    last_status = 0.0
    t = 0.0

    def shutdown(signum=None, frame=None):
        stop_event.set()

    signal.signal(signal.SIGINT, shutdown)
    signal.signal(signal.SIGTERM, shutdown)

    print("=" * 70)
    print(" MÔ PHỎNG NÚT CẢM BIẾN ESP32 - TUẦN 5")
    print(f" Broker : {args.host}:{args.port} (TLS={not args.no_tls})")
    print(f" Topic  : {sensors_topic}")
    print(f" Chu kỳ : {args.interval}s | Ctrl+C để dừng")
    print("=" * 70)

    try:
        while not stop_event.is_set():
            temperature = 29.4 + 1.6 * math.sin(t / 70.0) + random.uniform(-0.25, 0.25)
            humidity = 67.0 + 4.5 * math.sin(t / 95.0 + 0.7) + random.uniform(-0.8, 0.8)
            light = 430 + 150 * math.sin(t / 55.0) + random.uniform(-25, 25)

            payload = {
                "node_id": args.node_id,
                "source": "simulator",
                "temperature": round(max(24.0, min(38.0, temperature)), 1),
                "humidity": round(max(35.0, min(95.0, humidity)), 1),
                "light": int(max(0, min(1200, light))),
                "dht_ok": True,
                "light_ok": True,
                "rssi": -57,
                "uptime_s": int(time.time() - started_at),
            }
            client.publish(sensors_topic, json.dumps(payload), qos=1)
            print(f"[SENSOR] {payload['temperature']}°C | {payload['humidity']}% | {payload['light']} lux")

            now = time.time()
            if now - last_status >= 20:
                last_status = now
                publish_status(True)

            t += args.interval
            # Ngủ theo từng bước nhỏ để Ctrl+C phản hồi nhanh
            deadline = time.time() + args.interval
            while time.time() < deadline and not stop_event.is_set():
                time.sleep(0.1)
    finally:
        publish_status(False)
        time.sleep(0.5)
        client.disconnect()
        client.loop_stop()
        print("\nĐã dừng mô phỏng nút cảm biến.")

    return 0


if __name__ == "__main__":
    sys.exit(main())
