import sys
import json
import paho.mqtt.client as mqtt
import ollama
from datetime import datetime

# Import từ model_config (giữ nguyên cấu hình Ollama)
try:
    from model_config import OLLAMA_MODEL, OLLAMA_THINK, OLLAMA_KEEP_ALIVE
except ImportError:
    # Fallback nếu chưa có file config
    OLLAMA_MODEL = "qwen-aiot:3b"
    OLLAMA_THINK = 0
    OLLAMA_KEEP_ALIVE = "30m"

# Cấu hình UTF-8 cho Terminal Windows để hiển thị tiếng Việt không bị lỗi
sys.stdout.reconfigure(encoding='utf-8')

# ==========================================================
# 1. CẤU HÌNH MQTT BROKER & TRẠNG THÁI HỆ THỐNG
# ==========================================================
MQTT_BROKER = "localhost"
MQTT_PORT = 1883
TOPIC_CONTROL = "home/esp32/control"
TOPIC_SENSORS = "home/esp32/sensors"

# Dữ liệu cảm biến mới nhất từ ESP32 (DHT22 & BH1750)
current_sensor_data = {
    "temperature": 29.5,
    "humidity": 68.0,
    "light": 350
}

# Trạng thái hiện tại của LED và Relay
device_states = {
    "led": "OFF",
    "relay": "OFF"
}

# Cấu hình chế độ giám sát (MỚI)
monitoring_config = {
    "mode": "normal",  # normal, fast, eco, alert
    "cycle_seconds": 5,  # chu kỳ gửi cảm biến (s)
    "thresholds": {
        "temperature_high": 40.0,  # °C - cảnh báo nhiệt độ cao
        "humidity_low": 30.0,      # % - cảnh báo độ ẩm thấp
        "humidity_high": 80.0,     # % - cảnh báo độ ẩm cao
        "light_low": 100           # Lux - cảnh báo ánh sáng yếu
    },
    "last_alert_time": None  # thời gian cuối cùng gửi alert (để tránh spam)
}

is_mqtt_connected = False

# Khởi tạo MQTT Client chuẩn Paho 2.x
mqtt_client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)

def on_connect(client, userdata, flags, rc, properties=None):
    global is_mqtt_connected
    if rc == 0:
        is_mqtt_connected = True
        print("✅ [MQTT] Đã kết nối thành công tới MQTT Broker!")
        client.subscribe(TOPIC_SENSORS)
        print(f"📡 [MQTT] Đang lắng nghe topic cảm biến: {TOPIC_SENSORS}")
    else:
        print(f"❌ [MQTT] Kết nối thất bại, mã lỗi: {rc}")

def on_message(client, userdata, msg):
    global current_sensor_data
    try:
        payload = json.loads(msg.payload.decode('utf-8'))
        current_sensor_data.update(payload)
        print(f"📥 [MQTT Cảm biến mới]: {current_sensor_data}")
        
        # Kiểm tra ngưỡng cảnh báo ngay khi nhận dữ liệu mới
        check_thresholds()
    except Exception as e:
        print(f"⚠️ [MQTT] Lỗi đọc gói tin cảm biến: {e}")

mqtt_client.on_connect = on_connect
mqtt_client.on_message = on_message

# Kết nối MQTT (Tự động chuyển sang chế độ mô phỏng nếu chưa bật Mosquitto)
try:
    mqtt_client.connect(MQTT_BROKER, MQTT_PORT, keepalive=60)
    mqtt_client.loop_start()
except Exception as e:
    print("⚠️ [MQTT] Chưa phát hiện MQTT Broker Mosquitto chạy trên localhost:1883.")
    print("👉 Hệ thống tự động chuyển sang chế độ [MÔ PHỎNG PHẦN CỨNG] để bạn test AI bình thường!\n")

# ==========================================================
# 2. HÀM KIỂM TRA NGƯỠNG CẢNH BÁO (MỚI)
# ==========================================================
def check_thresholds():
    """Kiểm tra dữ liệu cảm biến có vượt ngưỡng cảnh báo không."""
    now = datetime.now()
    
    # Kiểm tra nhiệt độ cao
    if current_sensor_data.get("temperature", 0) > monitoring_config["thresholds"]["temperature_high"]:
        alert_msg = f"⚠️ CẢNH BÁO: Nhiệt độ {current_sensor_data['temperature']}°C vượt ngưỡng an toàn ({monitoring_config['thresholds']['temperature_high']}°C)!"
        
        # Chỉ gửi alert nếu đã quá 30 giây kể từ lần cuối (tránh spam)
        if monitoring_config["last_alert_time"] is None or \
           (now - monitoring_config["last_alert_time"]).total_seconds() > 30:
            
            print(alert_msg)
            payload = json.dumps({
                "type": "alert",
                "message": alert_msg,
                "sensor": "temperature",
                "value": current_sensor_data["temperature"],
                "threshold": monitoring_config["thresholds"]["temperature_high"]
            })
            
            if is_mqtt_connected:
                mqtt_client.publish("home/esp32/alerts", payload)
            
            monitoring_config["last_alert_time"] = now
            
    # Kiểm tra độ ẩm thấp
    elif current_sensor_data.get("humidity", 100) < monitoring_config["thresholds"]["humidity_low"]:
        alert_msg = f"⚠️ CẢNH BÁO: Độ ẩm {current_sensor_data['humidity']}% quá thấp (ngưỡng: {monitoring_config['thresholds']['humidity_low']}%)!"
        
        if monitoring_config["last_alert_time"] is None or \
           (now - monitoring_config["last_alert_time"]).total_seconds() > 30:
            
            print(alert_msg)
            payload = json.dumps({
                "type": "alert",
                "message": alert_msg,
                "sensor": "humidity",
                "value": current_sensor_data["humidity"],
                "threshold": monitoring_config["thresholds"]["humidity_low"]
            })
            
            if is_mqtt_connected:
                mqtt_client.publish("home/esp32/alerts", payload)
            
            monitoring_config["last_alert_time"] = now
            
    # Kiểm tra độ ẩm cao
    elif current_sensor_data.get("humidity", 0) > monitoring_config["thresholds"]["humidity_high"]:
        alert_msg = f"⚠️ CẢNH BÁO: Độ ẩm {current_sensor_data['humidity']}% quá cao (ngưỡng: {monitoring_config['thresholds']['humidity_high']}%)!"
        
        if monitoring_config["last_alert_time"] is None or \
           (now - monitoring_config["last_alert_time"]).total_seconds() > 30:
            
            print(alert_msg)
            payload = json.dumps({
                "type": "alert",
                "message": alert_msg,
                "sensor": "humidity",
                "value": current_sensor_data["humidity"],
                "threshold": monitoring_config["thresholds"]["humidity_high"]
            })
            
            if is_mqtt_connected:
                mqtt_client.publish("home/esp32/alerts", payload)
            
            monitoring_config["last_alert_time"] = now
            
    # Kiểm tra ánh sáng yếu
    elif current_sensor_data.get("light", 0) < monitoring_config["thresholds"]["light_low"]:
        alert_msg = f"⚠️ CẢNH BÁO: Ánh sáng {current_sensor_data['light']} Lux quá thấp (ngưỡng: {monitoring_config['thresholds']['light_low']} Lux)!"
        
        if monitoring_config["last_alert_time"] is None or \
           (now - monitoring_config["last_alert_time"]).total_seconds() > 30:
            
            print(alert_msg)
            payload = json.dumps({
                "type": "alert",
                "message": alert_msg,
                "sensor": "light",
                "value": current_sensor_data["light"],
                "threshold": monitoring_config["thresholds"]["light_low"]
            })
            
            if is_mqtt_connected:
                mqtt_client.publish("home/esp32/alerts", payload)
            
            monitoring_config["last_alert_time"] = now

# ==========================================================
# 3. ĐỊNH NGHĨA 04 MCP TOOLS (CHUẨN ĐỀ TÀI ĐỒ ÁN IOT HUTECH - BẢN UNIFIED)
# ==========================================================

# TOOL 1: Đọc cảm biến DHT22 & BH1750
def read_sensor_data(sensor_type: str) -> str:
    """Đọc dữ liệu từ DHT22 hoặc BH1750."""
    valid_sensors = ["temperature", "humidity", "light", "all"]
    
    # Kiểm tra tham số đầu vào
    if not sensor_type or not isinstance(sensor_type, str):
        return json.dumps({
            "status": "error",
            "message": "Tham số 'sensor_type' không hợp lệ. Phải là chuỗi: temperature, humidity, light hoặc all."
        }, ensure_ascii=False)
    
    if sensor_type not in valid_sensors:
        return json.dumps({
            "status": "error",
            "message": f"Loại cảm biến '{sensor_type}' không hợp lệ. Chọn từ: {', '.join(valid_sensors)}"
        }, ensure_ascii=False)

    # Xử lý logic đọc cảm biến
    if sensor_type == "temperature":
        result = {"sensor": "DHT22", "temperature": current_sensor_data["temperature"], "unit": "°C"}
    elif sensor_type == "humidity":
        result = {"sensor": "DHT22", "humidity": current_sensor_data["humidity"], "unit": "%"}
    elif sensor_type == "light":
        result = {"sensor": "BH1750", "light": current_sensor_data["light"], "unit": "Lux"}
    else:  # all
        result = {
            "DHT22": {
                "temperature": current_sensor_data["temperature"],
                "humidity": current_sensor_data["humidity"]
            }, 
            "BH1750": {"light": current_sensor_data["light"]}
        }

    return json.dumps({
        "status": "success",
        "data": result,
        "timestamp": datetime.now().isoformat()
    }, ensure_ascii=False)

# TOOL 2: Bật/Tắt LED hoặc Relay
def control_device(device: str, action: str) -> str:
    """Điều khiển bật/tắt LED hoặc Relay qua MQTT."""
    
    # Kiểm tra tính hợp lệ của tham số (Yêu cầu đề tài số 2: có kiểm tra tham số)
    if not device or not isinstance(device, str):
        return json.dumps({
            "status": "error",
            "message": "Tham số 'device' không hợp lệ. Phải là chuỗi: led hoặc relay."
        }, ensure_ascii=False)
    
    valid_devices = ["led", "relay"]
    if device not in valid_devices:
        return json.dumps({
            "status": "error",
            "message": f"Thiết bị '{device}' không tồn tại. Chỉ hỗ trợ 'led' hoặc 'relay'."
        }, ensure_ascii=False)

    if not action or not isinstance(action, str):
        return json.dumps({
            "status": "error",
            "message": "Tham số 'action' không hợp lệ. Phải là chuỗi: turn_on, turn_off hoặc toggle."
        }, ensure_ascii=False)

    valid_actions = ["turn_on", "turn_off", "toggle"]
    if action not in valid_actions:
        return json.dumps({
            "status": "error",
            "message": f"Hành động '{action}' không hợp lệ. Chỉ chấp nhận: {', '.join(valid_actions)}"
        }, ensure_ascii=False)

    # Tính toán trạng thái mới
    if action == "toggle":
        new_state = "OFF" if device_states[device] == "ON" else "ON"
    else:
        new_state = "ON" if action == "turn_on" else "OFF"

    device_states[device] = new_state
    
    # Gửi bản tin MQTT xuống ESP32
    payload = json.dumps({"device": device, "state": new_state})
    
    if is_mqtt_connected:
        mqtt_client.publish(TOPIC_CONTROL, payload)
        print(f"🚀 [MQTT PUBLISH] Gửi lệnh tới {TOPIC_CONTROL}: {payload}")
    else:
        print(f"💡 [MÔ PHỎNG] Đã cập nhật thiết bị '{device}' sang trạng thái: {new_state}")

    return json.dumps({
        "status": "success",
        "device": device,
        "action": action,
        "previous_state": device_states[device],  # Lưu trạng thái cũ để báo cáo
        "new_state": new_state,
        "message": f"Đã {'bật' if new_state == 'ON' else 'tắt'} {device} thành công."
    }, ensure_ascii=False)

# TOOL 3: Truy vấn trạng thái thiết bị
def query_device_status(device: str) -> str:
    """Kiểm tra trạng thái hiện tại (BẬT hay TẮT) của LED hoặc Relay."""
    
    if not device or not isinstance(device, str):
        return json.dumps({
            "status": "error",
            "message": "Tham số 'device' không hợp lệ. Phải là chuỗi: led, relay hoặc all."
        }, ensure_ascii=False)

    if device == "all":
        result = {
            "status": "success",
            "devices": device_states,
            "timestamp": datetime.now().isoformat()
        }
    elif device in device_states:
        result = {
            "status": "success",
            "device": device,
            "current_state": device_states[device],
            "timestamp": datetime.now().isoformat()
        }
    else:
        return json.dumps({
            "status": "error",
            "message": f"Thiết bị '{device}' không tồn tại trong hệ thống. Chỉ hỗ trợ: led, relay."
        }, ensure_ascii=False)

    return json.dumps(result, ensure_ascii=False)

# TOOL 4: Thiết lập chế độ giám sát (MỚI - set_monitoring_mode)
def set_monitoring_mode(mode: str = None, cycle_seconds: int = None, 
                        temperature_high: float = None, humidity_low: float = None,
                        humidity_high: float = None, light_low: int = None) -> str:
    """
    Thiết lập chế độ giám sát và ngưỡng cảnh báo cho hệ thống AIoT.
    
    Tham số:
        mode (str): Chế độ giám sát - normal, fast, eco, alert
            - normal: Chu kỳ 5s, gửi đầy đủ dữ liệu
            - fast: Chu kỳ 1s, gửi nhanh hơn để phản hồi tức thì
            - eco: Chu kỳ 30s, tiết kiệm năng lượng cho thiết bị di động
            - alert: Chu kỳ 1s + chỉ gửi khi có cảnh báo ngưỡng vượt
        cycle_seconds (int): Chu kỳ gửi cảm biến (giây) - áp dụng cho mode fast/eco
        temperature_high (float): Ngưỡng nhiệt độ cao (°C) để cảnh báo, mặc định 40.0
        humidity_low (float): Ngưỡng độ ẩm thấp (%) để cảnh báo, mặc định 30.0
        humidity_high (float): Ngưỡng độ ẩm cao (%) để cảnh báo, mặc định 80.0
        light_low (int): Ngưỡng ánh sáng yếu (Lux) để cảnh báo, mặc định 100
        
    Trả về: JSON mô tả kết quả thiết lập
    """
    
    # Kiểm tra tham số mode
    if mode is not None and not isinstance(mode, str):
        return json.dumps({
            "status": "error",
            "message": "Tham số 'mode' phải là chuỗi."
        }, ensure_ascii=False)
    
    valid_modes = ["normal", "fast", "eco", "alert"]
    if mode and mode not in valid_modes:
        return json.dumps({
            "status": "error",
            "message": f"Chế độ '{mode}' không hợp lệ. Chọn từ: {', '.join(valid_modes)}"
        }, ensure_ascii=False)

    # Kiểm tra tham số chu kỳ (chỉ áp dụng cho mode fast/eco)
    if cycle_seconds is not None and not isinstance(cycle_seconds, int):
        return json.dumps({
            "status": "error",
            "message": "Tham số 'cycle_seconds' phải là số nguyên."
        }, ensure_ascii=False)

    # Kiểm tra tham số ngưỡng (phải >= 0)
    for param_name, param_value in [("temperature_high", temperature_high), 
                                     ("humidity_low", humidity_low),
                                     ("humidity_high", humidity_high),
                                     ("light_low", light_low)]:
        if param_value is not None:
            if isinstance(param_value, (int, float)):
                if param_name.startswith("humidity") or param_name == "temperature_high":
                    if param_value < 0:
                        return json.dumps({
                            "status": "error",
                            "message": f"Ngưỡng '{param_name}' không hợp lệ. Phải >= 0."
                        }, ensure_ascii=False)
                elif param_name == "light_low":
                    if param_value < 0:
                        return json.dumps({
                            "status": "error",
                            "message": f"Ngưỡng '{param_name}' không hợp lệ. Phải >= 0."
                        }, ensure_ascii=False)
            else:
                return json.dumps({
                    "status": "error",
                    "message": f"Tham số '{param_name}' phải là số (int hoặc float)."
                }, ensure_ascii=False)

    # Áp dụng cấu hình mới
    if mode is not None:
        monitoring_config["mode"] = mode
    
    if cycle_seconds is not None:
        monitoring_config["cycle_seconds"] = cycle_seconds
    
    # Cập nhật ngưỡng cảnh báo (chỉ cập nhật nếu có tham số được truyền vào)
    if temperature_high is not None:
        monitoring_config["thresholds"]["temperature_high"] = temperature_high
    if humidity_low is not None:
        monitoring_config["thresholds"]["humidity_low"] = humidity_low
    if humidity_high is not None:
        monitoring_config["thresholds"]["humidity_high"] = humidity_high
    if light_low is not None:
        monitoring_config["thresholds"]["light_low"] = light_low

    # Ghi lại cấu hình hiện tại để báo cáo
    config_summary = {
        "mode": monitoring_config["mode"],
        "cycle_seconds": monitoring_config["cycle_seconds"],
        "thresholds": monitoring_config["thresholds"].copy()
    }

    return json.dumps({
        "status": "success",
        "message": f"Đã thiết lập chế độ giám sát: {monitoring_config['mode']}",
        "config": config_summary,
        "note": "Ngưỡng cảnh báo sẽ được áp dụng ngay cho lần kiểm tra tiếp theo."
    }, ensure_ascii=False)

# ==========================================================
# 4. SCHEMA MÔ TẢ TOOLS ĐỂ GỬI CHO OLLAMA (FUNCTION CALLING - 04 TOOLS)
# ==========================================================
TOOLS_DEFINITION = [
    {
        "type": "function",
        "function": {
            "name": "read_sensor_data",
            "description": "Đọc thông số môi trường từ cảm biến DHT22 (nhiệt độ, độ ẩm) hoặc BH1750 (cường độ ánh sáng). Sử dụng khi người dùng hỏi về nhiệt độ phòng, độ ẩm, cường độ ánh sáng.",
            "parameters": {
                "type": "object",
                "properties": {
                    "sensor_type": {
                        "type": "string",
                        "enum": ["temperature", "humidity", "light", "all"],
                        "description": "Loại cảm biến muốn đọc: temperature (nhiệt độ), humidity (độ ẩm), light (ánh sáng), hoặc all (tất cả)."
                    }
                },
                "required": ["sensor_type"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "control_device",
            "description": "Điều khiển trạng thái BẬT, TẮT hoặc ĐẢO TRẠNG THÁI của LED hoặc Relay. Sử dụng khi người dùng yêu cầu bật đèn, tắt relay, hoặc đảo trạng thái thiết bị.",
            "parameters": {
                "type": "object",
                "properties": {
                    "device": {
                        "type": "string",
                        "enum": ["led", "relay"],
                        "description": "Thiết bị cần điều khiển: led (đèn LED) hoặc relay (công tắc điện)."
                    },
                    "action": {
                        "type": "string",
                        "enum": ["turn_on", "turn_off", "toggle"],
                        "description": "Hành động: turn_on (bật), turn_off (tắt), toggle (đảo trạng thái hiện tại)."
                    }
                },
                "required": ["device", "action"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "query_device_status",
            "description": "Truy vấn trạng thái hiện tại (BẬT hay TẮT) của LED hoặc Relay. Sử dụng khi người dùng hỏi xem đèn đang bật hay tắt, relay ở trạng thái nào.",
            "parameters": {
                "type": "object",
                "properties": {
                    "device": {
                        "type": "string",
                        "enum": ["led", "relay", "all"],
                        "description": "Thiết bị muốn kiểm tra: led, relay hoặc all (tất cả thiết bị)."
                    }
                },
                "required": ["device"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "set_monitoring_mode",
            "description": "Thiết lập chế độ giám sát cho hệ thống AIoT. Chế độ normal (mặc định): gửi cảm biến mỗi 5 giây. fast: gửi mỗi 1 giây để phản hồi nhanh. eco: tiết kiệm năng lượng với chu kỳ 30 giây. alert: ưu tiên cảnh báo khi vượt ngưỡng. Có thể điều chỉnh ngưỡng nhiệt độ, độ ẩm, ánh sáng.",
            "parameters": {
                "type": "object",
                "properties": {
                    "mode": {
                        "type": "string",
                        "enum": ["normal", "fast", "eco", "alert"],
                        "description": "Chế độ giám sát: normal (chu kỳ 5s), fast (1s), eco (30s), alert (ưu tiên cảnh báo)."
                    },
                    "cycle_seconds": {
                        "type": "integer",
                        "minimum": 1,
                        "maximum": 60,
                        "description": "Chu kỳ gửi cảm biến tính bằng giây. Chỉ áp dụng cho mode fast/eco."
                    },
                    "temperature_high": {
                        "type": "number",
                        "minimum": 0,
                        "description": "Ngưỡng nhiệt độ cao (°C) để cảnh báo. Mặc định: 40.0°C"
                    },
                    "humidity_low": {
                        "type": "number",
                        "minimum": 0,
                        "description": "Ngưỡng độ ẩm thấp (%) để cảnh báo. Mặc định: 30%"
                    },
                    "humidity_high": {
                        "type": "number",
                        "minimum": 0,
                        "description": "Ngưỡng độ ẩm cao (%) để cảnh báo. Mặc định: 80%"
                    },
                    "light_low": {
                        "type": "integer",
                        "minimum": 0,
                        "description": "Ngưỡng ánh sáng yếu (Lux) để cảnh báo. Mặc định: 100 Lux"
                    }
                },
                "required": []
            }
        }
    }
]

SYSTEM_PROMPT = (
    "Bạn là Trợ lý AIoT HUTECH điều khiển thiết bị thông minh trên ESP32-S3. "
    "Bạn có các công cụ (MCP Tools) để tương tác phần cứng và giám sát môi trường: "
    "1. 'read_sensor_data': đọc nhiệt độ, độ ẩm (DHT22) hoặc ánh sáng (BH1750). "
    "2. 'control_device': bật/tắt led hoặc relay. "
    "3. 'query_device_status': kiểm tra trạng thái bật/tất thiết bị. "
    "4. 'set_monitoring_mode': thiết lập chế độ giám sát và ngưỡng cảnh báo. "
    "Quy tắc bắt buộc: "
    "- Khi người dùng yêu cầu hành động phần cứng hoặc hỏi thông số, hãy gọi tool phù hợp. "
    "- Khi nhận được kết quả từ tool, hãy phản hồi ngắn gọn, tự nhiên (<25 từ) để đọc ra loa qua TTS. "
    "- Nếu người dùng muốn thay đổi chế độ giám sát (ví dụ: 'giám sát nhanh hơn', 'cảnh báo nhiệt độ cao'), gọi set_monitoring_mode."
)

# ==========================================================
# 5. HÀM XỬ LÝ RA LỆNH VỚI OLLAMA QWEN3.5
# ==========================================================
def process_user_command(user_text: str, model_name: str = OLLAMA_MODEL) -> str:
    """Gửi câu nói người dùng tới Ollama, tự động gọi Tool nếu cần và trả lời."""
    
    if not user_text or not isinstance(user_text, str):
        return json.dumps({
            "status": "error",
            "message": "Câu lệnh không hợp lệ. Vui lòng nhập văn bản tiếng Việt."
        }, ensure_ascii=False)

    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user_text}
    ]

    try:
        response = ollama.chat(
            model=model_name,
            messages=messages,
            tools=TOOLS_DEFINITION,
            think=OLLAMA_THINK,
            keep_alive=OLLAMA_KEEP_ALIVE
        )
    except Exception as e:
        return json.dumps({
            "status": "error",
            "message": f"Lỗi kết nối tới Ollama: {str(e)}"
        }, ensure_ascii=False)

    # Nếu mô hình quyết định gọi công cụ MCP
    if response.message.tool_calls:
        tool_results = []
        for tool in response.message.tool_calls:
            func_name = tool.function.name
            args = tool.function.arguments
            
            # Kiểm tra và xử lý lỗi từ arguments (có thể là dict hoặc string)
            try:
                if isinstance(args, str):
                    args = json.loads(args)
                elif not isinstance(args, dict):
                    args = {}
                
                print(f"🤖 [AI Tool Calling] Kích hoạt: {func_name}({args})")
            except Exception as e:
                print(f"⚠️ Lỗi parse arguments cho tool {func_name}: {e}")
                continue

            # Thực thi tool với kiểm tra tham số đầy đủ
            if func_name == "control_device":
                res = control_device(args.get("device"), args.get("action"))
            elif func_name == "read_sensor_data":
                res = read_sensor_data(args.get("sensor_type"))
            elif func_name == "query_device_status":
                res = query_device_status(args.get("device"))
            elif func_name == "set_monitoring_mode":
                # Xử lý các tham số có thể None hoặc không tồn tại trong dict
                mode = args.get("mode")
                cycle_seconds = args.get("cycle_seconds")
                temperature_high = args.get("temperature_high")
                humidity_low = args.get("humidity_low")
                humidity_high = args.get("humidity_high")
                light_low = args.get("light_low")
                res = set_monitoring_mode(mode, cycle_seconds, 
                                          temperature_high, humidity_low,
                                          humidity_high, light_low)
            else:
                res = json.dumps({"error": f"Unknown tool: {func_name}"})

            tool_results.append((func_name, res))

        # Gửi kết quả tool ngược lại cho AI để sinh câu phản hồi bằng giọng nói tự nhiên
        tool_messages = list(messages)
        tool_messages.append(response.message)
        
        for _, res_content in tool_results:
            tool_messages.append({
                "role": "tool",
                "content": res_content
            })

        try:
            final_response = ollama.chat(
                model=model_name,
                messages=tool_messages,
                think=OLLAMA_THINK,
                keep_alive=OLLAMA_KEEP_ALIVE
            )
            return final_response.message.content
        except Exception as e:
            # Fallback nếu không thể gửi lại cho AI
            print(f"⚠️ Lỗi khi sinh phản hồi cuối cùng: {e}")
            return "Xin lỗi, hệ thống đang xử lý yêu cầu của bạn."

    else:
        try:
            return response.message.content
        except Exception as e:
            print(f"⚠️ Lỗi nhận phản hồi từ Ollama: {e}")
            return "Tôi không thể hiểu câu lệnh đó. Bạn có thể nói lại không?"

# ==========================================================
# 6. VÒNG LẶP TEST TRỰC TIẾP TRÊN TERMINAL (VỚI 4 TOOLS)
# ==========================================================
if __name__ == "__main__":
    print("=" * 70)
    print(f"🚀 TRỢ LÝ AIoT HUTECH - MCP SERVER UNIFIED + OLLAMA {OLLAMA_MODEL}")
    print("=" * 70)
    print("Gõ câu lệnh bằng tiếng Việt để test (hoặc gõ 'exit' để thoát):")
    print("\nDanh sách các công cụ MCP:")
    print("  1. read_sensor_data: Đọc nhiệt độ, độ ẩm, ánh sáng")
    print("  2. control_device: Bật/tắt LED hoặc Relay")
    print("  3. query_device_status: Kiểm tra trạng thái thiết bị")
    print("  4. set_monitoring_mode: Thiết lập chế độ giám sát và ngưỡng cảnh báo")
    print("\nVí dụ:")
    print("  - 'Bật đèn LED lên'")
    print("  - 'Nhiệt độ phòng hiện tại bao nhiêu?'")
    print("  - 'Kiểm tra xem relay đang bật hay tắt'")
    print("  - 'Giám sát nhanh hơn với ngưỡng nhiệt độ 35°C'")
    print("-" * 70)

    # Chạy thử các câu lệnh kiểm thử tự động (bao gồm cả tool mới set_monitoring_mode)
    demo_tests = [
        "Bật đèn LED lên",
        "Nhiệt độ phòng hiện tại bao nhiêu?",
        "Kiểm tra xem đèn LED đang bật hay tắt",
        "Thiết lập chế độ giám sát alert với ngưỡng nhiệt 35°C"
    ]
    
    print("\n🔧 [KIỂM THỬ TỰ ĐỘNG] - Chạy các câu lệnh mẫu:")
    for i, test_cmd in enumerate(demo_tests, 1):
        print(f"\n[{i}] 👤 [NGƯỜI DÙNG]: {test_cmd}")
        bot_reply = process_user_command(test_cmd)
        print(f"     🗣️ [TRỢ LÝ AI]: {bot_reply[:200]}..." if len(str(bot_reply)) > 200 else f"     🗣️ [TRỢ LÝ AI]: {bot_reply}")

    print("\n" + "=" * 70)
    print("✅ HỆ THỐNG SẴN SÀNG! Bạn có thể nhập lệnh trực tiếp bên dưới:")
    print("=" * 70)

    try:
        while True:
            cmd = input("\n👤 Bạn nói: ").strip()
            
            if not cmd:
                continue
                
            # Kiểm tra lệnh thoát
            if cmd.lower() in ["exit", "quit", "thoat"]:
                print("Tạm biệt bạn!")
                break
            
            reply = process_user_command(cmd)
            print(f"🗣️ Trợ lý: {reply[:200]}..." if len(str(reply)) > 200 else f"🗣️ Trợ lý: {reply}")
            
    except (KeyboardInterrupt, EOFError):
        print("\n⏹ Đã dừng chương trình.")
