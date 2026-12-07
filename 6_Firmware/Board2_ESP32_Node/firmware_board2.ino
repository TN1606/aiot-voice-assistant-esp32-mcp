/*
 * =================================================================================
 * ĐỒ ÁN AIoT - TRƯỜNG ĐẠI HỌC CÔNG NGHỆ TP.HCM (HUTECH)
 * KHOA ROBOT VÀ TRÍ TUỆ NHÂN TẠO
 * =================================================================================
 * MÃ NGUỒN BOARD 2: THIẾT BỊ NGOẠI VI (SENSORS & ACTUATORS NODE)
 * Vi điều khiển: ESP32 (NodeMCU / DevKit V1 hoặc ESP32-S3)
 * Giao thức: Wi-Fi + MQTT (Kết nối Eclipse Mosquitto Broker trên Laptop Server)
 * 
 * THIẾT BỊ KẾT NỐI:
 * 1. Cảm biến nhiệt ẩm DHT22 (hoặc DHT11) -> GPIO 4
 * 2. Cảm biến ánh sáng BH1750 (I2C)       -> SDA: GPIO 21, SCL: GPIO 22
 * 3. Mạch đóng ngắt Relay (Quạt/Đèn 220V) -> GPIO 26
 * 4. Đèn LED báo trạng thái               -> GPIO 27
 * 
 * THƯ VIỆN CẦN CÀI ĐẶT TRONG ARDUINO IDE (Vào Library Manager tìm và cài):
 * - PubSubClient (bởi Nick O'Leary)
 * - ArduinoJson (bởi Benoit Blanchon - phiên bản v6 hoặc v7)
 * - DHT sensor library (bởi Adafruit)
 * - Adafruit Unified Sensor
 * - BH1750 (bởi Christopher Laws)
 * =================================================================================
 */

#include <WiFi.h>
#include <PubSubClient.h>
#include <Wire.h>
#include <DHT.h>
#include <BH1750.h>
#include <ArduinoJson.h>

// ==========================================================
// 1. CẤU HÌNH THÔNG SỐ MẠNG & MQTT BROKER
// ==========================================================
// Điền tên Wi-Fi và Mật khẩu của bạn (hoặc Wi-Fi phát từ điện thoại / Laptop)
const char* WIFI_SSID     = "YOUR_WIFI_NAME";
const char* WIFI_PASSWORD = "YOUR_WIFI_PASSWORD";

// Địa chỉ IP của máy tính chạy server (Gõ 'ipconfig' trên cmd máy tính để xem IPv4)
// Ví dụ: "192.168.1.15" hoặc "172.20.10.2"
const char* MQTT_SERVER   = "192.168.1.15"; 
const int   MQTT_PORT     = 1883;

// Các Topic MQTT đồng bộ với Brain MCP & Web Dashboard
const char* TOPIC_CONTROL = "home/esp32/control"; // Nhận lệnh từ AI / Web
const char* TOPIC_SENSORS = "home/esp32/sensors"; // Bắn dữ liệu cảm biến lên Web / AI

// ==========================================================
// 2. ĐỊNH NGHĨA CHÂN NGOẠI VI (PIN DEFINITIONS)
// ==========================================================
#define DHTPIN        4        // Chân Data của DHT22
#define DHTTYPE       DHT22    // Đổi thành DHT11 nếu bạn dùng module xanh DHT11

#define I2C_SDA       21       // Chân SDA của BH1750
#define I2C_SCL       22       // Chân SCL của BH1750

#define RELAY_PIN     26       // Chân IN của Relay
#define LED_PIN       27       // Chân dương Anode của LED (+ trở 220 Ohm)

// Lưu ý về mức kích của Relay:
// Hầu hết module Relay trên thị trường là kích mức THẤP (Active LOW): LOW = Bật, HIGH = Tắt
// Nếu module của bạn là Active HIGH thì đổi ngược lại: HIGH = Bật, LOW = Tắt.
#define RELAY_ON      LOW
#define RELAY_OFF     HIGH

// ==========================================================
// 3. KHỞI TẠO ĐỐI TƯỢNG NGOẠI VI & BIẾN TOÀN CỤC
// ==========================================================
DHT dht(DHTPIN, DHTTYPE);
BH1750 lightMeter;
WiFiClient espClient;
PubSubClient mqttClient(espClient);

unsigned long lastSensorPublish = 0;
const unsigned long SENSOR_INTERVAL = 2500; // Đọc và gửi dữ liệu cảm biến mỗi 2.5 giây

bool currentLedState = false;
bool currentRelayState = false;

// ==========================================================
// 4. HÀM KẾT NỐI WI-FI
// ==========================================================
void setup_wifi() {
    delay(10);
    Serial.println();
    Serial.print("📡 Đang kết nối tới Wi-Fi: ");
    Serial.println(WIFI_SSID);

    WiFi.mode(WIFI_STA);
    WiFi.begin(WIFI_SSID, WIFI_PASSWORD);

    int attempts = 0;
    while (WiFi.status() != WL_CONNECTED) {
        delay(500);
        Serial.print(".");
        attempts++;
        if (attempts > 40) { // Chờ tối đa 20s
            Serial.println("\n❌ Không kết nối được Wi-Fi, đang khởi động lại...");
            ESP.restart();
        }
    }

    Serial.println("");
    Serial.println("✅ Wi-Fi đã kết nối thành công!");
    Serial.print("📍 Địa chỉ IP của Board 2: ");
    Serial.println(WiFi.localIP());
}

// ==========================================================
// 5. HÀM XỬ LÝ KHI NHẬN ĐƯỢC LỆNH TỪ MQTT BROKER
// ==========================================================
void mqtt_callback(char* topic, byte* payload, unsigned int length) {
    Serial.print("\n📥 [MQTT Lệnh mới từ topic ");
    Serial.print(topic);
    Serial.print("]: ");

    // Chuyển payload thành chuỗi String
    String message = "";
    for (int i = 0; i < length; i++) {
        message += (char)payload[i];
    }
    Serial.println(message);

    // Giải mã JSON lệnh từ Brain MCP / Web App
    // Định dạng mong đợi: {"device": "led", "state": "ON"} hoặc {"device": "relay", "state": "OFF"}
    StaticJsonDocument<256> doc;
    DeserializationError error = deserializeJson(doc, message);

    if (error) {
        Serial.print("⚠️ Lỗi giải mã JSON: ");
        Serial.println(error.f_str());
        return;
    }

    const char* device = doc["device"];
    const char* state  = doc["state"];

    if (device && state) {
        String devStr = String(device);
        String stateStr = String(state);

        // 1. ĐIỀU KHIỂN ĐÈN LED
        if (devStr.equalsIgnoreCase("led")) {
            if (stateStr.equalsIgnoreCase("ON")) {
                digitalWrite(LED_PIN, HIGH);
                currentLedState = true;
                Serial.println("💡 [THỰC THI]: BẬT Đèn LED thành công!");
            } else {
                digitalWrite(LED_PIN, LOW);
                currentLedState = false;
                Serial.println("💡 [THỰC THI]: TẮT Đèn LED thành công!");
            }
        }
        // 2. ĐIỀU KHIỂN RELAY (QUẠT / THIẾT BỊ ĐIỆN)
        else if (devStr.equalsIgnoreCase("relay")) {
            if (stateStr.equalsIgnoreCase("ON")) {
                digitalWrite(RELAY_PIN, RELAY_ON);
                currentRelayState = true;
                Serial.println("⚡ [THỰC THI]: ĐÓNG Relay (BẬT Thiết bị) thành công!");
            } else {
                digitalWrite(RELAY_PIN, RELAY_OFF);
                currentRelayState = false;
                Serial.println("⚡ [THỰC THI]: NGẮT Relay (TẮT Thiết bị) thành công!");
            }
        }
    }
}

// ==========================================================
// 6. HÀM DUY TRÌ & KẾT NỐI LẠI MQTT (RECONNECT)
// ==========================================================
void reconnect_mqtt() {
    while (!mqttClient.connected()) {
        Serial.print("🔌 Đang kết nối tới Mosquitto MQTT Broker (");
        Serial.print(MQTT_SERVER);
        Serial.print(")... ");

        // Client ID ngẫu nhiên để không bị trùng lặp
        String clientId = "ESP32_Board2_DeviceNode_";
        clientId += String(random(0xffff), HEX);

        if (mqttClient.connect(clientId.c_str())) {
            Serial.println("✅ THÀNH CÔNG!");
            // Đăng ký nhận lệnh từ MCP Server và Web Dashboard
            mqttClient.subscribe(TOPIC_CONTROL);
            Serial.print("📡 Đã subscribe topic: ");
            Serial.println(TOPIC_CONTROL);
        } else {
            Serial.print("❌ Thất bại, mã rc=");
            Serial.print(mqttClient.state());
            Serial.println(" (Thử lại sau 3 giây...)");
            delay(3000);
        }
    }
}

// ==========================================================
// 7. SETUP BAN ĐẦU
// ==========================================================
void setup() {
    Serial.begin(115200);
    delay(500);
    Serial.println("\n========================================================");
    Serial.println("🚀 KHỞI ĐỘNG BOARD 2 - SENSORS & ACTUATORS NODE (HUTECH)");
    Serial.println("========================================================");

    // Cấu hình GPIO Output
    pinMode(LED_PIN, OUTPUT);
    pinMode(RELAY_PIN, OUTPUT);
    digitalWrite(LED_PIN, LOW);           // Mặc định LED tắt
    digitalWrite(RELAY_PIN, RELAY_OFF);   // Mặc định Relay ngắt

    // Khởi động cảm biến DHT22
    dht.begin();
    Serial.println("🌡️ Đã khởi tạo cảm biến DHT22 (Nhiệt ẩm).");

    // Khởi động giao tiếp I2C cho BH1750
    Wire.begin(I2C_SDA, I2C_SCL);
    if (lightMeter.begin(BH1750::CONTINUOUS_HIGH_RES_MODE)) {
        Serial.println("☀️ Đã khởi tạo cảm biến BH1750 (Ánh sáng).");
    } else {
        Serial.println("⚠️ Cảnh báo: Không tìm thấy BH1750, vui lòng kiểm tra dây SDA/SCL!");
    }

    // Kết nối Wi-Fi & MQTT
    setup_wifi();
    mqttClient.setServer(MQTT_SERVER, MQTT_PORT);
    mqttClient.setCallback(mqtt_callback);
}

// ==========================================================
// 8. VÒNG LẶP CHÍNH (LOOP)
// ==========================================================
void loop() {
    // Duy trì kết nối Wi-Fi & MQTT
    if (WiFi.status() != WL_CONNECTED) {
        setup_wifi();
    }
    if (!mqttClient.connected()) {
        reconnect_mqtt();
    }
    mqttClient.loop();

    // Định kỳ đọc cảm biến và gửi lên Mosquitto MQTT Broker
    unsigned long now = millis();
    if (now - lastSensorPublish >= SENSOR_INTERVAL) {
        lastSensorPublish = now;

        // Đọc nhiệt độ và độ ẩm từ DHT22
        float temp = dht.readTemperature();
        float hum  = dht.readHumidity();

        // Đọc cường độ ánh sáng từ BH1750 (Lux)
        float lux = 0.0;
        lux = lightMeter.readLightLevel();

        // Kiểm tra lỗi đọc cảm biến (nếu chưa cắm DHT22 thật)
        if (isnan(temp) || isnan(hum)) {
            Serial.println("⚠️ Lỗi đọc DHT22 (Chưa cắm cảm biến hoặc lỏng chân data)!");
            // Tạo giá trị giả lập nhẹ để test nếu chưa kịp cắm cảm biến
            temp = 29.2;
            hum  = 65.5;
        }

        if (lux < 0) {
            lux = 300.0;
        }

        // Đóng gói JSON chuẩn cho Brain MCP & Web Dashboard
        // Chuẩn format: {"temperature": 29.5, "humidity": 68.0, "light": 350}
        StaticJsonDocument<256> doc;
        doc["temperature"] = round(temp * 10.0) / 10.0;
        doc["humidity"]    = round(hum * 10.0) / 10.0;
        doc["light"]       = (int)lux;

        char jsonBuffer[256];
        serializeJson(doc, jsonBuffer);

        // Bắn dữ liệu lên Topic MQTT
        mqttClient.publish(TOPIC_SENSORS, jsonBuffer);
        Serial.print("📤 [PUBLISH SENSORS] ");
        Serial.println(jsonBuffer);
    }
}
