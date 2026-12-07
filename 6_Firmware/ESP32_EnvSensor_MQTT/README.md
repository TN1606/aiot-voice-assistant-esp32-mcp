# ESP32 Env Sensor (DHT22 + BH1750) → MQTT Cloud

Firmware PlatformIO (Arduino Framework) đọc nhiệt độ/độ ẩm và cường độ ánh sáng mỗi **5 giây**, publish JSON lên **MQTT Cloud (HiveMQ, TLS 8883)**, đồng thời nhận lệnh điều khiển LED/Relay từ xa và gửi ACK.

Đây là firmware đang nạp trên **Board 2 – ESP32 DevKit V1** (ảnh `machcam2.jpg`).

## 1. Cấu trúc project

```text
ESP32_EnvSensor_MQTT/
├── platformio.ini       # board + thư viện
├── include/
│   └── config.h         # WiFi, MQTT, device id, chân, chu kỳ gửi
└── src/
    └── main.cpp         # đọc cảm biến + publish + nhận lệnh + ACK
```

## 2. Sơ đồ nối dây thực tế

| Cảm biến / thiết bị | Chân ESP32 | Ghi chú |
|---|---|---|
| DHT22 DATA | GPIO **4** | Module đã có pull-up; nếu không có thì thêm 10 kΩ lên 3.3 V |
| DHT22 VCC / GND | 3.3 V / GND | |
| BH1750 SDA | GPIO **15** | I2C, địa chỉ `0x23` (ADDR nối GND) |
| BH1750 SCL | GPIO **5** | I2C |
| BH1750 VCC / GND | 3.3 V / GND | |
| LED onboard | GPIO **2** | Active HIGH – dùng để kiểm thử điều khiển từ xa |
| Relay (nếu có) | GPIO **26** | Module kích LOW; ảnh hiện tại chưa gắn tải relay |

> Không cấp 5 V trực tiếp vào chân GPIO. Relay chỉ dùng tải DC thấp áp khi thử nghiệm.

## 3. Cấu hình trước khi nạp

Mở `include/config.h`:

```c
#define WIFI_SSID       "YOUR_WIFI_SSID"
#define WIFI_PASSWORD   "YOUR_WIFI_PASSWORD"

#define MQTT_HOST       "broker.hivemq.com"
#define MQTT_PORT       8883
#define MQTT_USE_TLS    1

#define DEVICE_ID       "esp32-node-02"
#define MQTT_TOPIC_PREFIX "hutech/aiot/23drta1"
```

Khi triển khai chính thức, thay `secureClient.setInsecure()` trong `main.cpp` bằng chứng chỉ CA của broker và bật username/password.

## 4. Build / nạp / xem log

```bash
pio run                         # build
pio run -t upload --upload-port COM6
pio device monitor --port COM6 -b 115200
```

Board dùng USB-SERIAL CH340 (COM6 trong lần kiểm thử).

## 5. Giao thức MQTT

| Topic | Hướng | Payload |
|---|---|---|
| `hutech/aiot/23drta1/sensors` | ESP32 → cloud | JSON cảm biến, 5 giây/lần |
| `hutech/aiot/23drta1/control` | Cloud → ESP32 | `{"request_id":"...","device":"led","state":"ON"}` |
| `hutech/aiot/23drta1/status` | ESP32 → cloud | JSON trạng thái, retained + LWT |
| `hutech/aiot/23drta1/ack` | ESP32 → cloud | JSON xác nhận thực thi |

### Payload cảm biến

```json
{
  "node_id": "esp32-node-02",
  "device_id": "esp32-node-02",
  "source": "esp32",
  "temperature": 25.0,
  "humidity": 69.5,
  "light": 0.0,
  "lux": 0.0,
  "dht_ok": true,
  "light_ok": true,
  "rssi": -55,
  "uptime_ms": 152340,
  "timestamp": "2026-11-13T21:15:00+07:00"
}
```

`temperature`, `humidity`, `light` là `null` nếu cảm biến đọc lỗi. `light`/`lux` có thể bằng 0 khi che tối cảm biến BH1750.

### Payload điều khiển & ACK

```json
{"request_id":"a1b2c3","device":"led","state":"ON"}
```

```json
{"request_id":"a1b2c3","node_id":"esp32-node-02","device":"led","state":"ON","result":"ok","uptime_ms":123456}
```

Thiết bị hợp lệ: `led` (GPIO 2), `relay` (GPIO 26). Trạng thái hợp lệ: `ON` / `OFF`.

## 6. Ghi chú

- Chu kỳ gửi đổi tại `PUBLISH_INTERVAL_MS` trong `config.h`.
- Firmware tự kết nối lại Wi-Fi mỗi 10 giây và MQTT mỗi 5 giây.
- LWT (Last Will) phát `{"node_id":"esp32-node-02","online":false,...}` khi mất kết nối đột ngột.
- Dashboard nhóm: `E:\DoAn_Robot_AI\IOT\5_IoT_Cloud\Cloud_Dashboard`.
