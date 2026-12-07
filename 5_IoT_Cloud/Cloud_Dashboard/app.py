"""
Cloud Dashboard - Trung tâm giám sát AIoT (Tuần 5)
=====================================================
- Kết nối MQTT Cloud (mặc định: HiveMQ public broker, TLS 8883)
- Subscribe dữ liệu cảm biến / trạng thái nút / ACK điều khiển
- Lưu SQLite, đẩy realtime xuống trình duyệt qua WebSocket
- API điều khiển thiết bị từ xa (publish MQTT)

Chạy:
    py -m uvicorn app:app --host 0.0.0.0 --port 8000
"""

from __future__ import annotations

import asyncio
import base64
import csv
import io
import json
import logging
import os
import sqlite3
import ssl
import sys
import threading
import time
import uuid
from collections import OrderedDict
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path

import paho.mqtt.client as mqtt
from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

# ============================================================================
# CẤU HÌNH (có thể ghi đè bằng biến môi trường)
# ============================================================================
BASE_DIR = Path(__file__).resolve().parent
DB_PATH = Path(os.getenv("DB_PATH", str(BASE_DIR / "data" / "telemetry.db")))

# Ngưỡng cảnh báo cảm biến (có thể điều chỉnh qua biến môi trường hoặc MCP tool)
TEMP_MAX_DEFAULT = float(os.getenv("TEMP_MAX", "35.0"))  # °C
HUM_MAX_DEFAULT = float(os.getenv("HUM_MAX", "80.0"))    # %
LUX_MIN_DEFAULT = int(os.getenv("LUX_MIN", "50"))        # lux

# Mặc định: Kết nối tới MQTT Broker local (Mosquitto / aMQTT)
MQTT_HOST = os.getenv("MQTT_HOST", "localhost")
MQTT_PORT = int(os.getenv("MQTT_PORT", "1883"))
MQTT_TLS = os.getenv("MQTT_TLS", "0") == "1"
MQTT_USERNAME = os.getenv("MQTT_USERNAME", "")
MQTT_PASSWORD = os.getenv("MQTT_PASSWORD", "")

TOPIC_PREFIX = os.getenv("TOPIC_PREFIX", "hutech/aiot/23drta1")
TOPIC_SENSORS = f"{TOPIC_PREFIX}/sensors"
TOPIC_CONTROL = f"{TOPIC_PREFIX}/control"
TOPIC_STATUS = f"{TOPIC_PREFIX}/status"
TOPIC_ACK = f"{TOPIC_PREFIX}/ack"
TOPIC_AI = f"{TOPIC_PREFIX}/ai"
TOPIC_MODE = f"{TOPIC_PREFIX}/mode"

PORT = int(os.getenv("PORT", "8000"))
MAX_HISTORY = 50

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-7s | %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("cloud-dashboard")

# Import process_user_command từ 1_Brain_MCP/mcp_server.py và Voice Pipeline
BRAIN_DIR = BASE_DIR.parent.parent / "1_Brain_MCP"
VOICE_DIR = BASE_DIR.parent.parent / "2_Voice_Pipeline"
for _p in (str(BRAIN_DIR), str(VOICE_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

try:
    from mcp_server import process_user_command
except Exception as exc:
    log.warning("Không thể import process_user_command từ %s: %s", BRAIN_DIR, exc)
    process_user_command = None

try:
    from stt_engine import STTEngine
    from tts_engine import TTSEngine
    stt_engine = STTEngine()
    tts_engine = TTSEngine()
except Exception as exc:
    log.warning("Không thể khởi tạo Voice Pipeline (STT/TTS): %s", exc)
    stt_engine = None
    tts_engine = None

tts_audio_cache: OrderedDict[str, tuple[bytes, bytes]] = OrderedDict()
MAX_TTS_CACHE = 24


# ============================================================================
# TRẠNG THÁI DÙNG CHUNG
# ============================================================================
state_lock = threading.Lock()

state: dict = {
    "latest": None,               # bản tin cảm biến mới nhất
    "devices": {"led": "OFF", "relay": "OFF"},
    "node": {
        "node_id": "esp32-node-02",
        "online": False,
        "ip": None,
        "rssi": None,
        "fw": None,
        "uptime_s": None,
    },
    "last_ack": None,
    "mqtt_connected": False,
    "source": None,
    "voice_input_mode": "text",   # "text" (Gửi lệnh AI trên Web) | "lcd" (Nói lệnh trên màn hình LCD ESP32-S3)
    "reset_seq": 0,               # tăng mỗi lần bấm Đặt lại để đồng bộ/hủy tác vụ phần cứng
    "last_sensor_rx_at": 0.0,     # thời điểm cuối cùng nhận tín hiệu sống từ Board 2
    "started_at": time.time(),
}

# Cấu hình chế độ giám sát mặc định
monitoring_config = {
    "mode": "normal",  # normal, continuous, alert, eco
    "interval_s": 5,
    "temp_max": TEMP_MAX_DEFAULT,
    "hum_max": HUM_MAX_DEFAULT,
    "lux_min": LUX_MIN_DEFAULT,
}

pending_commands: dict[str, dict] = {}
ui_clients: set[WebSocket] = set()
main_loop: asyncio.AbstractEventLoop | None = None
mqtt_client: mqtt.Client | None = None


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


# ============================================================================
# SQLITE
# ============================================================================
def db_connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    conn = db_connect()
    try:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS telemetry (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts TEXT NOT NULL,
                epoch REAL NOT NULL,
                node_id TEXT,
                source TEXT,
                temperature REAL,
                humidity REAL,
                light REAL,
                rssi INTEGER,
                dht_ok INTEGER,
                light_ok INTEGER
            );
            CREATE INDEX IF NOT EXISTS idx_telemetry_epoch ON telemetry(epoch);

            CREATE TABLE IF NOT EXISTS events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ts TEXT NOT NULL,
                level TEXT NOT NULL,
                topic TEXT,
                message TEXT
            );

            CREATE TABLE IF NOT EXISTS commands (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                request_id TEXT UNIQUE,
                ts TEXT NOT NULL,
                device TEXT NOT NULL,
                state TEXT NOT NULL,
                ack_ts TEXT,
                latency_ms REAL,
                result TEXT
            );
            """
        )
        conn.commit()
        log.info("SQLite sẵn sàng: %s", DB_PATH)
    finally:
        conn.close()


def db_insert_telemetry(data: dict) -> None:
    conn = db_connect()
    try:
        conn.execute(
            """INSERT INTO telemetry
               (ts, epoch, node_id, source, temperature, humidity, light, rssi, dht_ok, light_ok)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                data.get("server_ts"),
                data.get("epoch", time.time()),
                data.get("node_id"),
                data.get("source", "unknown"),
                data.get("temperature"),
                data.get("humidity"),
                data.get("light"),
                data.get("rssi"),
                1 if data.get("dht_ok", True) else 0,
                1 if data.get("light_ok", True) else 0,
            ),
        )
        conn.commit()
    finally:
        conn.close()


def db_insert_event(level: str, topic: str, message: str) -> None:
    conn = db_connect()
    try:
        conn.execute(
            "INSERT INTO events (ts, level, topic, message) VALUES (?, ?, ?, ?)",
            (now_iso(), level, topic, message),
        )
        conn.commit()
    finally:
        conn.close()


def db_insert_command(request_id: str, device: str, state_value: str) -> None:
    conn = db_connect()
    try:
        conn.execute(
            "INSERT OR REPLACE INTO commands (request_id, ts, device, state) VALUES (?, ?, ?, ?)",
            (request_id, now_iso(), device, state_value),
        )
        conn.commit()
    finally:
        conn.close()


def db_update_command(request_id: str, latency_ms: float, result: str) -> None:
    conn = db_connect()
    try:
        conn.execute(
            "UPDATE commands SET ack_ts = ?, latency_ms = ?, result = ? WHERE request_id = ?",
            (now_iso(), round(latency_ms, 1), result, request_id),
        )
        conn.commit()
    finally:
        conn.close()


def db_history(limit: int = 60) -> list[dict]:
    conn = db_connect()
    try:
        rows = conn.execute(
            """SELECT ts, epoch, node_id, source, temperature, humidity, light, rssi,
                      dht_ok, light_ok
               FROM telemetry ORDER BY id DESC LIMIT ?""",
            (limit,),
        ).fetchall()
        return [dict(r) for r in reversed(rows)]
    finally:
        conn.close()


def db_logs(limit: int = 12) -> list[dict]:
    conn = db_connect()
    try:
        rows = conn.execute(
            "SELECT ts, level, topic, message FROM events ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def db_count() -> int:
    conn = db_connect()
    try:
        return int(conn.execute("SELECT COUNT(*) FROM telemetry").fetchone()[0])
    finally:
        conn.close()


def load_latest_from_db() -> None:
    conn = db_connect()
    try:
        row = conn.execute(
            "SELECT * FROM telemetry ORDER BY id DESC LIMIT 1"
        ).fetchone()
        if row:
            data = dict(row)
            data["temperature"] = data.get("temperature")
            data["humidity"] = data.get("humidity")
            data["light"] = data.get("light")
            data["server_ts"] = data.get("ts")
            with state_lock:
                state["latest"] = data
                state["source"] = data.get("source")
            log.info("Khôi phục bản tin cuối từ SQLite: %s", data.get("ts"))
    finally:
        conn.close()


# ============================================================================
# WEBSOCKET BROADCAST (an toàn khi gọi từ thread paho)
# ============================================================================
async def _broadcast(payload: dict) -> None:
    dead: list[WebSocket] = []
    for ws in list(ui_clients):
        try:
            await ws.send_text(json.dumps(payload, ensure_ascii=False))
        except Exception:
            dead.append(ws)
    for ws in dead:
        ui_clients.discard(ws)


def broadcast(payload: dict) -> None:
    if main_loop is None or not main_loop.is_running():
        return
    asyncio.run_coroutine_threadsafe(_broadcast(payload), main_loop)


def log_event(level: str, topic: str, message: str, persist: bool = True) -> None:
    entry = {"ts": now_iso(), "level": level, "topic": topic, "message": message}
    try:
        if persist:
            db_insert_event(level, topic, message)
    except Exception as exc:
        log.warning("Không ghi được log vào SQLite: %s", exc)
    print(f"[{level}] {topic} | {message}")
    broadcast({"type": "log", "data": entry})


def snapshot() -> dict:
    with state_lock:
        return {
            "latest": state["latest"],
            "devices": dict(state["devices"]),
            "node": dict(state["node"]),
            "last_ack": state["last_ack"],
            "mqtt_connected": state["mqtt_connected"],
            "source": state["source"],
            "voice_input_mode": state["voice_input_mode"],
            "started_at": time.time(),
            "broker": f"{MQTT_HOST}:{MQTT_PORT}",
            "tls": MQTT_TLS,
            "topics": {
                "sensors": TOPIC_SENSORS,
                "control": TOPIC_CONTROL,
                "status": TOPIC_STATUS,
                "ack": TOPIC_ACK,
                "ai": f"{TOPIC_PREFIX}/ai",
                "mode": f"{TOPIC_PREFIX}/mode",
            },
            "monitoring_config": monitoring_config,
            "history": db_history(MAX_HISTORY),
            "logs": db_logs(10),
            "db_count": db_count(),
        }


# ============================================================================
# MQTT CALLBACKS
# ============================================================================
def on_connect(client, userdata, flags, reason_code, properties=None):
    ok = reason_code == 0
    with state_lock:
        state["mqtt_connected"] = ok
    if not ok:
        log.error("Kết nối MQTT thất bại: %s", reason_code)
        broadcast({"type": "mqtt", "data": {"connected": False}})
        return

    log.info("Đã kết nối MQTT Cloud %s:%s (TLS=%s)", MQTT_HOST, MQTT_PORT, MQTT_TLS)
    client.subscribe([(TOPIC_SENSORS, 1), (TOPIC_STATUS, 1), (TOPIC_ACK, 1)])
    
    # Subscribe thêm topic AI command và mode từ MCP Server
    TOPIC_AI = f"{TOPIC_PREFIX}/ai"
    TOPIC_MODE = f"{TOPIC_PREFIX}/mode"
    client.subscribe([(f"{TOPIC_PREFIX}/ai", 1), (TOPIC_MODE, 1)])
    
    log_event("MQTT", "cloud", f"Đã kết nối {MQTT_HOST}:{MQTT_PORT} và subscribe: sensors, status, ack, ai, mode")
    broadcast({"type": "mqtt", "data": {"connected": True, "broker": f"{MQTT_HOST}:{MQTT_PORT}"}})


def on_disconnect(client, userdata, flags, reason_code, properties=None):
    with state_lock:
        state["mqtt_connected"] = False
        state["node"]["online"] = False
    log.warning("Mất kết nối MQTT: %s", reason_code)
    broadcast({"type": "mqtt", "data": {"connected": False}})
    # Broadcast monitoring_config khi mất kết nối để client biết cấu hình hiện tại
    broadcast({"type": "monitoring_mode", "data": {"config": monitoring_config}})


def on_message(client, userdata, msg: mqtt.MQTTMessage):
    topic = msg.topic
    raw = msg.payload.decode("utf-8", errors="replace")

    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        log_event("ERROR", topic, f"JSON không hợp lệ: {raw[:120]}")
        return

    if topic == TOPIC_SENSORS:
        handle_sensor(data, raw)
    elif topic == TOPIC_STATUS:
        handle_status(data, raw)
    elif topic == TOPIC_ACK:
        handle_ack(data, raw)
    elif topic.startswith(f"{TOPIC_PREFIX}/ai"):
        handle_ai_command(data, raw)
    elif topic.startswith(f"{TOPIC_PREFIX}/mode"):
        handle_mode(data, raw)


def _node_timeout_seconds() -> float:
    return max(7.0, float(monitoring_config.get("interval_s", 5)) + 3.0)


def _mark_node_offline(reason: str) -> None:
    """Đánh dấu Board 2 ngoại tuyến, xóa cache cảm biến và phát WebSocket tức thì."""
    with state_lock:
        node = state["node"]
        if not node.get("online", False):
            return
        node["online"] = False
        node["ip"] = None
        node["rssi"] = None
        node["uptime_s"] = None
        state["latest"] = None
        status_payload = dict(node)

    try:
        import mcp_server as _mcp
        _mcp.node_status_data["node_id"] = status_payload["node_id"]
        _mcp.node_status_data["online"] = False
        _mcp.node_status_data["ip"] = None
        _mcp.node_status_data["rssi"] = None
        _mcp.current_sensor_data["temperature"] = None
        _mcp.current_sensor_data["humidity"] = None
        _mcp.current_sensor_data["light"] = None
    except Exception:
        pass

    broadcast({"type": "status", "data": status_payload})
    log_event(
        "STATUS",
        TOPIC_STATUS,
        f"Mạch {status_payload.get('node_id')} OFFLINE ({reason})",
        persist=False,
    )


def handle_sensor(data: dict, raw: str) -> None:
    def as_float(value):
        try:
            if value is None:
                return None
            return float(value)
        except (TypeError, ValueError):
            return None

    temperature = as_float(data.get("temperature"))
    humidity = as_float(data.get("humidity"))
    light = as_float(data.get("light", data.get("lux")))

    if temperature is None and humidity is None and light is None:
        log_event("ERROR", TOPIC_SENSORS, f"Không có giá trị cảm biến hợp lệ: {raw[:120]}")
        return

    with state_lock:
        previous = state.get("latest") or {}
        node_id = data.get("node_id") or data.get("device_id") or state["node"].get("node_id", "unknown")

    if temperature is None:
        temperature = previous.get("temperature")
    if humidity is None:
        humidity = previous.get("humidity")
    if light is None:
        light = previous.get("light")

    data["node_id"] = node_id
    data["source"] = data.get("source", "esp32")
    data["temperature"] = round(float(temperature), 1) if temperature is not None else None
    data["humidity"] = round(float(humidity), 1) if humidity is not None else None
    data["light"] = round(float(light)) if light is not None else None
    data["server_ts"] = now_iso()
    now_ts = time.time()
    data["epoch"] = now_ts

    with state_lock:
        was_offline = not state["node"].get("online", False)
        state["latest"] = data
        state["source"] = data.get("source")
        state["last_sensor_rx_at"] = now_ts
        state["node"]["node_id"] = data.get("node_id", state["node"]["node_id"])
        state["node"]["online"] = True
        if data.get("rssi") is not None:
            state["node"]["rssi"] = data.get("rssi")
        if data.get("uptime_s") is not None:
            state["node"]["uptime_s"] = data.get("uptime_s")
        node_snapshot = dict(state["node"])

    try:
        import mcp_server as _mcp
        _mcp.node_status_data["node_id"] = node_snapshot["node_id"]
        _mcp.node_status_data["online"] = True
        if node_snapshot.get("ip") is not None:
            _mcp.node_status_data["ip"] = node_snapshot["ip"]
        if node_snapshot.get("rssi") is not None:
            _mcp.node_status_data["rssi"] = node_snapshot["rssi"]
        if data["temperature"] is not None:
            _mcp.current_sensor_data["temperature"] = data["temperature"]
        if data["humidity"] is not None:
            _mcp.current_sensor_data["humidity"] = data["humidity"]
        if data["light"] is not None:
            _mcp.current_sensor_data["light"] = data["light"]
    except Exception:
        pass

    if was_offline:
        broadcast({"type": "status", "data": node_snapshot})
        log_event(
            "STATUS",
            TOPIC_STATUS,
            f"Mạch {node_snapshot.get('node_id')} ONLINE (đã nhận lại tín hiệu cảm biến)",
            persist=False,
        )

    try:
        db_insert_telemetry(data)
    except Exception as exc:
        log.warning("Không ghi được telemetry: %s", exc)

    broadcast({"type": "sensor", "data": data})

    # Kiểm tra ngưỡng cảnh báo (luôn kiểm tra khi mode là normal/continuous/alert)
    alerts = []
    if monitoring_config.get("mode", "normal") in ("normal", "continuous", "alert"):
        temp_threshold = monitoring_config.get("temp_max", TEMP_MAX_DEFAULT)
        hum_threshold = monitoring_config.get("hum_max", HUM_MAX_DEFAULT)
        lux_threshold = monitoring_config.get("lux_min", LUX_MIN_DEFAULT)

        if temperature is not None and temperature > temp_threshold:
            alerts.append({
                "sensor": "temperature",
                "value": round(temperature, 1),
                "threshold": temp_threshold,
                "message": f"Nhiệt độ {round(temperature, 1)}°C vượt ngưỡng cảnh báo {temp_threshold}°C!"
            })
        if humidity is not None and humidity > hum_threshold:
            alerts.append({
                "sensor": "humidity",
                "value": round(humidity, 1),
                "threshold": hum_threshold,
                "message": f"Độ ẩm {round(humidity, 1)}% vượt ngưỡng cảnh báo {hum_threshold}%"
            })
        if light is not None and light < lux_threshold:
            alerts.append({
                "sensor": "light",
                "value": round(light),
                "threshold": lux_threshold,
                "message": f"Cường độ ánh sáng {round(light)} Lux thấp hơn ngưỡng tối thiểu {lux_threshold} Lux!"
            })

    # Gửi alert qua WebSocket và lưu vào bảng events nếu có cảnh báo
    if alerts:
        for alert in alerts:
            log_event("ALERT", TOPIC_SENSORS, alert["message"], persist=True)
            broadcast({"type": "alert", "data": alert})

    log_event(
        "SENSOR",
        TOPIC_SENSORS,
        f"{data.get('node_id')} | {data['temperature']}°C | {data['humidity']}% | {data['light']} lux | nguồn={data.get('source')}",
        persist=False,
    )


def handle_status(data: dict, raw: str) -> None:
    with state_lock:
        node = state["node"]
        node["node_id"] = data.get("node_id", node["node_id"])
        node["online"] = bool(data.get("online", False))
        if node["online"]:
            state["last_sensor_rx_at"] = time.time()
            for key in ("ip", "rssi", "fw", "uptime_s"):
                if key in data:
                    node[key] = data[key]
        else:
            node["ip"] = None
            node["rssi"] = None
            node["uptime_s"] = None
            state["latest"] = None
        devices = data.get("devices") or {}
        for device in ("led", "relay"):
            if device in devices:
                state["devices"][device] = str(devices[device]).upper()
        status_payload = dict(node)
        if devices:
            status_payload["devices"] = dict(devices)

    try:
        import mcp_server as _mcp
        _mcp.node_status_data["node_id"] = status_payload["node_id"]
        _mcp.node_status_data["online"] = status_payload["online"]
        _mcp.node_status_data["ip"] = status_payload.get("ip")
        _mcp.node_status_data["rssi"] = status_payload.get("rssi")
        if not status_payload["online"]:
            _mcp.current_sensor_data["temperature"] = None
            _mcp.current_sensor_data["humidity"] = None
            _mcp.current_sensor_data["light"] = None
    except Exception:
        pass

    broadcast({"type": "status", "data": status_payload})
    log_event(
        "STATUS",
        TOPIC_STATUS,
        f"Nút {data.get('node_id')} {'ONLINE' if data.get('online') else 'OFFLINE'} | IP={data.get('ip', '--')} | RSSI={data.get('rssi', '--')} dBm",
        persist=False,
    )


def handle_ack(data: dict, raw: str) -> None:
    request_id = str(data.get("request_id", ""))
    result = str(data.get("result", "unknown"))
    device = str(data.get("device", "")).lower()
    state_value = str(data.get("state", "")).upper()

    latency_ms = None
    pending = pending_commands.pop(request_id, None)
    if pending:
        latency_ms = round((time.time() - pending["sent_at"]) * 1000, 1)
        try:
            db_update_command(request_id, latency_ms, result)
        except Exception as exc:
            log.warning("Không cập nhật được command: %s", exc)

    data["latency_ms"] = latency_ms
    data["acked_at"] = now_iso()

    with state_lock:
        state["last_ack"] = data
        if result == "ok" and device in ("led", "relay"):
            state["devices"][device] = state_value

    broadcast({"type": "ack", "data": data})
    log_event(
        "ACK" if result == "ok" else "ERROR",
        TOPIC_ACK,
        f"request={request_id or '--'} | {device}={state_value} | {result}"
        + (f" | RTT={latency_ms} ms" if latency_ms is not None else ""),
        persist=False,
    )


def handle_ai_command(data: dict, raw: str) -> None:
    """Xử lý lệnh AI từ MCP Server qua MQTT."""
    try:
        user_text = data.get("user_text", "")
        request_id = str(data.get("request_id", uuid.uuid4().hex[:12]))

        if not user_text.strip():
            log_event("ERROR", TOPIC_AI, "Lệnh AI rỗng")
            return

        # Gọi process_user_command nếu có sẵn
        if process_user_command:
            try:
                ai_response = process_user_command(user_text)
                payload = {
                    "request_id": request_id,
                    "response": ai_response,
                    "status": "ok",
                    "ts": now_iso()
                }
                broadcast({"type": "ai_response", "data": payload})
                log_event("AI_COMMAND", TOPIC_AI, f"Request={request_id[:8]} | Response: {ai_response[:100]}...")
            except Exception as e:
                error_msg = str(e)[:200]
                payload = {
                    "request_id": request_id,
                    "response": f"Lỗi AIoT: {error_msg}",
                    "status": "error",
                    "ts": now_iso()
                }
                broadcast({"type": "ai_response", "data": payload})
                log_event("ERROR", TOPIC_AI, f"AI Error: {error_msg}")
        else:
            # Trả lời mặc định nếu không có process_user_command
            payload = {
                "request_id": request_id,
                "response": "Chưa khởi động MCP Server AI. Vui lòng chạy 1_Brain_MCP/mcp_server.py trước.",
                "status": "unavailable",
                "ts": now_iso()
            }
            broadcast({"type": "ai_response", "data": payload})
            log_event("INFO", TOPIC_AI, f"MCP Server chưa sẵn sàng: {user_text[:80]}")

    except Exception as e:
        error_msg = str(e)[:200]
        log_event("ERROR", TOPIC_AI, f"Lỗi xử lý AI command: {error_msg}")


def handle_mode(data: dict, raw: str) -> None:
    """Xử lý bản tin cấu hình chế độ giám sát từ MCP Server."""
    try:
        mode = data.get("mode")
        interval_s = int(data.get("interval_s", 60))
        temp_max = float(data.get("temp_max", TEMP_MAX_DEFAULT))
        hum_max = float(data.get("hum_max", HUM_MAX_DEFAULT))
        lux_min = int(data.get("lux_min", LUX_MIN_DEFAULT))

        with state_lock:
            monitoring_config.update({
                "mode": mode,
                "interval_s": interval_s,
                "temp_max": temp_max,
                "hum_max": hum_max,
                "lux_min": lux_min
            })

        broadcast({"type": "monitoring_mode", "data": {"config": monitoring_config}})
        log_event("MODE_CHANGE", TOPIC_MODE, f"Chế độ: {mode}, interval={interval_s}s, temp_max={temp_max}°C, hum_max={hum_max}%, lux_min={lux_min} Lux")

    except Exception as e:
        log_event("ERROR", TOPIC_MODE, f"Lỗi xử lý mode config: {e}")


# ============================================================================
# MQTT START / STOP
# ============================================================================
def start_mqtt() -> None:
    global mqtt_client
    client = mqtt.Client(
        mqtt.CallbackAPIVersion.VERSION2,
        client_id=f"hutech-dashboard-{uuid.uuid4().hex[:8]}",
        protocol=mqtt.MQTTv311,
    )
    client.on_connect = on_connect
    client.on_disconnect = on_disconnect
    client.on_message = on_message
    client.reconnect_delay_set(min_delay=1, max_delay=30)

    if MQTT_USERNAME:
        client.username_pw_set(MQTT_USERNAME, MQTT_PASSWORD)

    if MQTT_TLS:
        client.tls_set(cert_reqs=ssl.CERT_REQUIRED, tls_version=ssl.PROTOCOL_TLS_CLIENT)

    client.connect_async(MQTT_HOST, MQTT_PORT, keepalive=30)
    client.loop_start()
    mqtt_client = client
    log.info("Đang kết nối MQTT Cloud %s:%s (TLS=%s) ...", MQTT_HOST, MQTT_PORT, MQTT_TLS)


def stop_mqtt() -> None:
    global mqtt_client
    if mqtt_client is None:
        return
    try:
        mqtt_client.disconnect()
        mqtt_client.loop_stop()
    except Exception:
        pass


# ============================================================================
# FASTAPI
# ============================================================================
async def _warmup_voice_models() -> None:
    if stt_engine is not None:
        try:
            info = await asyncio.to_thread(stt_engine.warmup)
            log.info("Voice STT sẵn sàng: %s", info)
        except Exception as exc:
            log.warning("Warmup STT lỗi: %s", exc)
    if tts_engine is not None:
        try:
            t_info = await asyncio.to_thread(tts_engine.warmup)
            log.info("Voice TTS sẵn sàng: %s", t_info)
        except Exception as exc:
            log.warning("Warmup TTS lỗi: %s", exc)


async def _node_offline_watchdog() -> None:
    """Giám sát heartbeat cảm biến mỗi 1s; tự chuyển OFFLINE sau 7-8s khi rút Board 2."""
    while True:
        try:
            await asyncio.sleep(1.0)
            with state_lock:
                is_online = bool(state["node"].get("online", False))
                last_rx = float(state.get("last_sensor_rx_at", 0.0))
                timeout_s = _node_timeout_seconds()
            if is_online and last_rx > 0 and (time.time() - last_rx) > timeout_s:
                _mark_node_offline(f"mất tín hiệu cảm biến quá {int(timeout_s)}s")
        except asyncio.CancelledError:
            break
        except Exception as exc:
            log.warning("Watchdog lỗi nhẹ: %s", exc)


@asynccontextmanager
async def lifespan(app: FastAPI):
    global main_loop
    main_loop = asyncio.get_running_loop()
    init_db()
    load_latest_from_db()
    start_mqtt()
    asyncio.create_task(_warmup_voice_models())
    watchdog_task = asyncio.create_task(_node_offline_watchdog())
    yield
    watchdog_task.cancel()
    try:
        await watchdog_task
    except asyncio.CancelledError:
        pass
    stop_mqtt()


app = FastAPI(title="AIoT HUTECH Cloud Dashboard - Tuần 5", lifespan=lifespan)


class ControlRequest(BaseModel):
    device: str
    state: str


@app.get("/api/state")
def api_state():
    return snapshot()


@app.get("/api/history")
def api_history(limit: int = 60):
    limit = max(1, min(limit, 500))
    return {"history": db_history(limit)}


@app.get("/health")
@app.get("/api/health")
def api_health():
    return {
        "status": "ok",
        "mqtt_connected": state["mqtt_connected"],
        "broker": f"{MQTT_HOST}:{MQTT_PORT}",
        "db_count": db_count(),
        "uptime_s": round(time.time() - state["started_at"]),
    }


class MonitoringModeRequest(BaseModel):
    mode: str
    interval_s: int = 5
    temp_max: float = 35.0
    hum_max: float = 80.0
    lux_min: float = 50.0


@app.post("/api/monitoring_mode")
def api_set_monitoring_mode(body: MonitoringModeRequest):
    """Đổi chế độ giám sát trực tiếp từ Dashboard và gửi xuống Board 2 qua MQTT."""
    mode = body.mode.strip().lower()
    if mode not in ("normal", "continuous", "alert", "eco"):
        raise HTTPException(status_code=400, detail="Chế độ phải là normal, continuous, alert hoặc eco")
    if mqtt_client is None or not state["mqtt_connected"]:
        raise HTTPException(status_code=503, detail="Chưa kết nối MQTT Broker")

    cfg = {
        "mode": mode,
        "interval_s": max(1, min(int(body.interval_s), 3600)),
        "temp_max": float(body.temp_max),
        "hum_max": float(body.hum_max),
        "lux_min": float(body.lux_min),
    }
    with state_lock:
        monitoring_config.update(cfg)

    try:
        import mcp_server as _mcp
        _mcp.node_status_data["monitoring_mode"] = dict(cfg)
    except Exception:
        pass

    info = mqtt_client.publish(TOPIC_MODE, json.dumps(cfg), qos=1)
    if info.rc != mqtt.MQTT_ERR_SUCCESS:
        raise HTTPException(status_code=503, detail=f"Publish MQTT lỗi rc={info.rc}")

    broadcast({"type": "monitoring_mode", "data": {"config": monitoring_config}})
    log_event("MODE_CHANGE", TOPIC_MODE, f"Dashboard đặt chế độ: {mode} | chu kỳ={cfg['interval_s']}s")
    return {"ok": True, "config": monitoring_config}


class VoiceModeRequest(BaseModel):
    mode: str


@app.get("/api/voice_mode")
def api_get_voice_mode():
    with state_lock:
        return {"mode": state["voice_input_mode"]}


@app.post("/api/voice_mode")
def api_set_voice_mode(body: VoiceModeRequest):
    """Chuyển đổi chế độ tương tác: 'text' (Gửi lệnh AI trên Web) hoặc 'lcd' (Nói lệnh trên màn hình LCD ESP32-S3)."""
    mode = body.mode.strip().lower()
    if mode == "web":
        mode = "text"
    if mode not in ("text", "lcd"):
        raise HTTPException(status_code=400, detail="mode phải là 'text' hoặc 'lcd'")
    with state_lock:
        state["voice_input_mode"] = mode
    label = "Gửi lệnh AI (Web)" if mode == "text" else "Nói lệnh (Màn hình LCD ESP32-S3)"
    log_event("VOICE_MODE", TOPIC_AI, f"Chuyển chế độ AI: {label}")
    broadcast({"type": "voice_mode", "mode": mode, "data": {"mode": mode}})
    return {"ok": True, "mode": mode}


@app.get("/api/board1/control")
def api_board1_control():
    """Endpoint nhẹ cho Board 1 ESP32-S3 poll reset_seq & chế độ Web/LCD."""
    with state_lock:
        return {
            "reset_seq": int(state.get("reset_seq", 0)),
            "voice_mode": state["voice_input_mode"],
        }


@app.post("/api/system/reset")
def api_system_reset():
    """Đặt lại chế độ tương tác, cache âm thanh TTS, bộ nhớ hội thoại và trạng thái cả 2 board phần cứng."""
    default_cfg = {
        "mode": "normal",
        "interval_s": 5,
        "temp_max": TEMP_MAX_DEFAULT,
        "hum_max": HUM_MAX_DEFAULT,
        "lux_min": LUX_MIN_DEFAULT,
    }
    with state_lock:
        seq = int(state.get("reset_seq", 0)) + 1
        state["reset_seq"] = seq
        state["voice_input_mode"] = "text"
        monitoring_config.update(default_cfg)
        cfg_snapshot = dict(monitoring_config)

    tts_audio_cache.clear()
    cleared_turns = 0
    try:
        import mcp_server as _mcp
        if hasattr(_mcp, "reset_conversation_history"):
            cleared_turns = int(_mcp.reset_conversation_history())
        _mcp.node_status_data["monitoring_mode"] = dict(cfg_snapshot)
    except Exception:
        pass

    if mqtt_client is not None and state["mqtt_connected"]:
        try:
            mqtt_client.publish(TOPIC_MODE, json.dumps(cfg_snapshot), qos=1)
        except Exception:
            pass
    broadcast({"type": "monitoring_mode", "data": {"config": cfg_snapshot}})

    log_event(
        "SYSTEM_RESET",
        TOPIC_AI,
        f"Đặt lại toàn hệ thống (Web + phần cứng, seq={seq}, đã xóa {cleared_turns} lượt hội thoại & cache TTS)",
    )
    broadcast({
        "type": "system_reset",
        "mode": "text",
        "reset_seq": seq,
        "data": {"mode": "text", "reset_seq": seq, "cleared_turns": cleared_turns},
    })
    return {
        "ok": True,
        "mode": "text",
        "reset_seq": seq,
        "cleared_turns": cleared_turns,
        "message": "Đã đặt lại trạng thái ban đầu trên cả Web và phần cứng.",
    }


@app.post("/api/control")
def api_control(body: ControlRequest):
    device = body.device.strip().lower()
    state_value = body.state.strip().upper()

    if device not in ("led", "relay"):
        raise HTTPException(status_code=400, detail="Thiết bị phải là 'led' hoặc 'relay'")
    if state_value not in ("ON", "OFF"):
        raise HTTPException(status_code=400, detail="Trạng thái phải là 'ON' hoặc 'OFF'")
    if mqtt_client is None or not state["mqtt_connected"]:
        raise HTTPException(status_code=503, detail="Chưa kết nối MQTT Cloud, vui lòng thử lại")

    request_id = uuid.uuid4().hex[:12]
    payload = {
        "request_id": request_id,
        "device": device,
        "state": state_value,
        "source": "cloud_dashboard",
        "ts": now_iso(),
    }
    info = mqtt_client.publish(TOPIC_CONTROL, json.dumps(payload), qos=1)
    if info.rc != mqtt.MQTT_ERR_SUCCESS:
        raise HTTPException(status_code=503, detail=f"Publish MQTT lỗi rc={info.rc}")

    pending_commands[request_id] = {
        "device": device,
        "state": state_value,
        "sent_at": time.time(),
    }
    db_insert_command(request_id, device, state_value)
    log_event("COMMAND", TOPIC_CONTROL, f"Dashboard gửi: {device} -> {state_value} | request={request_id}")
    broadcast(
        {
            "type": "control_sent",
            "data": {"request_id": request_id, "device": device, "state": state_value},
        }
    )
    return {"ok": True, "request_id": request_id, "device": device, "state": state_value}


def _cache_tts_clip(mp3_bytes: bytes, pcm_bytes: bytes) -> str:
    clip_id = uuid.uuid4().hex[:12]
    tts_audio_cache[clip_id] = (mp3_bytes, pcm_bytes)
    while len(tts_audio_cache) > MAX_TTS_CACHE:
        tts_audio_cache.popitem(last=False)
    return clip_id


async def _synthesize_tts_urls(text: str) -> dict:
    if tts_engine is None or not text.strip():
        return {"tts_ms": 0, "pcm_bytes": 0, "audio_pcm_url": None, "audio_mp3_url": None}
    t0 = time.time()
    try:
        mp3_bytes, pcm_bytes = await tts_engine.synthesize_mp3_and_pcm16(text)
        tts_ms = int((time.time() - t0) * 1000)
        if not pcm_bytes and not mp3_bytes:
            return {"tts_ms": tts_ms, "pcm_bytes": 0, "audio_pcm_url": None, "audio_mp3_url": None}
        clip_id = _cache_tts_clip(mp3_bytes, pcm_bytes)
        return {
            "tts_ms": tts_ms,
            "pcm_bytes": len(pcm_bytes),
            "audio_pcm_url": f"/api/tts_pcm/{clip_id}",
            "audio_mp3_url": f"/api/tts_mp3/{clip_id}",
        }
    except Exception as exc:
        log.warning("TTS lỗi: %s", exc)
        return {"tts_ms": 0, "pcm_bytes": 0, "audio_pcm_url": None, "audio_mp3_url": None}


async def _execute_ai_command(
    user_text: str,
    request_id: str,
    with_tts: bool = True,
    source: str = "text",
) -> dict:
    """Thực thi lệnh AI qua MCP Server, đồng bộ trạng thái/cảm biến và tổng hợp giọng nói TTS."""
    if process_user_command is None:
        raise HTTPException(status_code=503, detail="Chưa nạp được module AI MCP Server (1_Brain_MCP/mcp_server.py)")

    # Kiểm tra watchdog ngay trước khi AI đọc cảm biến để không trả số liệu cũ khi Board 2 vừa bị rút
    with state_lock:
        _is_online = bool(state["node"].get("online", False))
        _last_rx = float(state.get("last_sensor_rx_at", 0.0))
        _timeout_s = _node_timeout_seconds()
    if _is_online and _last_rx > 0 and (time.time() - _last_rx) > _timeout_s:
        _mark_node_offline(f"mất tín hiệu cảm biến quá {int(_timeout_s)}s")

    # Đảm bảo mcp_server có số liệu cảm biến & trạng thái nút thật mới nhất từ Dashboard
    try:
        import mcp_server as _mcp
        with state_lock:
            node_online = bool(state["node"].get("online", False))
            latest = (state.get("latest") or {}) if node_online else {}
            if node_online:
                if latest.get("temperature") is not None:
                    _mcp.current_sensor_data["temperature"] = latest["temperature"]
                if latest.get("humidity") is not None:
                    _mcp.current_sensor_data["humidity"] = latest["humidity"]
                if latest.get("light") is not None:
                    _mcp.current_sensor_data["light"] = latest["light"]
            else:
                _mcp.current_sensor_data["temperature"] = None
                _mcp.current_sensor_data["humidity"] = None
                _mcp.current_sensor_data["light"] = None
            for k in ("node_id", "online", "ip", "rssi", "fw", "uptime_s"):
                if k in state["node"]:
                    _mcp.node_status_data[k] = state["node"][k]
            _mcp.node_status_data["monitoring_mode"] = dict(monitoring_config)
    except Exception:
        pass

    with state_lock:
        start_reset_seq = int(state.get("reset_seq", 0))

    t0 = time.time()
    log_event("AI_COMMAND_SENT", TOPIC_AI, f"[{source}] Lệnh: {request_id[:8]} | '{user_text[:60]}'")
    ai_response = await asyncio.to_thread(process_user_command, user_text)
    llm_ms = int((time.time() - t0) * 1000)
    ts = now_iso()

    with state_lock:
        cur_seq = int(state.get("reset_seq", 0))
    if cur_seq != start_reset_seq:
        return {
            "ok": True,
            "aborted": True,
            "reset_seq": cur_seq,
            "reply": "",
            "display_text": "",
            "response": "",
            "audio_pcm_url": "",
            "audio_mp3_url": "",
        }

    # Đồng bộ chế độ giám sát từ mcp_server về Dashboard
    try:
        import mcp_server as _mcp
        with state_lock:
            if "monitoring_mode" in _mcp.node_status_data:
                monitoring_config.update(_mcp.node_status_data["monitoring_mode"])
        broadcast({"type": "monitoring_mode", "data": {"config": monitoring_config}})
    except Exception:
        pass

    tts_info = await _synthesize_tts_urls(ai_response) if with_tts else {
        "tts_ms": 0, "pcm_bytes": 0, "audio_pcm_url": None, "audio_mp3_url": None
    }

    with state_lock:
        cur_seq = int(state.get("reset_seq", 0))
    if cur_seq != start_reset_seq:
        return {
            "ok": True,
            "aborted": True,
            "reset_seq": cur_seq,
            "reply": "",
            "display_text": "",
            "response": "",
            "audio_pcm_url": "",
            "audio_mp3_url": "",
        }

    payload = {
        "ok": True,
        "request_id": request_id,
        "source": source,
        "transcript": user_text,
        "user_text": user_text,
        "reply": ai_response,
        "response": ai_response,
        "display_text": ai_response,
        "latency_ms": llm_ms,
        "llm_ms": llm_ms,
        **tts_info,
        "timestamp": ts,
        "monitoring_config": monitoring_config,
    }
    broadcast({"type": "ai_response", "data": payload})
    log_event("AI_COMMAND", TOPIC_AI, f"Trả lời ({request_id[:8]}, LLM={llm_ms}ms, TTS={tts_info['tts_ms']}ms): {str(ai_response)[:90]}")
    return payload


@app.post("/api/ai/command")
async def api_ai_command(body: dict):
    """API gọi process_user_command từ Web Dashboard (chỉ nhận khi chế độ là 'text')."""
    with state_lock:
        current_vmode = state["voice_input_mode"]
    if current_vmode != "text":
        raise HTTPException(
            status_code=409,
            detail="Đang ở chế độ Nói lệnh (LCD). Chuyển switch sang 'Gửi lệnh AI' để gõ lệnh trên Web.",
        )
    user_text = str(body.get("command") or body.get("user_text") or body.get("text") or "").strip()
    request_id = str(body.get("request_id") or uuid.uuid4().hex[:12])
    if not user_text:
        raise HTTPException(status_code=400, detail="Tham số 'command' hoặc 'user_text' không được để trống")
    try:
        return await _execute_ai_command(user_text, request_id, with_tts=True, source="web_text")
    except HTTPException:
        raise
    except Exception as e:
        log_event("ERROR", TOPIC_AI, f"Lỗi API /api/ai/command: {e}")
        raise HTTPException(status_code=500, detail=f"Server lỗi: {str(e)[:200]}")


@app.post("/api/command")
async def api_board1_command(body: dict):
    """Endpoint tương thích cho Board 1 ESP32-S3 gửi POST /api/command."""
    user_text = str(body.get("text") or body.get("command") or body.get("user_text") or "").strip()
    request_id = str(body.get("request_id") or uuid.uuid4().hex[:12])
    if not user_text:
        raise HTTPException(status_code=400, detail="Tham số 'text' không được để trống")
    try:
        return await _execute_ai_command(user_text, request_id, with_tts=True, source="esp32_text")
    except HTTPException:
        raise
    except Exception as e:
        log_event("ERROR", TOPIC_AI, f"Lỗi API /api/command: {e}")
        raise HTTPException(status_code=500, detail=f"Server lỗi: {str(e)[:200]}")


@app.post("/api/voice_pcm")
async def api_voice_pcm(request: Request):
    """Nhận âm thanh PCM 16kHz 16-bit mono từ micro INMP441 Board 1 -> Whisper GPU -> MCP -> Edge-TTS."""
    with state_lock:
        current_vmode = state["voice_input_mode"]
        start_reset_seq = int(state.get("reset_seq", 0))
    if current_vmode != "lcd":
        return {
            "ok": True,
            "ignored": True,
            "mode": current_vmode,
            "reply": "Đang ở chế độ Gửi lệnh AI — Mic LCD tạm tắt.",
            "display_text": "Đang ở chế độ Gửi lệnh AI — Mic LCD tạm tắt.",
            "audio_pcm_url": "",
        }
    if stt_engine is None:
        raise HTTPException(status_code=503, detail="STT Engine chưa sẵn sàng")

    raw_audio = await request.body()
    if len(raw_audio) < 3200:
        raise HTTPException(status_code=400, detail="Dữ liệu âm thanh quá ngắn (< 0.1s)")

    sample_rate = int(request.headers.get("X-Sample-Rate", "16000"))
    t_stt = time.time()
    transcript = await asyncio.to_thread(stt_engine.transcribe_pcm16, raw_audio, sample_rate)
    stt_ms = int((time.time() - t_stt) * 1000)

    with state_lock:
        cur_seq = int(state.get("reset_seq", 0))
    if cur_seq != start_reset_seq:
        return {
            "ok": True,
            "aborted": True,
            "reset_seq": cur_seq,
            "reply": "",
            "display_text": "",
            "response": "",
            "audio_pcm_url": "",
            "audio_mp3_url": "",
        }

    if not transcript:
        log_event("VOICE", TOPIC_AI, f"[esp32_mic] Bỏ qua nhiễu nền / chưa rõ lời ({len(raw_audio)} bytes, {stt_ms}ms)")
        return {
            "ok": True,
            "ignored": True,
            "transcript": "",
            "reply": "",
            "display_text": "",
            "response": "",
            "stt_ms": stt_ms,
            "latency_ms": stt_ms,
            "audio_pcm_url": "",
            "audio_mp3_url": "",
        }

    request_id = uuid.uuid4().hex[:12]
    result = await _execute_ai_command(transcript, request_id, with_tts=True, source="esp32_mic")
    result["stt_ms"] = stt_ms
    result["total_ms"] = stt_ms + result.get("llm_ms", 0) + result.get("tts_ms", 0)
    return result


@app.post("/api/voice_upload")
async def api_voice_upload(request: Request):
    """Nhận âm thanh từ micro trình duyệt (WebM/Ogg/WAV) qua multipart hoặc JSON base64."""
    with state_lock:
        current_vmode = state["voice_input_mode"]
    if current_vmode != "web":
        raise HTTPException(
            status_code=409,
            detail="Đang ở chế độ Màn hình LCD (ESP32-S3). Chuyển switch sang 'Web (Chat / Mic PC)' để dùng mic máy tính.",
        )
    if stt_engine is None:
        raise HTTPException(status_code=503, detail="STT Engine chưa sẵn sàng")

    content_type = request.headers.get("content-type", "")
    raw_bytes = b""
    fmt_hint = None

    if "multipart/form-data" in content_type:
        form = await request.form()
        upload = form.get("file") or form.get("audio")
        if upload is None:
            raise HTTPException(status_code=400, detail="Thiếu file âm thanh")
        raw_bytes = await upload.read()
        fname = getattr(upload, "filename", "") or ""
        if "." in fname:
            fmt_hint = fname.rsplit(".", 1)[-1].lower()
    else:
        body = await request.json()
        b64 = str(body.get("audio_base64") or "").strip()
        if not b64:
            raise HTTPException(status_code=400, detail="Thiếu audio_base64")
        if "," in b64:
            b64 = b64.split(",", 1)[1]
        raw_bytes = base64.b64decode(b64)
        fmt_hint = body.get("format")

    t_stt = time.time()
    transcript = await asyncio.to_thread(stt_engine.transcribe_audio_bytes, raw_bytes, fmt_hint)
    stt_ms = int((time.time() - t_stt) * 1000)

    if not transcript:
        fallback_reply = "Chưa nghe rõ giọng nói, bạn thử nói gần mic hơn nhé."
        tts_info = await _synthesize_tts_urls(fallback_reply)
        return {"ok": False, "transcript": "", "reply": fallback_reply, "response": fallback_reply, "stt_ms": stt_ms, **tts_info}

    request_id = uuid.uuid4().hex[:12]
    result = await _execute_ai_command(transcript, request_id, with_tts=True, source="web_mic")
    result["stt_ms"] = stt_ms
    result["total_ms"] = stt_ms + result.get("llm_ms", 0) + result.get("tts_ms", 0)
    return result


@app.get("/api/tts_pcm/{clip_id}")
def api_tts_pcm(clip_id: str):
    """Stream raw PCM 16kHz 16-bit signed mono ra loa MAX98357A của Board 1 ESP32-S3 (tự ngắt nếu bấm Đặt lại)."""
    clip = tts_audio_cache.get(clip_id)
    if not clip:
        raise HTTPException(status_code=404, detail="Không tìm thấy audio PCM")
    _, pcm_bytes = clip
    with state_lock:
        start_seq = int(state.get("reset_seq", 0))

    async def pcm_chunk_stream():
        chunk_size = 4096
        for offset in range(0, len(pcm_bytes), chunk_size):
            with state_lock:
                cur_seq = int(state.get("reset_seq", 0))
            if cur_seq != start_seq:
                break
            yield pcm_bytes[offset:offset + chunk_size]
            await asyncio.sleep(0)

    return StreamingResponse(
        pcm_chunk_stream(),
        media_type="application/octet-stream",
        headers={"Content-Length": str(len(pcm_bytes)), "Cache-Control": "no-store"},
    )


@app.get("/api/tts_mp3/{clip_id}")
def api_tts_mp3(clip_id: str):
    """Phát lại giọng nói tiếng Việt MP3 trên Web Dashboard."""
    clip = tts_audio_cache.get(clip_id)
    if not clip:
        raise HTTPException(status_code=404, detail="Không tìm thấy audio MP3")
    mp3_bytes, _ = clip
    return Response(
        content=mp3_bytes,
        media_type="audio/mpeg",
        headers={"Content-Length": str(len(mp3_bytes)), "Cache-Control": "no-store"},
    )


@app.get("/api/export.csv")
def api_export_csv():
    rows = db_history(5000)
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["ts", "node_id", "source", "temperature", "humidity", "light", "rssi"])
    for row in rows:
        writer.writerow(
            [
                row["ts"],
                row["node_id"],
                row["source"],
                row["temperature"],
                row["humidity"],
                row["light"],
                row["rssi"],
            ]
        )
    return StreamingResponse(
        io.BytesIO(buffer.getvalue().encode("utf-8-sig")),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=telemetry.csv"},
    )


@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket):
    await ws.accept()
    ui_clients.add(ws)
    try:
        # Gửi snapshot ban đầu với monitoring_config và ai_available
        await ws.send_text(json.dumps({"type": "snapshot", "data": snapshot()}, ensure_ascii=False))
        
        # Broadcast cấu hình giám sát hiện tại cho tất cả client mới
        broadcast({"type": "monitoring_mode", "data": {"config": monitoring_config}})
        
        while True:
            # Giữ kết nối; trình duyệt có thể gửi ping
            await ws.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        ui_clients.discard(ws)


app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")


@app.get("/")
def index():
    return FileResponse(BASE_DIR / "static" / "index.html")


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=PORT)
