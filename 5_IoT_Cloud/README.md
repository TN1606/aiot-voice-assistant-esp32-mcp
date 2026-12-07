# 5_IoT_Cloud — Kết nối IoT Cloud & Dashboard (Tuần 5)

Phân hệ này gồm Cloud Gateway, Web Dashboard và các công cụ kiểm thử cho đồ án AIoT.

## 1. Thành phần

```text
5_IoT_Cloud/
├── Cloud_Dashboard/
│   ├── app.py                 # FastAPI + paho-mqtt + SQLite + WebSocket
│   ├── static/index.html      # giao diện dashboard
│   ├── static/style.css
│   ├── static/app.js          # REST + WebSocket + Chart.js
│   ├── static/vendor/chart.umd.min.js
│   └── data/telemetry.db      # SQLite (tự tạo)
├── serial_bridge.py           # cầu nối tạm: USB serial -> MQTT Cloud
└── simulate_node.py           # bộ mô phỏng (chỉ dùng khi chưa có board)
```

## 2. Chạy dashboard

```powershell
cd E:\DoAn_Robot_AI\IOT\5_IoT_Cloud\Cloud_Dashboard
py -m uvicorn app:app --host 0.0.0.0 --port 8000
```

Mở `http://localhost:8000` hoặc `http://<IP-laptop>:8000`.

Mặc định gateway kết nối:

- Broker: `broker.hivemq.com:8883` (TLS)
- Topic prefix: `hutech/aiot/23drta1`
  - `.../sensors` — ESP32 publish
  - `.../control` — gateway publish
  - `.../status` — retained + LWT
  - `.../ack` — ESP32 xác nhận

Có thể ghi đè bằng biến môi trường:

```powershell
$env:MQTT_HOST="broker.hivemq.com"
$env:MQTT_PORT="8883"
$env:MQTT_TLS="1"
$env:TOPIC_PREFIX="hutech/aiot/23drta1"
$env:PORT="8000"
```

## 3. Nguồn dữ liệu trên dashboard

| Badge | Ý nghĩa | Điều khiển |
|---|---|---|
| `ESP32 THẬT` | Firmware Wi-Fi trên Board 2 đang publish MQTT | Bật |
| `ESP32 • USB SERIAL` | Cảm biến thật đọc qua USB, cầu nối trên laptop publish cloud | Khoá |
| `DỮ LIỆU MÔ PHỎNG` | `simulate_node.py` | Khoá |

Chỉ nguồn `esp32` mới bật công tắc, nhằm tránh gửi lệnh đến thiết bị không tồn tại và tránh hiển thị trạng thái ảo.

## 4. Kiểm thử khi chưa nạp được firmware Wi-Fi

```powershell
# Đọc cảm biến thật từ Board 2 qua COM6
py -u E:\DoAn_Robot_AI\IOT\5_IoT_Cloud\serial_bridge.py
```

Script đọc các dòng serial:

```text
[Sensor] DHT22 | Nhiet do: 25.50 C | Do am: 71.80 %
[Sensor] Anh sang: 0.00 lux
```

rồi publish JSON với `source = "esp32-serial"` lên topic `.../sensors`.

Nếu chưa cắm board, có thể chạy bộ mô phỏng:

```powershell
py -u E:\DoAn_Robot_AI\IOT\5_IoT_Cloud\simulate_node.py --interval 3
```

## 5. API

| Endpoint | Mô tả |
|---|---|
| `GET /api/state` | Trạng thái mới nhất + lịch sử + log |
| `GET /api/history?limit=100` | Lịch sử telemetry |
| `POST /api/control` | `{"device":"led","state":"ON"}` |
| `GET /api/export.csv` | Xuất CSV |
| `GET /api/health` | Kiểm tra broker/DB |
| `WS /ws` | Kênh realtime cho dashboard |

## 6. Ghi chú

- Broker công cộng chỉ dùng cho demo; triển khai thật cần broker riêng, TLS CA, username/password.
- Dữ liệu lịch sử nằm trong `Cloud_Dashboard/data/telemetry.db`.
- Dashboard có nút CSV để xuất toàn bộ telemetry.
