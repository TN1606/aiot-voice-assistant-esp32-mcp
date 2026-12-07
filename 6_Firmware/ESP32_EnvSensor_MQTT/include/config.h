#pragma once

// ============================================================
// CẤU HÌNH - SỬA CÁC GIÁ TRỊ DƯỚI ĐÂY TRƯỚC KHI NẠP FIRMWARE
// ============================================================

// ---------------- WiFi ----------------
#define WIFI_SSID       "YOUR_WIFI_SSID"
#define WIFI_PASSWORD   "YOUR_WIFI_PASSWORD"

// ---------------- MQTT broker (Máy chủ AIoT độc lập trên LAN) ----------------
#define MQTT_HOST       "172.20.10.2"     // IP Laptop trên Mobile Hotspot Tn
#define MQTT_PORT       1883
#define MQTT_USE_TLS    0                 // 1 = TLS (cổng 8883), 0 = MQTT thường (1883 LAN)
#define MQTT_USER       ""                // để trống nếu broker không yêu cầu
#define MQTT_PASSWORD   ""

// ---------------- Định danh thiết bị / topic ----------------
#define DEVICE_ID       "esp32-node-02"
#define MQTT_TOPIC_PREFIX "hutech/aiot/23drta1"
#define FW_VERSION      "2.0.0-local-aiot"

// Topic publish:   <prefix>/sensors
// Topic điều khiển: <prefix>/control
// Topic trạng thái: <prefix>/status  (JSON, retained + LWT)
// Topic ACK:        <prefix>/ack

// ---------------- Cảm biến ----------------
#define DHT_TYPE        DHT22             // DHT22 (AM2302) hoặc DHT11
#define PUBLISH_INTERVAL_MS 5000UL        // 5 giây

// ---------------- Chấp hành ----------------
#define LED_PIN         2                 // LED onboard ESP32 DevKit (active HIGH)
#define RELAY_PIN       26                // Ngõ ra relay (nếu có); module kích LOW
#define RELAY_ACTIVE_LOW 1

// ---------------- Thời gian (NTP) ----------------
#define TZ_OFFSET_SEC   (7 * 3600)        // GMT+7
#define NTP_SERVER_1    "pool.ntp.org"
#define NTP_SERVER_2    "time.google.com"
