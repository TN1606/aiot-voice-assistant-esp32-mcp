#include <Arduino.h>
#include <WiFi.h>
#include <WiFiClientSecure.h>
#include <Wire.h>
#include <DHT.h>
#include <BH1750.h>
#include <PubSubClient.h>
#include <ArduinoJson.h>
#include <time.h>
#include <strings.h>

#include "config.h"

// ============================================================
// ESP32 + DHT22 + BH1750 -> MQTT (máy chủ AIoT)
//
// PIN MAP
//   DHT data : GPIO 4  (D4)
//   I2C SDA  : GPIO 15 (D15)
//   I2C SCL  : GPIO 5  (D5)
//
// Chu kỳ đọc & gửi: 5 giây (PUBLISH_INTERVAL_MS)
// Payload JSON:
//   {"device_id":"...","temperature":..,"humidity":..,"lux":..,
//    "rssi":..,"uptime_ms":..,"timestamp":"..."}
// ============================================================

#define DHT_PIN     4
#define BH1750_SDA  15
#define BH1750_SCL  5

// ---------------- Đối tượng ngoại vi ----------------
DHT dht(DHT_PIN, DHT_TYPE);
DHT dhtAlt(DHT_PIN, (DHT_TYPE == DHT22) ? DHT11 : DHT22);   // thử loại còn lại nếu đọc lỗi
BH1750 lightMeter(0x23);          // module BH1750 mặc định 0x23 (ADDR nối GND)

#if MQTT_USE_TLS
WiFiClientSecure netClient;
#else
WiFiClient netClient;
#endif
PubSubClient mqtt(netClient);

// ---------------- Trạng thái ----------------
char topicSensors[96];
char topicControl[96];
char topicStatus[96];
char topicAck[96];
char topicMode[96];

bool ledState = false;
bool relayState = false;
String currentMode = "normal";
unsigned long publishIntervalMs = PUBLISH_INTERVAL_MS;

unsigned long lastPublish = 0;
unsigned long lastMqttAttempt = 0;
unsigned long lastWifiAttempt = 0;
bool wifiStarted = false;

constexpr unsigned long WIFI_RETRY_MS = 10000UL;
constexpr unsigned long MQTT_RETRY_MS = 5000UL;

// ---------------- Tiện ích ----------------
static float round2(float value)
{
    return roundf(value * 100.0f) / 100.0f;
}

// Trả về chuỗi ISO8601 giờ địa phương, hoặc "" nếu chưa đồng bộ NTP
static String isoTimestamp()
{
    time_t now = time(nullptr);
    if (now < 1600000000)   // chưa có thời gian hợp lệ
        return String();

    struct tm tmNow;
    localtime_r(&now, &tmNow);

    char datePart[24];
    strftime(datePart, sizeof(datePart), "%Y-%m-%dT%H:%M:%S", &tmNow);

    char result[40];
    snprintf(result, sizeof(result), "%s%+03d:00", datePart, TZ_OFFSET_SEC / 3600);
    return String(result);
}

// ---------------- WiFi ----------------
static void ensureWiFi()
{
    if (WiFi.status() == WL_CONNECTED)
        return;

    if (wifiStarted && millis() - lastWifiAttempt < WIFI_RETRY_MS)
        return;
    lastWifiAttempt = millis();

    if (!wifiStarted)
    {
        WiFi.mode(WIFI_STA);
        WiFi.setSleep(false);        // giữ kết nối MQTT ổn định
        wifiStarted = true;
    }
    else
    {
        WiFi.disconnect();
    }

    Serial.printf("[WiFi] Đang kết nối tới \"%s\"...\n", WIFI_SSID);
    WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
}

// ---------------- MQTT ----------------
static void publishStatus(bool online)
{
    if (!mqtt.connected())
        return;

    JsonDocument doc;
    doc["node_id"] = DEVICE_ID;
    doc["online"] = online;
    doc["fw"] = FW_VERSION;

    if (online)
    {
        doc["ip"] = WiFi.localIP().toString();
        doc["rssi"] = WiFi.RSSI();
        doc["uptime_s"] = millis() / 1000;
        doc["mode"] = currentMode;
        doc["interval_s"] = publishIntervalMs / 1000UL;

        JsonObject devices = doc["devices"].to<JsonObject>();
        devices["led"] = ledState ? "ON" : "OFF";
        devices["relay"] = relayState ? "ON" : "OFF";
    }

    char payload[256];
    size_t len = serializeJson(doc, payload, sizeof(payload));
    if (len > 0)
        mqtt.publish(topicStatus, payload, true);
}

static void publishAck(const char *requestId, const char *device,
                       const char *state, const char *result,
                       const char *error = nullptr)
{
    if (!mqtt.connected())
        return;

    JsonDocument doc;
    doc["request_id"] = requestId;
    doc["node_id"] = DEVICE_ID;
    doc["device"] = device;
    doc["state"] = state;
    doc["result"] = result;
    doc["uptime_ms"] = millis();
    if (error != nullptr)
        doc["error"] = error;

    char payload[256];
    size_t len = serializeJson(doc, payload, sizeof(payload));
    if (len > 0)
        mqtt.publish(topicAck, payload, false);
}

static void onMqttMessage(char *topic, byte *payload, unsigned int length)
{
    if (strcmp(topic, topicMode) == 0)
    {
        JsonDocument doc;
        DeserializationError err = deserializeJson(doc, payload, length);
        if (err)
        {
            Serial.printf("[MODE] JSON khong hop le: %s\n", err.c_str());
            return;
        }
        const char *mode = doc["mode"] | "normal";
        unsigned long intervalSec = doc["interval_s"] | (PUBLISH_INTERVAL_MS / 1000UL);
        if (intervalSec < 1) intervalSec = 1;
        if (intervalSec > 3600) intervalSec = 3600;

        currentMode = String(mode);
        publishIntervalMs = intervalSec * 1000UL;
        Serial.printf("[MODE] Cap nhat che do=%s | chu ky=%lus\n", currentMode.c_str(), intervalSec);
        publishStatus(true);
        return;
    }

    if (strcmp(topic, topicControl) != 0)
        return;

    JsonDocument doc;
    DeserializationError err = deserializeJson(doc, payload, length);
    if (err)
    {
        Serial.printf("[CMD] JSON khong hop le: %s\n", err.c_str());
        publishAck("unknown", "unknown", "unknown", "error", "invalid_json");
        return;
    }

    const char *requestId = doc["request_id"] | "no-request-id";
    const char *device = doc["device"] | "";
    const char *state = doc["state"] | "";

    Serial.printf("[CMD] request=%s device=%s state=%s\n", requestId, device, state);

    if (strcasecmp(device, "led") == 0)
    {
        if (strcasecmp(state, "ON") == 0)
        {
            digitalWrite(LED_PIN, HIGH);
            ledState = true;
        }
        else if (strcasecmp(state, "OFF") == 0)
        {
            digitalWrite(LED_PIN, LOW);
            ledState = false;
        }
        else
        {
            publishAck(requestId, device, state, "error", "invalid_state");
            return;
        }

        publishAck(requestId, device, state, "ok");
        publishStatus(true);
        return;
    }

    if (strcasecmp(device, "relay") == 0)
    {
        if (strcasecmp(state, "ON") == 0)
        {
            digitalWrite(RELAY_PIN, RELAY_ACTIVE_LOW ? LOW : HIGH);
            relayState = true;
        }
        else if (strcasecmp(state, "OFF") == 0)
        {
            digitalWrite(RELAY_PIN, RELAY_ACTIVE_LOW ? HIGH : LOW);
            relayState = false;
        }
        else
        {
            publishAck(requestId, device, state, "error", "invalid_state");
            return;
        }

        publishAck(requestId, device, state, "ok");
        publishStatus(true);
        return;
    }

    publishAck(requestId, device, state, "error", "unknown_device");
}

static bool connectMQTT()
{
    if (mqtt.connected())
        return true;
    if (WiFi.status() != WL_CONNECTED)
        return false;
    if (millis() - lastMqttAttempt < MQTT_RETRY_MS)
        return false;
    lastMqttAttempt = millis();

    char clientId[48];
    snprintf(clientId, sizeof(clientId), "%s-%08X", DEVICE_ID,
             (uint32_t)ESP.getEfuseMac());

    char willPayload[128];
    snprintf(willPayload, sizeof(willPayload),
             "{\"node_id\":\"%s\",\"online\":false,\"fw\":\"%s\"}",
             DEVICE_ID, FW_VERSION);

    Serial.printf("[MQTT] Đang kết nối %s:%d (TLS=%d, clientId=%s)...\n",
                  MQTT_HOST, MQTT_PORT, MQTT_USE_TLS, clientId);

    bool ok;
    if (strlen(MQTT_USER) > 0)
        ok = mqtt.connect(clientId, MQTT_USER, MQTT_PASSWORD,
                          topicStatus, 1, true, willPayload);
    else
        ok = mqtt.connect(clientId, nullptr, nullptr,
                          topicStatus, 1, true, willPayload);

    if (ok)
    {
        Serial.println("[MQTT] Đã kết nối broker");
        mqtt.subscribe(topicControl, 1);
        mqtt.subscribe(topicMode, 1);
        Serial.printf("[MQTT] Subscribe: %s & %s\n", topicControl, topicMode);
        publishStatus(true);
    }
    else
    {
        Serial.printf("[MQTT] Kết nối thất bại, rc=%d\n", mqtt.state());
    }
    return ok;
}

// ---------------- Đọc cảm biến & publish ----------------
static void readAndPublishSensors()
{
    float temperature = dht.readTemperature();
    float humidity = dht.readHumidity();
    bool dhtOk = !isnan(temperature) && !isnan(humidity);
    bool usedAlt = false;

    if (!dhtOk)
    {
        // Thử loại DHT còn lại (DHT22 <-> DHT11)
        temperature = dhtAlt.readTemperature();
        humidity = dhtAlt.readHumidity();
        dhtOk = !isnan(temperature) && !isnan(humidity);
        usedAlt = dhtOk;
    }

    float lux = lightMeter.readLightLevel();   // < 0 nghĩa là lỗi

    bool luxOk = (lux >= 0.0f);

    // Luôn in ra Serial để kiểm thử cảm biến kể cả khi chưa có WiFi/MQTT
    const char *dhtName = usedAlt
                              ? (DHT_TYPE == DHT22 ? "DHT11" : "DHT22")
                              : (DHT_TYPE == DHT22 ? "DHT22" : "DHT11");

    if (dhtOk)
        Serial.printf("[Sensor] %s | Nhiet do: %.2f C | Do am: %.2f %%\n",
                      dhtName, temperature, humidity);
    else
        Serial.println("[DHT] Doc that bai ca 2 loai - kiem tra day DATA va pull-up 10k");

    if (luxOk)
        Serial.printf("[Sensor] Anh sang: %.2f lux\n", lux);
    else
        Serial.println("[BH1750] Doc that bai - kiem tra bus I2C (SDA=15, SCL=5)");

    if (!mqtt.connected())
    {
        Serial.println("[MQTT] Chua ket noi broker - chi doc cam bien, khong gui");
        return;
    }

    JsonDocument doc;

    doc["node_id"] = DEVICE_ID;
    doc["device_id"] = DEVICE_ID;
    doc["source"] = "esp32";

    if (dhtOk)
    {
        doc["temperature"] = round2(temperature);
        doc["humidity"] = round2(humidity);
    }
    else
    {
        doc["temperature"] = nullptr;
        doc["humidity"] = nullptr;
    }

    if (luxOk)
    {
        doc["light"] = round2(lux);
        doc["lux"] = round2(lux);
    }
    else
    {
        doc["light"] = nullptr;
        doc["lux"] = nullptr;
    }

    doc["dht_ok"] = dhtOk;
    doc["light_ok"] = luxOk;
    doc["rssi"] = WiFi.RSSI();
    doc["uptime_ms"] = millis();

    String ts = isoTimestamp();
    if (ts.length() > 0)
        doc["timestamp"] = ts;
    else
        doc["timestamp"] = nullptr;

    char payload[512];
    size_t length = serializeJson(doc, payload, sizeof(payload));
    if (length == 0)
    {
        Serial.println("[MQTT] Payload JSON vượt quá buffer");
        return;
    }

    bool ok = mqtt.publish(topicSensors, payload, false);

    Serial.printf("[MQTT] %s -> %s (%u bytes)\n",
                  topicSensors, ok ? "OK" : "FAIL", (unsigned)length);
    Serial.printf("       %s\n", payload);
}

// ---------------- I2C bit-bang để chẩn đoán ----------------
static void swRelease(uint8_t pin) { pinMode(pin, INPUT_PULLUP); }

static void swDriveLow(uint8_t pin)
{
    digitalWrite(pin, LOW);
    pinMode(pin, OUTPUT);
}

static bool swStart()
{
    swRelease(BH1750_SDA);
    swRelease(BH1750_SCL);
    delayMicroseconds(20);

    if (digitalRead(BH1750_SDA) == LOW || digitalRead(BH1750_SCL) == LOW)
        return false;                   // bus đang bị kẹt

    swDriveLow(BH1750_SDA);
    delayMicroseconds(10);
    swDriveLow(BH1750_SCL);
    delayMicroseconds(10);
    return true;
}

static void swStop()
{
    swDriveLow(BH1750_SDA);
    delayMicroseconds(10);
    swRelease(BH1750_SCL);
    delayMicroseconds(10);
    swRelease(BH1750_SDA);
    delayMicroseconds(10);
}

static bool swWriteByte(uint8_t value)
{
    for (int i = 0; i < 8; i++)
    {
        if (value & 0x80)
            swRelease(BH1750_SDA);
        else
            swDriveLow(BH1750_SDA);
        value <<= 1;

        delayMicroseconds(5);
        swRelease(BH1750_SCL);
        delayMicroseconds(10);
        swDriveLow(BH1750_SCL);
        delayMicroseconds(10);
    }

    // Nhả SDA, nhả SCL rồi đọc bit ACK
    swRelease(BH1750_SDA);
    delayMicroseconds(5);
    swRelease(BH1750_SCL);
    delayMicroseconds(10);

    bool ack = (digitalRead(BH1750_SDA) == LOW);

    swDriveLow(BH1750_SCL);
    delayMicroseconds(10);
    return ack;
}

static bool swProbe(uint8_t addr)
{
    if (!swStart())
        return false;

    bool ack = swWriteByte((uint8_t)(addr << 1));
    swStop();
    delay(2);
    return ack;
}

static void probeSoftwareI2C()
{
    Serial.printf("[I2C-SW] Quet toan bo dia chi 0x01..0x7E (SDA=%d, SCL=%d)...\n",
                  BH1750_SDA, BH1750_SCL);
    Serial.flush();

    uint8_t found = 0;

    for (uint8_t addr = 1; addr < 127; addr++)
    {
        if (swProbe(addr))
        {
            Serial.printf("[I2C-SW] Tim thay thiet bi tai 0x%02X\n", addr);
            found++;
        }
    }

    if (found == 0)
        Serial.println("[I2C-SW] Khong co thiet bi nao ACK -> module chua duoc cap nguon hoac day SDA/SCL khong thong");
    else
        Serial.printf("[I2C-SW] Tong cong %u thiet bi\n", found);
    Serial.flush();
}

static void testI2CPins()
{
    pinMode(BH1750_SDA, OUTPUT);
    digitalWrite(BH1750_SDA, LOW);
    delayMicroseconds(50);
    int sdaLow = digitalRead(BH1750_SDA);
    digitalWrite(BH1750_SDA, HIGH);
    delayMicroseconds(50);
    int sdaHigh = digitalRead(BH1750_SDA);

    pinMode(BH1750_SCL, OUTPUT);
    digitalWrite(BH1750_SCL, LOW);
    delayMicroseconds(50);
    int sclLow = digitalRead(BH1750_SCL);
    digitalWrite(BH1750_SCL, HIGH);
    delayMicroseconds(50);
    int sclHigh = digitalRead(BH1750_SCL);

    pinMode(BH1750_SDA, INPUT_PULLUP);
    pinMode(BH1750_SCL, INPUT_PULLUP);

    Serial.printf("[PIN] SDA low/high = %d/%d | SCL low/high = %d/%d (dung phai la 0/1/0/1)\n",
                  sdaLow, sdaHigh, sclLow, sclHigh);
    Serial.flush();
}

// ---------------- Quét I2C có chẩn đoán ----------------
static void scanI2C()
{
    static const uint8_t candidates[] = {0x23, 0x5C};   // BH1750: ADDR=GND -> 0x23, ADDR=VCC -> 0x5C

    for (uint8_t addr : candidates)
    {
        bool found = false;

        for (uint8_t attempt = 1; attempt <= 3 && !found; attempt++)
        {
            Serial.printf("[I2C] Thu dia chi 0x%02X (lan %u)...\n", addr, attempt);
            Serial.flush();             // in ra ngay truoc khi co the bi treo

            Wire.beginTransmission(addr);
            uint8_t err = Wire.endTransmission();

            if (err == 0)
            {
                Serial.printf("[I2C] Tim thay BH1750 tai 0x%02X\n", addr);
                found = true;
            }
            else
            {
                Serial.printf("[I2C] 0x%02X khong phan hoi (err=%u)\n", addr, err);
            }
            Serial.flush();
            delay(20);
        }
    }
}

// ------------------------------------------------------------
void setup()
{
    Serial.begin(115200);
    delay(200);

    Serial.println();
    Serial.println("==============================================");
    Serial.println(" ESP32 Env Sensor (DHT22 + BH1750) -> MQTT");
    Serial.printf(" DHT_PIN=%d  SDA=%d  SCL=%d\n", DHT_PIN, BH1750_SDA, BH1750_SCL);
    Serial.println("==============================================");

    snprintf(topicSensors, sizeof(topicSensors), "%s/sensors", MQTT_TOPIC_PREFIX);
    snprintf(topicControl, sizeof(topicControl), "%s/control", MQTT_TOPIC_PREFIX);
    snprintf(topicStatus, sizeof(topicStatus), "%s/status", MQTT_TOPIC_PREFIX);
    snprintf(topicAck, sizeof(topicAck), "%s/ack", MQTT_TOPIC_PREFIX);
    snprintf(topicMode, sizeof(topicMode), "%s/mode", MQTT_TOPIC_PREFIX);

    // Chấp hành: LED onboard + ngõ relay (nếu có)
    pinMode(LED_PIN, OUTPUT);
    pinMode(RELAY_PIN, OUTPUT);
    digitalWrite(LED_PIN, LOW);
    digitalWrite(RELAY_PIN, RELAY_ACTIVE_LOW ? HIGH : LOW);

    // DHT
    dht.begin();
    dhtAlt.begin();

    // Kiểm tra mức logic 2 chân I2C trước khi khởi tạo
    pinMode(BH1750_SDA, INPUT_PULLUP);
    pinMode(BH1750_SCL, INPUT_PULLUP);
    delay(2);
    Serial.printf("[I2C] Muc chan: SDA=%d SCL=%d (1=HIGH, 0=LOW)\n",
                  digitalRead(BH1750_SDA), digitalRead(BH1750_SCL));

    // Giải phóng bus nếu slave đang giữ SDA thấp: tạo 9 xung clock
    pinMode(BH1750_SCL, OUTPUT);
    for (int i = 0; i < 9; i++)
    {
        digitalWrite(BH1750_SCL, LOW);
        delayMicroseconds(5);
        digitalWrite(BH1750_SCL, HIGH);
        delayMicroseconds(5);
    }
    pinMode(BH1750_SCL, INPUT_PULLUP);

    // Thử I2C bằng phần mềm trước khi dùng peripheral
    testI2CPins();
    probeSoftwareI2C();

    // I2C cho BH1750
    Wire.begin(BH1750_SDA, BH1750_SCL);
    Wire.setClock(10000);               // 10 kHz: chậm nhưng chịu được dây dài/pull-up yếu
    Wire.setTimeOut(100);
    scanI2C();
    if (!lightMeter.begin(BH1750::CONTINUOUS_HIGH_RES_MODE, 0x23, &Wire))
        Serial.println("[BH1750] Khởi tạo thất bại - kiểm tra địa chỉ 0x23 và dây I2C");
    else
        Serial.println("[BH1750] Khởi tạo thành công");

    // MQTT
#if MQTT_USE_TLS
    netClient.setInsecure();   // Thay bằng CA thật khi triển khai chính thức
    Serial.println("[MQTT] TLS: bat (setInsecure cho broker cong cong)");
#else
    Serial.println("[MQTT] Ket noi LAN khong TLS (port 1883)");
#endif
    mqtt.setServer(MQTT_HOST, MQTT_PORT);
    mqtt.setCallback(onMqttMessage);
    mqtt.setKeepAlive(30);
    mqtt.setSocketTimeout(5);
    mqtt.setBufferSize(512);

    // NTP (không chặn nếu chưa có mạng)
    configTime(TZ_OFFSET_SEC, 0, NTP_SERVER_1, NTP_SERVER_2);

    Serial.printf("[MQTT] Sensors topic : %s\n", topicSensors);
    Serial.printf("[MQTT] Control topic : %s\n", topicControl);
    Serial.printf("[MQTT] Status topic  : %s\n", topicStatus);
    Serial.printf("[MQTT] ACK topic     : %s\n", topicAck);
    Serial.printf("[MQTT] Mode topic    : %s\n", topicMode);

    ensureWiFi();
}

void loop()
{
    ensureWiFi();

    if (WiFi.status() == WL_CONNECTED)
        connectMQTT();

    mqtt.loop();

    if (millis() - lastPublish >= publishIntervalMs)
    {
        lastPublish = millis();

        if (!mqtt.connected())
            connectMQTT();

        readAndPublishSensors();
    }
}
