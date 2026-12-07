import sys
import os
import json
import re
import time
import threading
from collections import deque
from datetime import datetime
import paho.mqtt.client as mqtt
import ollama

_THIS_DIR = os.path.dirname(os.path.abspath(__file__))
if _THIS_DIR not in sys.path:
    sys.path.insert(0, _THIS_DIR)

from model_config import OLLAMA_MODEL, OLLAMA_THINK, OLLAMA_KEEP_ALIVE

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

# ==========================================================
# 1. CẤU HÌNH MQTT BROKER & TRẠNG THÁI THỰC TẾ BOARD 2
# ==========================================================
MQTT_BROKER = os.getenv("MQTT_HOST", "localhost")
MQTT_PORT = int(os.getenv("MQTT_PORT", "1883"))
TOPIC_PREFIX = os.getenv("TOPIC_PREFIX", "hutech/aiot/23drta1")
TOPIC_SENSORS = f"{TOPIC_PREFIX}/sensors"
TOPIC_STATUS = f"{TOPIC_PREFIX}/status"
TOPIC_MODE = f"{TOPIC_PREFIX}/mode"

# Dữ liệu cảm biến thực tế mới nhất từ Board 2 (DHT22 & BH1750)
current_sensor_data = {
    "temperature": None,
    "humidity": None,
    "light": None,
}

# Trạng thái nút cảm biến Board 2 & cấu hình chế độ giám sát
node_status_data = {
    "node_id": "esp32-node-02",
    "online": False,
    "ip": None,
    "rssi": None,
    "fw": None,
    "uptime_s": None,
    "sensors_attached": ["DHT22 (nhiệt độ, độ ẩm)", "BH1750 (ánh sáng lux)"],
    "monitoring_mode": {
        "mode": "normal",
        "interval_s": 5,
        "temp_max": 35.0,
        "hum_max": 80.0,
        "lux_min": 50.0,
    },
}

# Giữ biến tương thích cho các module cũ nếu có import
device_states = {
    "monitoring_mode": node_status_data["monitoring_mode"],
}

is_mqtt_connected = False

mqtt_client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)


def on_connect(client, userdata, flags, rc, properties=None):
    global is_mqtt_connected
    if rc == 0:
        is_mqtt_connected = True
        print("✅ [MQTT] Đã kết nối thành công tới MQTT Broker!")
        client.subscribe([(TOPIC_SENSORS, 1), (TOPIC_STATUS, 1)])
        print(f"📡 [MQTT] Đang lắng nghe: {TOPIC_SENSORS} & {TOPIC_STATUS}")
    else:
        print(f"❌ [MQTT] Kết nối thất bại, mã lỗi: {rc}")


def on_message(client, userdata, msg):
    global current_sensor_data
    try:
        payload = json.loads(msg.payload.decode("utf-8"))
        if msg.topic == TOPIC_SENSORS:
            if payload.get("temperature") is not None:
                current_sensor_data["temperature"] = round(float(payload["temperature"]), 1)
            if payload.get("humidity") is not None:
                current_sensor_data["humidity"] = round(float(payload["humidity"]), 1)
            light_val = payload.get("light", payload.get("lux"))
            if light_val is not None:
                current_sensor_data["light"] = round(float(light_val))
            node_status_data["online"] = True
            if payload.get("rssi") is not None:
                node_status_data["rssi"] = payload.get("rssi")
        elif msg.topic == TOPIC_STATUS:
            for key in ("node_id", "online", "ip", "rssi", "fw", "uptime_s"):
                if key in payload:
                    node_status_data[key] = payload[key]
            if payload.get("online") is False:
                node_status_data["online"] = False
                node_status_data["ip"] = None
                node_status_data["rssi"] = None
                current_sensor_data["temperature"] = None
                current_sensor_data["humidity"] = None
                current_sensor_data["light"] = None
            if "mode" in payload or "interval_s" in payload:
                node_status_data["monitoring_mode"]["mode"] = payload.get(
                    "mode", node_status_data["monitoring_mode"]["mode"]
                )
                if payload.get("interval_s") is not None:
                    node_status_data["monitoring_mode"]["interval_s"] = int(payload["interval_s"])
    except Exception as exc:
        print(f"⚠️ [MQTT] Lỗi đọc gói tin: {exc}")


mqtt_client.on_connect = on_connect
mqtt_client.on_message = on_message

try:
    mqtt_client.connect(MQTT_BROKER, MQTT_PORT, keepalive=60)
    mqtt_client.loop_start()
except Exception:
    print("⚠️ [MQTT] Chưa phát hiện MQTT Broker chạy trên localhost:1883.")


# ==========================================================
# 2. ĐỊNH NGHĨA 03 MCP TOOLS CHUẨN ĐỀ TÀI ĐỒ ÁN AIoT HUTECH
# ==========================================================

def _assess_temperature(temp: float | None) -> tuple[str, str]:
    comfort = "24–28°C"
    if temp is None:
        return comfort, "chưa có số liệu nhiệt độ"
    if temp < 20.0:
        return comfort, "khá lạnh, nên mặc thêm áo ấm"
    if temp < 24.0:
        return comfort, "mát mẻ"
    if temp <= 28.0:
        return comfort, "dễ chịu, thoải mái để nghỉ ngơi hoặc học tập"
    if temp <= 30.0:
        return comfort, "hơi ấm"
    return comfort, "hơi nóng, nên thông gió hoặc làm mát"


def _assess_humidity(hum: float | None) -> tuple[str, str]:
    comfort = "40–65%"
    if hum is None:
        return comfort, "chưa có số liệu độ ẩm"
    if hum < 40.0:
        return comfort, "khá khô"
    if hum <= 65.0:
        return comfort, "cân bằng và dễ chịu, không lo ẩm mốc hay khô da"
    if hum <= 75.0:
        return comfort, "hơi ẩm"
    return comfort, "ẩm cao, dễ gây ẩm mốc đồ đạc"


def _assess_light(lux: float | None) -> tuple[str, str]:
    comfort = "300–700 Lux (đọc sách)"
    if lux is None:
        return comfort, "chưa có số liệu ánh sáng"
    if lux < 50:
        return comfort, "rất tối, quá tối để đọc sách, nên bật đèn"
    if lux < 200:
        return comfort, "hơi tối để đọc sách, nên bật thêm đèn bàn cho đỡ mỏi mắt"
    if lux < 300:
        return comfort, "ánh sáng trung bình, nên tăng sáng nếu đọc sách lâu"
    if lux <= 700:
        return comfort, "đủ sáng tốt để đọc sách và học bài, không chói"
    if lux <= 1000:
        return comfort, "sáng rõ"
    return comfort, "rất sáng, có thể hơi chói mắt"


# TOOL 1: Đọc dữ liệu môi trường (DHT22 & BH1750 trên Board 2)
def read_sensor_data(sensor_type: str) -> str:
    """Đọc dữ liệu cảm biến môi trường thực tế từ DHT22 và BH1750 trên Board 2 kèm đánh giá ngưỡng."""
    valid_sensors = ["temperature", "humidity", "light", "all"]
    if sensor_type not in valid_sensors:
        return json.dumps(
            {
                "status": "error",
                "message": f"Loại cảm biến '{sensor_type}' không hợp lệ. Chọn: {valid_sensors}",
            },
            ensure_ascii=False,
        )

    if not node_status_data.get("online", False):
        return json.dumps(
            {
                "status": "offline",
                "node_online": False,
                "node_id": node_status_data.get("node_id", "esp32-node-02"),
                "message": (
                    "Mạch cảm biến Board 2 hiện đang ngoại tuyến (mất kết nối), không thể đọc nhiệt độ, "
                    "độ ẩm hay ánh sáng. Hãy báo rõ cho người dùng kiểm tra nguồn điện hoặc Wi-Fi của "
                    "Board 2 và tuyệt đối không nêu lại số liệu cũ."
                ),
            },
            ensure_ascii=False,
        )

    temp = current_sensor_data["temperature"]
    hum = current_sensor_data["humidity"]
    lux = current_sensor_data["light"]
    if temp is None and hum is None and lux is None:
        return json.dumps(
            {
                "status": "error",
                "message": "Chưa nhận được dữ liệu từ nút cảm biến Board 2.",
            },
            ensure_ascii=False,
        )

    t_range, t_assess = _assess_temperature(temp)
    h_range, h_assess = _assess_humidity(hum)
    l_range, l_assess = _assess_light(lux)

    if sensor_type == "temperature":
        result = {
            "sensor": "DHT22",
            "temperature": temp,
            "unit": "°C",
            "comfort_range": t_range,
            "assessment": t_assess,
        }
    elif sensor_type == "humidity":
        result = {
            "sensor": "DHT22",
            "humidity": hum,
            "unit": "%",
            "comfort_range": h_range,
            "assessment": h_assess,
        }
    elif sensor_type == "light":
        result = {
            "sensor": "BH1750",
            "light": lux,
            "unit": "Lux",
            "comfort_range": l_range,
            "assessment": l_assess,
        }
    else:
        result = {
            "DHT22": {"temperature": temp, "humidity": hum},
            "BH1750": {"light": lux},
            "comfort_range": {
                "temperature": t_range,
                "humidity": h_range,
                "light": l_range,
            },
            "assessment": {
                "temperature": t_assess,
                "humidity": h_assess,
                "light": l_assess,
            },
        }

    return json.dumps({"status": "success", "data": result}, ensure_ascii=False)


# TOOL 2: Truy vấn trạng thái nút cảm biến / phần cứng hiện có
def query_node_status(info_type: str = "all") -> str:
    """Kiểm tra trạng thái online/offline, Wi-Fi, phần cứng cảm biến và chế độ giám sát của Board 2."""
    valid_types = ["all", "connection", "monitoring", "hardware"]
    if info_type not in valid_types:
        return json.dumps(
            {
                "status": "error",
                "message": f"Tham số '{info_type}' không hợp lệ. Chọn: {valid_types}",
            },
            ensure_ascii=False,
        )

    if info_type == "connection":
        data = {
            "node_id": node_status_data["node_id"],
            "online": node_status_data["online"],
            "ip": node_status_data["ip"],
            "rssi_dbm": node_status_data["rssi"],
            "uptime_s": node_status_data["uptime_s"],
        }
    elif info_type == "monitoring":
        data = node_status_data["monitoring_mode"]
    elif info_type == "hardware":
        data = {
            "node_id": node_status_data["node_id"],
            "sensors_attached": node_status_data["sensors_attached"],
            "actuators_attached": [],
        }
    else:
        data = dict(node_status_data)

    return json.dumps({"status": "success", "data": data}, ensure_ascii=False)


# TOOL 3: Thay đổi chế độ giám sát & ngưỡng cảnh báo xuống Board 2 qua MQTT
def set_monitoring_mode(
    mode: str,
    interval_s: int = 5,
    temp_max: float = 35.0,
    hum_max: float = 80.0,
    lux_min: float = 50.0,
) -> str:
    """Thay đổi chế độ giám sát (normal/continuous/alert/eco), chu kỳ đo và ngưỡng cảnh báo."""
    valid_modes = ["normal", "continuous", "alert", "eco"]
    if mode not in valid_modes:
        return json.dumps(
            {"status": "error", "message": f"Chế độ '{mode}' không hợp lệ. Chọn: {valid_modes}"},
            ensure_ascii=False,
        )

    if temp_max < 0 or temp_max > 60:
        return json.dumps(
            {"status": "error", "message": f"Nhiệt độ tối đa '{temp_max}°C' phải nằm trong [0, 60]."},
            ensure_ascii=False,
        )
    if hum_max < 0 or hum_max > 100:
        return json.dumps(
            {"status": "error", "message": f"Độ ẩm tối đa '{hum_max}%' phải nằm trong [0, 100]."},
            ensure_ascii=False,
        )
    if lux_min < 0 or lux_min > 100000:
        return json.dumps(
            {"status": "error", "message": f"Ánh sáng tối thiểu '{lux_min} Lux' phải nằm trong [0, 100000]."},
            ensure_ascii=False,
        )
    if interval_s < 1 or interval_s > 3600:
        return json.dumps(
            {"status": "error", "message": f"Chu kỳ đo '{interval_s}s' phải nằm trong [1, 3600]."},
            ensure_ascii=False,
        )

    cfg = {
        "mode": mode,
        "interval_s": int(interval_s),
        "temp_max": float(temp_max),
        "hum_max": float(hum_max),
        "lux_min": float(lux_min),
    }
    node_status_data["monitoring_mode"] = cfg
    device_states["monitoring_mode"] = cfg

    payload = json.dumps(cfg)
    if is_mqtt_connected:
        mqtt_client.publish(TOPIC_MODE, payload, qos=1)
        print(f"🚀 [MQTT PUBLISH] Gửi chế độ giám sát tới {TOPIC_MODE}: {payload}")
    else:
        print(f"💡 [MÔ PHỎNG] Cập nhật chế độ giám sát: {cfg}")

    return json.dumps(
        {
            "status": "success",
            "message": f"Đã chuyển sang chế độ '{mode}' (chu kỳ {interval_s}s, ngưỡng nhiệt {temp_max}°C, ẩm {hum_max}%, sáng tối thiểu {lux_min} lux).",
            "config": cfg,
        },
        ensure_ascii=False,
    )


# ==========================================================
# 3. SCHEMA MÔ TẢ 03 TOOLS ĐỂ GỬI CHO OLLAMA (FUNCTION CALLING)
# ==========================================================
TOOLS_DEFINITION = [
    {
        "type": "function",
        "function": {
            "name": "read_sensor_data",
            "description": "Đọc thông số môi trường thực tế từ cảm biến DHT22 (nhiệt độ, độ ẩm) hoặc BH1750 (cường độ ánh sáng lux) trên nút Board 2.",
            "parameters": {
                "type": "object",
                "properties": {
                    "sensor_type": {
                        "type": "string",
                        "enum": ["temperature", "humidity", "light", "all"],
                        "description": "Loại cảm biến muốn đọc.",
                    }
                },
                "required": ["sensor_type"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "query_node_status",
            "description": "Truy vấn trạng thái kết nối online/offline, Wi-Fi RSSI, danh sách cảm biến đang gắn trên Board 2 và chế độ giám sát hiện tại.",
            "parameters": {
                "type": "object",
                "properties": {
                    "info_type": {
                        "type": "string",
                        "enum": ["all", "connection", "monitoring", "hardware"],
                        "description": "Nhóm thông tin trạng thái muốn kiểm tra.",
                    }
                },
                "required": ["info_type"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "set_monitoring_mode",
            "description": "Thay đổi chế độ giám sát môi trường (normal/continuous/alert/eco), chu kỳ gửi dữ liệu (interval_s) và ngưỡng cảnh báo (temp_max, hum_max, lux_min) gửi xuống Board 2 qua MQTT.",
            "parameters": {
                "type": "object",
                "properties": {
                    "mode": {
                        "type": "string",
                        "enum": ["normal", "continuous", "alert", "eco"],
                        "description": "Chế độ giám sát: normal (mặc định), continuous (đo nhanh liên tục), alert (cảnh báo ngưỡng), eco (tiết kiệm).",
                    },
                    "interval_s": {
                        "type": "integer",
                        "minimum": 1,
                        "maximum": 3600,
                        "description": "Chu kỳ gửi dữ liệu giữa các lần đo (giây).",
                    },
                    "temp_max": {
                        "type": "number",
                        "description": "Ngưỡng nhiệt độ tối đa cảnh báo (°C).",
                    },
                    "hum_max": {
                        "type": "number",
                        "description": "Ngưỡng độ ẩm tối đa cảnh báo (%).",
                    },
                    "lux_min": {
                        "type": "number",
                        "description": "Ngưỡng ánh sáng tối thiểu cảnh báo (lux).",
                    },
                },
                "required": ["mode"],
            },
        },
    },
]

SYSTEM_PROMPT = (
    "Bạn là Trợ lý AIoT HUTECH kết nối 2 nút ESP32: Nút 1 (ESP32-S3) giọng nói/TFT; "
    "Nút 2 (ESP32-DevKitC-1) chỉ gắn cảm biến DHT22 (nhiệt độ, độ ẩm) và BH1750 (ánh sáng lux) — KHÔNG có LED ngoài, quạt hay relay. "
    "3 tool MCP (dùng đúng enum): "
    "read_sensor_data(['temperature','humidity','light','all']), "
    "query_node_status(['all','connection','monitoring','hardware']), "
    "set_monitoring_mode(['normal','continuous','alert','eco'], interval_s, temp_max, hum_max, lux_min). "
    "Quy tắc: "
    "(1) Hỏi trực tiếp hoặc gián tiếp về phòng (đọc sách/học bài->light; ẩm mốc/phơi đồ->humidity; nóng/lạnh/áo khoác->temperature; ngủ/thoải mái->all; kể cả lỗi STT nhẹ 'đọc sát','đồ ẩm','như đồ'): "
    "số liệu cảm biến thay đổi liên tục nên KHÔNG BAO GIỜ tự đoán hay dùng lại con số ở lượt trước, LUÔN gọi read_sensor_data để lấy số liệu thật mới nhất rồi đối chiếu trường assessment/comfort_range để nhận xét tự nhiên. Không bịa rằng có công tắc bật đèn nếu Board 2 không có relay. "
    "(2) Hỏi kiến thức đời sống/toán/lịch sử/trò chuyện không liên quan cảm biến phòng: KHÔNG gọi tool, KHÔNG bịa số cảm biến. "
    "(3) Yêu cầu bật/tắt LED, quạt, relay: KHÔNG gọi tool, báo lịch sự Board 2 chỉ có DHT22 và BH1750. "
    "(4) Trả lời 100% tiếng Việt tự nhiên, súc tích (1-2 câu), KHÔNG lẫn chữ Trung hay tên biến kỹ thuật."
)


CHAT_SYSTEM_PROMPT = (
    "Bạn là Trợ lý AI tiếng Việt thân thiện, thông minh của sinh viên HUTECH. "
    "Trả lời chính xác, tự nhiên, 100% tiếng Việt (tuyệt đối không lẫn chữ Trung Quốc, không markdown) và ngắn gọn (1-2 câu) để phát ra loa. "
    "Không nhắc đến cảm biến hay Board 2 khi người dùng hỏi kiến thức đời sống bình thường, nhưng luôn bám sát ngữ cảnh hội thoại trước đó nếu là câu hỏi nối tiếp."
)

_UNSUPPORTED_ACTUATOR_KEYWORDS = (
    "bật đèn", "tắt đèn", "mở đèn",
    "bật quạt", "tắt quạt", "mở quạt",
    "đóng relay", "bật relay", "tắt relay", "rơ le", "máy bơm",
    "điều hòa", "máy lạnh", "còi", "rèm cửa", "tivi",
)

_WEEKDAYS_VI = ("Thứ Hai", "Thứ Ba", "Thứ Tư", "Thứ Năm", "Thứ Sáu", "Thứ Bảy", "Chủ Nhật")
_SHORT_FILLER_TOKENS = {"wow", "hmm", "hmmm", "um", "uh", "alo", "alô", "ừ", "ừm", "ờ", "à", "ok", "ô kê", "hả", "gì"}
_GREETING_TOKENS = {"hi", "hello", "xin chào", "chào", "chào bạn", "chào bot"}
_BYE_TOKENS = {"bye", "bye bye", "tạm biệt", "gặp lại sau"}

_HISTORY_TTL_S = 180.0
_conversation_history: deque[tuple[float, str, str]] = deque(maxlen=4)
_history_lock = threading.Lock()


def _now_context_str() -> str:
    now = datetime.now()
    wd = _WEEKDAYS_VI[now.weekday()]
    return f"Thời gian hiện tại: {now.strftime('%H:%M')} ({wd}, ngày {now.strftime('%d/%m/%Y')})."


def _get_recent_history_messages() -> list[dict[str, str]]:
    cutoff = time.time() - _HISTORY_TTL_S
    msgs: list[dict[str, str]] = []
    with _history_lock:
        valid = [item for item in _conversation_history if item[0] >= cutoff]
        if len(valid) != len(_conversation_history):
            _conversation_history.clear()
            _conversation_history.extend(valid)
        for _, u_txt, a_txt in valid:
            msgs.append({"role": "user", "content": u_txt})
            msgs.append({"role": "assistant", "content": a_txt})
    return msgs


def _append_history(user_text: str, assistant_reply: str) -> None:
    if not user_text or not assistant_reply:
        return
    with _history_lock:
        _conversation_history.append((time.time(), user_text, assistant_reply))


def reset_conversation_history() -> int:
    """Xóa toàn bộ bộ nhớ hội thoại đa lượt khi người dùng ấn Reset."""
    with _history_lock:
        cleared = len(_conversation_history)
        _conversation_history.clear()
        return cleared


def _is_unsupported_actuator_request(text: str) -> bool:
    low = (text or "").lower()
    return any(kw in low for kw in _UNSUPPORTED_ACTUATOR_KEYWORDS)


def _infer_fallback_sensor_type(text: str) -> str | None:
    """Suy luận cảm biến cần đọc nếu câu hỏi nhắc trực tiếp/gián tiếp tới môi trường phòng."""
    low = (text or "").lower()
    # Bỏ qua câu giả định đời sống có sẵn con số nhiệt độ không hỏi phòng (vd: "Trời nóng 35 độ nên làm gì?")
    if re.search(r"\b\d+\s*(độ|°c|%|lux)\b", low) and "phòng" not in low:
        return None

    has_temp = any(k in low for k in ("nhiệt độ", "nóng không", "lạnh không", "mát không", "áo khoác"))
    has_hum = any(k in low for k in ("độ ẩm", "ẩm mốc", "phơi đồ", "khô da"))
    has_light = any(k in low for k in ("ánh sáng", "cường độ sáng", "lux", "đọc sách", "học bài", "đủ sáng", "có tối", "tối không"))

    hits = int(has_temp) + int(has_hum) + int(has_light)
    if hits >= 2 or "thông số phòng" in low or ("ngủ" in low and "phòng" in low):
        return "all"
    if has_light:
        return "light"
    if has_hum:
        return "humidity"
    if has_temp:
        return "temperature"
    return None


def _try_realtime_clock_reply(user_text: str) -> str | None:
    low = re.sub(r"[?!.,;:]+", "", (user_text or "").lower()).strip()
    time_triggers = ("mấy giờ", "giờ hiện tại", "bây giờ là mấy giờ", "hôm nay là thứ mấy", "hôm nay ngày mấy", "hôm nay ngày bao nhiêu")
    if any(t in low for t in time_triggers):
        now = datetime.now()
        wd = _WEEKDAYS_VI[now.weekday()]
        return f"Bây giờ là {now.hour} giờ {now.minute:02d} phút ({wd}, ngày {now.strftime('%d/%m/%Y')})."
    return None


def _try_short_filler_reply(user_text: str) -> str | None:
    low = re.sub(r"[?!.,;:…\"']+", "", (user_text or "").lower()).strip()
    if not low:
        return "Mình đang nghe đây, bạn cần kiểm tra thông số phòng hay hỏi gì không?"
    if low in _SHORT_FILLER_TOKENS or (len(low.split()) <= 2 and all(tok in _SHORT_FILLER_TOKENS for tok in low.split())):
        return "Mình đang nghe đây, bạn cần kiểm tra thông số phòng hay hỏi gì không?"
    if low in _GREETING_TOKENS:
        return "Chào bạn, mình là trợ lý AIoT HUTECH, bạn cần kiểm tra cảm biến hay hỏi gì không?"
    if low in _BYE_TOKENS:
        return "Tạm biệt bạn, chúc bạn học tập và làm việc hiệu quả nhé!"
    return None


_CJK_RE = re.compile(r"[\u4e00-\u9fff]+")
_TECH_REPLACEMENTS = (
    (r"\btemp_max\b", "ngưỡng nhiệt độ tối đa"),
    (r"\bhum_max\b", "ngưỡng độ ẩm tối đa"),
    (r"\blux_min\b", "ngưỡng ánh sáng tối thiểu"),
    (r"\binterval_s\b", "chu kỳ đo"),
    (r"\besp32-node-02\b", "nút cảm biến Board 2"),
)


def _clean_tts_output(text: str) -> str:
    cleaned = (text or "").strip()
    cleaned = _CJK_RE.sub("", cleaned)
    cleaned = cleaned.replace("**", "").replace("__", "").replace("`", "")
    cleaned = re.sub(r"^#+\s*", "", cleaned, flags=re.MULTILINE)
    for pat, repl in _TECH_REPLACEMENTS:
        cleaned = re.sub(pat, repl, cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s+([,.!?;:])", r"\1", cleaned)
    cleaned = re.sub(r"\s{2,}", " ", cleaned).strip()
    return cleaned


# ==========================================================
# 4. HÀM XỬ LÝ RA LỆNH VỚI OLLAMA (DUAL-PATH: MCP TOOLS + FREE CHAT)
# ==========================================================
def process_user_command(user_text: str, model_name: str = OLLAMA_MODEL) -> str:
    """Gửi câu nói người dùng tới Ollama: xử lý nhanh giờ/nhiễu, gọi MCP Tool hoặc trả lời tự do."""
    clean_input = (user_text or "").strip()
    if not clean_input:
        return "Mình đang nghe đây, bạn cần kiểm tra thông số phòng hay hỏi gì không?"

    clock_reply = _try_realtime_clock_reply(clean_input)
    if clock_reply:
        _append_history(clean_input, clock_reply)
        return clock_reply

    filler_reply = _try_short_filler_reply(clean_input)
    if filler_reply:
        return filler_reply

    if _is_unsupported_actuator_request(clean_input):
        refusal = (
            "Board 2 hiện chỉ gắn cảm biến DHT22 và BH1750, chưa lắp đèn, quạt hay relay "
            "nên mình chưa thể điều khiển bật tắt thiết bị ngoài ạ."
        )
        _append_history(clean_input, refusal)
        return refusal

    history_msgs = _get_recent_history_messages()
    now_ctx = _now_context_str()

    messages = [{"role": "system", "content": f"{SYSTEM_PROMPT}\n{now_ctx}"}]
    messages.extend(history_msgs)
    messages.append({"role": "user", "content": clean_input})

    response = ollama.chat(
        model=model_name,
        messages=messages,
        tools=TOOLS_DEFINITION,
        think=OLLAMA_THINK,
        keep_alive=OLLAMA_KEEP_ALIVE,
    )

    if response.message.tool_calls:
        tool_results = []
        for tool in response.message.tool_calls:
            func_name = tool.function.name
            args = tool.function.arguments or {}
            print(f"🤖 [AI Tool Calling] Kích hoạt: {func_name}({args})")

            if func_name == "read_sensor_data":
                res = read_sensor_data(args.get("sensor_type", "all"))
            elif func_name == "query_node_status":
                res = query_node_status(args.get("info_type", "all"))
            elif func_name == "set_monitoring_mode":
                res = set_monitoring_mode(
                    args.get("mode", "normal"),
                    int(args.get("interval_s", 5)),
                    float(args.get("temp_max", 35.0)),
                    float(args.get("hum_max", 80.0)),
                    float(args.get("lux_min", 50.0)),
                )
            else:
                res = json.dumps({"status": "error", "message": f"Tool '{func_name}' không tồn tại."}, ensure_ascii=False)

            tool_results.append((func_name, res))

        tool_messages = list(messages)
        tool_messages.append(response.message)
        for _, res_content in tool_results:
            tool_messages.append({"role": "tool", "content": res_content})

        final_response = ollama.chat(
            model=model_name,
            messages=tool_messages,
            think=OLLAMA_THINK,
            keep_alive=OLLAMA_KEEP_ALIVE,
            options={"temperature": 0.2, "num_predict": 160},
        )
        final_text = _clean_tts_output(final_response.message.content)
        _append_history(clean_input, final_text)
        return final_text

    fallback_sensor = _infer_fallback_sensor_type(clean_input)
    if fallback_sensor:
        print(f"🛡️ [Guardrail] Bổ sung read_sensor_data({fallback_sensor!r})")
        live_json = read_sensor_data(fallback_sensor)
        grounded_messages = [
            {"role": "system", "content": f"{SYSTEM_PROMPT}\n{now_ctx}"},
            *history_msgs,
            {
                "role": "user",
                "content": (
                    f"{clean_input}\n\n"
                    f"[DỮ LIỆU CẢM BIẾN THỰC TẾ MỚI NHẤT TỪ BOARD 2]: {live_json}\n"
                    "Hãy trả lời ngắn gọn 1–2 câu bằng tiếng Việt dựa đúng số liệu và assessment ở trên."
                ),
            },
        ]
        grounded_resp = ollama.chat(
            model=model_name,
            messages=grounded_messages,
            think=OLLAMA_THINK,
            keep_alive=OLLAMA_KEEP_ALIVE,
            options={"temperature": 0.2, "num_predict": 160},
        )
        final_text = _clean_tts_output(grounded_resp.message.content)
        _append_history(clean_input, final_text)
        return final_text

    chat_model = os.getenv("IOT_CHAT_MODEL", model_name)
    chat_messages = [{"role": "system", "content": f"{CHAT_SYSTEM_PROMPT}\n{now_ctx}"}]
    chat_messages.extend(history_msgs)
    chat_messages.append({"role": "user", "content": clean_input})

    chat_resp = ollama.chat(
        model=chat_model,
        messages=chat_messages,
        think=OLLAMA_THINK,
        keep_alive=OLLAMA_KEEP_ALIVE,
        options={
            "temperature": 0.2,
            "repeat_penalty": 1.05,
            "num_predict": 160,
        },
    )
    final_text = _clean_tts_output(chat_resp.message.content)
    _append_history(clean_input, final_text)
    return final_text


if __name__ == "__main__":
    print("=" * 60)
    print(f"🚀 TRỢ LÝ AIoT HUTECH - 03 MCP TOOLS + OLLAMA {OLLAMA_MODEL}")
    print("=" * 60)
    demo_tests = [
        "Nhiệt độ và ánh sáng phòng hiện tại bao nhiêu?",
        "Kiểm tra trạng thái nút cảm biến và phần cứng đang gắn",
        "Chuyển sang chế độ cảnh báo nhiệt độ tối đa 32 độ",
        "Bật đèn LED lên giúp tôi",
    ]
    for test_cmd in demo_tests:
        print(f"\n👤 [NGƯỜI DÙNG]: {test_cmd}")
        print(f"🗣️ [TRỢ LÝ AI]: {process_user_command(test_cmd)}")
