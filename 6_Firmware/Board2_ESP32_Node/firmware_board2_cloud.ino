/*
 * =====================================================================================
 *  ĐỒ ÁN AIoT - TRƯỜNG KỸ THUẬT HUTECH
 *  BOARD 2 - NÚT CẢM BIẾN & CHẤP HÀNH (ESP32 DevKit V1)
 *  Tuần 5: Kết nối IoT hai chiều qua Wi-Fi/MQTT Cloud
 * =====================================================================================
 *  Chức năng:
 *   1. Đọc DHT22 (nhiệt độ, độ ẩm) và BH1750 (độ rọi ánh sáng).
 *   2. Publish dữ liệu cảm biến lên MQTT Cloud (HiveMQ public broker, TLS 8883).
 *   3. Subscribe topic điều khiển để nhận lệnh bật/tắt LED và Relay từ xa.
 *   4. Publish bản tin ACK xác nhận đã thực thi lệnh.
 *   5. Tự động kết nối lại Wi-Fi/MQTT; phát LWT "offline" khi mất kết nối.
 *
 *  Phần cứng thực tế (theo ảnh Mach2.jpg):
 *   - ESP32 DevKit V1 (ESP32-WROOM-32)
 *   - DHT22  -> GPIO 4  (kèm điện trở kéo 10k lên 3.3V nếu module chưa có)
 *   - BH1750 -> SDA GPIO 21, SCL GPIO 22 (I2C, địa chỉ 0x23)
 *   - LED    -> GPIO 27 (qua trở 330Ω)
 *   - Relay  -> GPIO 26 (module relay kích mức THẤP)
 *
 *  Thư viện Arduino (Library Manager):
 *   - PubSubClient (Nick O'Leary)
 *   - ArduinoJson (Benoit Blanchon) - v7
 *   - DHT sensor library + Adafruit Unified Sensor
 *   - BH1750 (Christopher Laws)
 *
 *  LƯU Ý BẢO MẬT: sketch dùng setInsecure() cho broker công cộng để thuận tiện
 *  thử nghiệm. Khi triển khai thật, thay bằng chứng chỉ CA của broker và bật
 *  username/password (xem README).
 * =====================================================================================
 */

#include <WiFi.h>
#include <WiFiClientSecure.h>
#include <PubSubClient.h>
#include <ArduinoJson.h>
#include <Wire.h>
#include <DHT.h>
#include <BH1750.h>

// =====================================================================================
// 1. CẤU HÌNH MẠNG - CHỈNH 3 GIÁ TRỊ DƯỚI ĐÂY TRƯỚC KHI NẠP
// =====================================================================================
const char* WIFI_SSID     = "YOUR_WIFI_SSID";
const char* WIFI_PASSWORD = "YOUR_WIFI_PASSWORD";

// Broker đám mây công cộng HiveMQ (không cần tài khoản).
// Có thể đổi sang broker riêng / Adafruit IO; xem bảng cấu hình trong README.
const char* MQTT_HOST = "broker.hivemq.com";
const uint16_t MQTT_PORT = 8883;
const bool MQTT_USE_TLS = true;

// Tiền tố topic dùng riêng cho nhóm, tránh trùng với người khác trên broker công cộng.
const char* TOPIC_PREFIX = "hutech/aiot/23drta1";

// =====================================================================================
// 2. ĐỊNH DANH THIẾT BỊ & CHÂN NGOẠI VI
// =====================================================================================
const char* NODE_ID    = "esp32-node-02";
const char* FW_VERSION = "1.0.0-week5";

#define DHTPIN        4
#define DHTTYPE       DHT22
#define I2C_SDA       21
#define I2C_SCL       22
#define RELAY_PIN     26
#define LED_PIN       27

// Module relay thông dụng kích mức THẤP. Nếu module kích mức CAO, đảo 2 macro này.
#define RELAY_ON      LOW
#define RELAY_OFF     HIGH

// =====================================================================================
// 3. CHU KỲ THỜI GIAN
// =====================================================================================
const unsigned long SENSOR_INTERVAL_MS   = 5000;   // 5 giây / bản tin cảm biến
const unsigned long STATUS_INTERVAL_MS   = 30000;  // 30 giây / bản tin trạng thái
const unsigned long WIFI_RETRY_MS        = 10000;
const unsigned long MQTT_RETRY_MS        = 5000;

// =====================================================================================
// 4. ĐỐI TƯỢNG TOÀN CỤC
// =====================================================================================
DHT dht(DHTPIN, DHTTYPE);
BH1750 lightMeter;

WiFiClientSecure secureClient;
PubSubClient mqttClient(secureClient);

char topicSensors[96];
char topicControl[96];
char topicStatus[96];
char topicAck[96];

bool ledState = false;
bool relayState = false;
bool lightSensorReady = false;

float lastTemperature = NAN;
float lastHumidity = NAN;
float lastLight = NAN;
bool dhtOk = false;
bool lightOk = false;

unsigned long lastSensorPublish = 0;
unsigned long lastStatusPublish = 0;
unsigned long lastWifiAttempt = 0;
unsigned long lastMqttAttempt = 0;

// =====================================================================================
// 5. TIỆN ÍCH
// =====================================================================================
void buildTopics() {
  snprintf(topicSensors, sizeof(topicSensors), "%s/sensors", TOPIC_PREFIX);
  snprintf(topicControl, sizeof(topicControl), "%s/control", TOPIC_PREFIX);
  snprintf(topicStatus,  sizeof(topicStatus),  "%s/status",  TOPIC_PREFIX);
  snprintf(topicAck,     sizeof(topicAck),     "%s/ack",     TOPIC_PREFIX);
}

void publishJson(const char* topic, JsonDocument& doc, bool retained = false) {
  char buffer[512];
  size_t len = serializeJson(doc, buffer, sizeof(buffer));
  if (len == 0) {
    Serial.println("[MQTT] Loi serialize JSON");
    return;
  }
  bool ok = mqttClient.publish(topic, buffer, retained);
  Serial.printf("[MQTT] %s %s -> %s\n", ok ? "PUB" : "LOI", topic, buffer);
}

void publishStatus(bool online) {
  JsonDocument doc;
  doc["node_id"]  = NODE_ID;
  doc["online"]   = online;
  doc["fw"]       = FW_VERSION;
  doc["uptime_s"] = millis() / 1000;

  if (online) {
    doc["ip"]   = WiFi.localIP().toString();
    doc["rssi"] = WiFi.RSSI();
    JsonObject devices = doc["devices"].to<JsonObject>();
    devices["led"]   = ledState ? "ON" : "OFF";
    devices["relay"] = relayState ? "ON" : "OFF";
  }

  publishJson(topicStatus, doc, true);  // Retained: dashboard mới mở vẫn thấy trạng thái
}

void publishAck(const char* requestId, const char* device, const char* state,
                const char* result, const char* error = nullptr) {
  JsonDocument doc;
  doc["request_id"] = requestId;
  doc["node_id"]    = NODE_ID;
  doc["device"]     = device;
  doc["state"]      = state;
  doc["result"]     = result;
  doc["uptime_ms"]  = millis();
  if (error != nullptr) {
    doc["error"] = error;
  }
  publishJson(topicAck, doc, false);
}

// =====================================================================================
// 6. XỬ LÝ LỆNH ĐIỀU KHIỂN TỪ CLOUD
// =====================================================================================
void onMqttMessage(char* topic, byte* payload, unsigned int length) {
  if (strcmp(topic, topicControl) != 0) {
    return;
  }

  JsonDocument doc;
  DeserializationError error = deserializeJson(doc, payload, length);
  if (error) {
    Serial.printf("[CMD] JSON khong hop le: %s\n", error.c_str());
    publishAck("unknown", "unknown", "unknown", "error", "invalid_json");
    return;
  }

  const char* requestId = doc["request_id"] | "";
  const char* device    = doc["device"] | "";
  const char* state     = doc["state"] | "";

  if (requestId[0] == '\0') {
    requestId = "no-request-id";
  }

  Serial.printf("[CMD] request=%s device=%s state=%s\n", requestId, device, state);

  // ----- LED -----
  if (strcasecmp(device, "led") == 0) {
    if (strcasecmp(state, "ON") == 0) {
      digitalWrite(LED_PIN, HIGH);
      ledState = true;
    } else if (strcasecmp(state, "OFF") == 0) {
      digitalWrite(LED_PIN, LOW);
      ledState = false;
    } else {
      publishAck(requestId, device, state, "error", "invalid_state");
      return;
    }
    publishAck(requestId, device, state, "ok");
    publishStatus(true);
    return;
  }

  // ----- RELAY -----
  if (strcasecmp(device, "relay") == 0) {
    if (strcasecmp(state, "ON") == 0) {
      digitalWrite(RELAY_PIN, RELAY_ON);
      relayState = true;
    } else if (strcasecmp(state, "OFF") == 0) {
      digitalWrite(RELAY_PIN, RELAY_OFF);
      relayState = false;
    } else {
      publishAck(requestId, device, state, "error", "invalid_state");
      return;
    }
    publishAck(requestId, device, state, "ok");
    publishStatus(true);
    return;
  }

  publishAck(requestId, device, state, "error", "unknown_device");
}

// =====================================================================================
// 7. KẾT NỐI WI-FI & MQTT KHÔNG CHẶN
// =====================================================================================
void ensureWifi() {
  if (WiFi.status() == WL_CONNECTED) {
    return;
  }

  unsigned long now = millis();
  if (now - lastWifiAttempt < WIFI_RETRY_MS) {
    return;
  }
  lastWifiAttempt = now;

  Serial.printf("[WiFi] Dang ket noi lai toi %s...\n", WIFI_SSID);
  WiFi.disconnect();
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
}

void ensureMqtt() {
  if (WiFi.status() != WL_CONNECTED) {
    return;
  }
  if (mqttClient.connected()) {
    return;
  }

  unsigned long now = millis();
  if (now - lastMqttAttempt < MQTT_RETRY_MS) {
    return;
  }
  lastMqttAttempt = now;

  String clientId = String("hutech-") + NODE_ID + "-" + String((uint32_t)ESP.getEfuseMac(), HEX);
  char willPayload[96];
  snprintf(willPayload, sizeof(willPayload),
           "{\"node_id\":\"%s\",\"online\":false,\"fw\":\"%s\"}", NODE_ID, FW_VERSION);

  Serial.printf("[MQTT] Dang ket noi %s:%u ...\n", MQTT_HOST, MQTT_PORT);

  bool ok;
  if (MQTT_USE_TLS) {
    secureClient.setInsecure();  // Thay bằng CA thật khi triển khai chính thức
    ok = mqttClient.connect(clientId.c_str(), topicStatus, 0, true, willPayload);
  } else {
    ok = mqttClient.connect(clientId.c_str(), topicStatus, 0, true, willPayload);
  }

  if (ok) {
    Serial.println("[MQTT] Ket noi THANH CONG");
    mqttClient.subscribe(topicControl, 1);
    Serial.printf("[MQTT] Subscribe: %s\n", topicControl);
    publishStatus(true);
  } else {
    Serial.printf("[MQTT] That bai, state=%d. Thu lai sau %lu ms\n",
                  mqttClient.state(), MQTT_RETRY_MS);
  }
}

// =====================================================================================
// 8. ĐỌC & PUBLISH DỮ LIỆU CẢM BIẾN
// =====================================================================================
void publishSensors() {
  float temperature = dht.readTemperature();
  float humidity    = dht.readHumidity();
  float light       = lightMeter.readLightLevel();

  dhtOk = !isnan(temperature) && !isnan(humidity);
  lightOk = lightSensorReady && light >= 0;

  if (dhtOk) {
    lastTemperature = temperature;
    lastHumidity = humidity;
  }
  if (lightOk) {
    lastLight = light;
  }

  if (!dhtOk) {
    Serial.println("[SENSOR] Khong doc duoc DHT22, dung gia tri hop le gan nhat");
  }
  if (!lightOk) {
    Serial.println("[SENSOR] Khong doc duoc BH1750, dung gia tri hop le gan nhat");
  }
  if (!dhtOk && isnan(lastTemperature) && isnan(lastLight)) {
    return;  // Chưa từng đọc được cảm biến nào
  }

  JsonDocument doc;
  doc["node_id"]     = NODE_ID;
  doc["source"]      = "esp32";
  doc["temperature"] = dhtOk ? round(temperature * 10.0) / 10.0 : lastTemperature;
  doc["humidity"]    = dhtOk ? round(humidity * 10.0) / 10.0 : lastHumidity;
  doc["light"]       = lightOk ? round(light) : lastLight;
  doc["dht_ok"]      = dhtOk;
  doc["light_ok"]    = lightOk;
  doc["rssi"]        = WiFi.RSSI();
  doc["uptime_s"]    = millis() / 1000;

  publishJson(topicSensors, doc, false);
}

// =====================================================================================
// 9. SETUP & LOOP
// =====================================================================================
void setup() {
  Serial.begin(115200);
  delay(300);

  Serial.println("\n=====================================================");
  Serial.println("  BOARD 2 - IOT SENSOR NODE (HUTECH AIoT - WEEK 5)");
  Serial.println("=====================================================");

  pinMode(LED_PIN, OUTPUT);
  pinMode(RELAY_PIN, OUTPUT);
  digitalWrite(LED_PIN, LOW);
  digitalWrite(RELAY_PIN, RELAY_OFF);

  dht.begin();
  Wire.begin(I2C_SDA, I2C_SCL);
  lightSensorReady = lightMeter.begin(BH1750::CONTINUOUS_HIGH_RES_MODE);
  Serial.printf("[SENSOR] BH1750: %s\n", lightSensorReady ? "OK" : "KHONG TIM THAY");

  buildTopics();
  Serial.printf("[MQTT] Topics:\n  %s\n  %s\n  %s\n  %s\n",
                topicSensors, topicControl, topicStatus, topicAck);

  WiFi.mode(WIFI_STA);
  WiFi.setAutoReconnect(true);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  lastWifiAttempt = millis();

  mqttClient.setServer(MQTT_HOST, MQTT_PORT);
  mqttClient.setCallback(onMqttMessage);
  mqttClient.setKeepAlive(30);
  mqttClient.setSocketTimeout(3);
  mqttClient.setBufferSize(512);
}

void loop() {
  ensureWifi();
  ensureMqtt();
  if (mqttClient.connected()) {
    mqttClient.loop();
  }

  unsigned long now = millis();

  if (mqttClient.connected() && now - lastSensorPublish >= SENSOR_INTERVAL_MS) {
    lastSensorPublish = now;
    publishSensors();
  }

  if (mqttClient.connected() && now - lastStatusPublish >= STATUS_INTERVAL_MS) {
    lastStatusPublish = now;
    publishStatus(true);
  }

  delay(10);
}
