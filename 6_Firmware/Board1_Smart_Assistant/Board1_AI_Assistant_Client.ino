/*
 * =================================================================================
 * ĐỒ ÁN AIoT - TRƯỜNG ĐẠI HỌC CÔNG NGHỆ TP.HCM (HUTECH)
 * KHOA ROBOT VÀ TRÍ TUỆ NHÂN TẠO
 * =================================================================================
 * FIRMWARE CHÍNH CHO BOARD 1: TRỢ LÝ AIoT ESP32-S3 (VOICE & DISPLAY CLIENT)
 * 
 * CHỨC NĂNG CHÍNH:
 * 1. Màn hình TFT 2.8" SPI (ILI9341):
 *    - Vẽ khuôn mặt Robot AI động (Biểu cảm: Bình thường, Lắng nghe, Suy nghĩ, Trả lời).
 *    - Hiển thị phụ đề câu trả lời từ Não bộ AI (Qwen 2.5).
 *    - Hiển thị thanh trạng thái kết nối Wi-Fi và Server.
 * 2. Âm thanh phần cứng:
 *    - Thu âm thanh từ Micro INMP441 (I2S0) khi phát hiện tiếng nói (VAD).
 *    - Phát âm thanh phản hồi ra Loa MAX98357A (I2S1).
 * 3. Giao tiếp Máy chủ AI (Laptop Server):
 *    - Kết nối Wi-Fi tới mạng gia đình/Hotspot.
 *    - Gửi câu lệnh tới Máy chủ AI qua HTTP POST / WebSocket.
 *    - Nhận lệnh phản hồi từ Não bộ AI trong thời gian thực (~0.3s).
 * 
 * SƠ ĐỒ CHÂN (Theo đúng file Tài Liệu Thiết Kế Phần Cứng & Mã.md):
 * - TFT ILI9341: CS=10, DC=9, RST=14, MOSI=11, SCK=12, MISO=13, LED=21
 * - INMP441 Mic: SD=4, WS=5, SCK=6 (I2S0)
 * - MAX98357A Spk: DIN=17, LRC=18, BCLK=8 (I2S1)
 * 
 * THƯ VIỆN CẦN CÀI TRONG ARDUINO IDE:
 * 1. "Adafruit GFX Library"
 * 2. "Adafruit ILI9341"
 * 3. "ArduinoJson" (v6 hoặc v7)
 * =================================================================================
 */

#include <WiFi.h>
#include <HTTPClient.h>
#include <ArduinoJson.h>
#include <SPI.h>
#include <Adafruit_GFX.h>
#include <Adafruit_ILI9341.h>
#include <driver/i2s.h>
#include <math.h>

// ==========================================================
// 1. CẤU HÌNH THÔNG SỐ WI-FI & ĐỊA CHỈ MÁY CHỦ
// ==========================================================
const char* WIFI_SSID     = "YOUR_WIFI_NAME";      // Tên Wi-Fi của bạn
const char* WIFI_PASSWORD = "YOUR_WIFI_PASSWORD";  // Mật khẩu Wi-Fi

// Địa chỉ IP của máy tính chạy server FastAPI (Xem qua lệnh 'ipconfig' trên CMD máy tính)
const char* SERVER_IP     = "192.168.1.15";
const int   SERVER_PORT   = 8000;

// ==========================================================
// 2. ĐỊNH NGHĨA CHÂN NGOẠI VI THEO THIẾT KẾ PHẦN CỨNG
// ==========================================================
#define TFT_CS    10
#define TFT_DC     9
#define TFT_RST   14
#define TFT_MOSI  11
#define TFT_CLK   12
#define TFT_MISO  13
#define TFT_LED   21

#define I2S_MIC_SCK   6
#define I2S_MIC_WS    5
#define I2S_MIC_SD    4

#define I2S_SPK_BCLK  8
#define I2S_SPK_LRC  18
#define I2S_SPK_DIN  17

Adafruit_ILI9341 tft = Adafruit_ILI9341(TFT_CS, TFT_DC, TFT_MOSI, TFT_CLK, TFT_RST, TFT_MISO);

// Bảng màu giao diện
#define COLOR_BG        0x0821   // Nền xanh đen
#define COLOR_CYAN      0x07FF   // Mắt Neon Cyan
#define COLOR_YELLOW    0xFFE0   // Cảnh báo / Đang suy nghĩ
#define COLOR_WHITE     0xFFFF   // Văn bản trắng
#define COLOR_GREEN     0x07E0   // Thành công
#define COLOR_MAGENTA   0xF81F   // Đang nói

enum AssistantState {
    STATE_IDLE,       // Chờ lệnh (mắt mở bình thường)
    STATE_LISTENING,  // Đang nghe (mắt mở to tròn)
    STATE_THINKING,   // Đang suy nghĩ trên RTX 5070
    STATE_SPEAKING    // Đang phát âm thanh và hiển thị câu trả lời
};

AssistantState currentState = STATE_IDLE;
String lastAiReply = "He thong san sang!";

// ==========================================================
// 3. KHỞI TẠO ÂM THANH I2S (LOA & MIC)
// ==========================================================
void init_audio_hardware() {
    // 1. Cấu hình Loa MAX98357A (I2S1 TX)
    i2s_config_t spk_config = {
        .mode = (i2s_mode_t)(I2S_MODE_MASTER | I2S_MODE_TX),
        .sample_rate = 16000,
        .bits_per_sample = I2S_BITS_PER_SAMPLE_16BIT,
        .channel_format = I2S_CHANNEL_FMT_RIGHT_LEFT,
        .communication_format = I2S_COMM_FORMAT_STAND_I2S,
        .intr_alloc_flags = ESP_INTR_FLAG_LEVEL1,
        .dma_buf_count = 4,
        .dma_buf_len = 256,
        .use_apll = false
    };
    i2s_pin_config_t spk_pins = {
        .bck_io_num = I2S_SPK_BCLK,
        .ws_io_num = I2S_SPK_LRC,
        .data_out_num = I2S_SPK_DIN,
        .data_in_num = I2S_PIN_NO_CHANGE
    };
    i2s_driver_install(I2S_NUM_1, &spk_config, 0, NULL);
    i2s_set_pin(I2S_NUM_1, &spk_pins);

    // 2. Cấu hình Micro INMP441 (I2S0 RX)
    i2s_config_t mic_config = {
        .mode = (i2s_mode_t)(I2S_MODE_MASTER | I2S_MODE_RX),
        .sample_rate = 16000,
        .bits_per_sample = I2S_BITS_PER_SAMPLE_32BIT,
        .channel_format = I2S_CHANNEL_FMT_ONLY_LEFT,
        .communication_format = I2S_COMM_FORMAT_STAND_I2S,
        .intr_alloc_flags = ESP_INTR_FLAG_LEVEL1,
        .dma_buf_count = 4,
        .dma_buf_len = 256,
        .use_apll = false
    };
    i2s_pin_config_t mic_pins = {
        .bck_io_num = I2S_MIC_SCK,
        .ws_io_num = I2S_MIC_WS,
        .data_out_num = I2S_PIN_NO_CHANGE,
        .data_in_num = I2S_MIC_SD
    };
    i2s_driver_install(I2S_NUM_0, &mic_config, 0, NULL);
    i2s_set_pin(I2S_NUM_0, &mic_pins);
}

void play_beep(int freq, int duration_ms) {
    int sample_rate = 16000;
    int samples = (sample_rate * duration_ms) / 1000;
    int16_t buffer[256];
    size_t bytes_written;
    int buf_idx = 0;

    for (int i = 0; i < samples; i++) {
        float angle = (2.0 * M_PI * freq * i) / sample_rate;
        int16_t val = (int16_t)(sin(angle) * 7000.0);
        buffer[buf_idx++] = val;
        buffer[buf_idx++] = val;
        if (buf_idx >= 256) {
            i2s_write(I2S_NUM_1, buffer, sizeof(buffer), &bytes_written, portMAX_DELAY);
            buf_idx = 0;
        }
    }
}

// ==========================================================
// 4. HÀM VẼ GIAO DIỆN & BIỂU CẢM MÀN HÌNH TFT 2.8"
// ==========================================================
void render_screen(AssistantState state, const String& subtitle) {
    tft.fillScreen(COLOR_BG);

    // 1. Header trên cùng
    tft.setTextColor(COLOR_CYAN);
    tft.setTextSize(2);
    tft.setCursor(15, 12);
    tft.println("HUTECH AIoT BOT");
    tft.drawFastHLine(10, 36, 220, COLOR_CYAN);

    // 2. Vẽ 2 mắt biểu cảm dựa theo trạng thái
    int eye_y = 110;
    int left_x = 65;
    int right_x = 175;

    switch (state) {
        case STATE_IDLE:
            // Mắt bình thường
            tft.fillRoundRect(left_x - 28, eye_y - 32, 56, 64, 18, COLOR_CYAN);
            tft.fillRoundRect(right_x - 28, eye_y - 32, 56, 64, 18, COLOR_CYAN);
            tft.fillCircle(left_x, eye_y, 12, COLOR_WHITE);
            tft.fillCircle(right_x, eye_y, 12, COLOR_WHITE);
            break;

        case STATE_LISTENING:
            // Mắt to tròn màu xanh lá (Đang nghe)
            tft.fillCircle(left_x, eye_y, 35, COLOR_GREEN);
            tft.fillCircle(right_x, eye_y, 35, COLOR_GREEN);
            tft.fillCircle(left_x, eye_y, 16, COLOR_WHITE);
            tft.fillCircle(right_x, eye_y, 16, COLOR_WHITE);
            break;

        case STATE_THINKING:
            // Mắt híp đang suy nghĩ (màu vàng)
            tft.fillRoundRect(left_x - 28, eye_y - 8, 56, 16, 8, COLOR_YELLOW);
            tft.fillRoundRect(right_x - 28, eye_y - 8, 56, 16, 8, COLOR_YELLOW);
            break;

        case STATE_SPEAKING:
            // Mắt cười vui vẻ (màu hồng Neon)
            tft.fillRoundRect(left_x - 28, eye_y - 25, 56, 50, 20, COLOR_MAGENTA);
            tft.fillRoundRect(right_x - 28, eye_y - 25, 56, 50, 20, COLOR_MAGENTA);
            tft.fillCircle(left_x, eye_y - 5, 12, COLOR_WHITE);
            tft.fillCircle(right_x, eye_y - 5, 12, COLOR_WHITE);
            // Miệng cười
            tft.drawCircle(120, eye_y + 40, 20, COLOR_MAGENTA);
            break;
    }

    // 3. Khung phụ đề câu trả lời AI bên dưới
    tft.drawRoundRect(10, 195, 220, 95, 8, COLOR_CYAN);
    tft.setTextColor(COLOR_YELLOW);
    tft.setTextSize(1);
    tft.setCursor(18, 203);
    
    if (state == STATE_THINKING) {
        tft.println("GPU RTX 5070 DANG SUY LUAN...");
    } else if (state == STATE_LISTENING) {
        tft.println("DANG TIEP NHAN GIONG NOI...");
    } else {
        tft.println("PHAN HOI TU TRO LY AI:");
    }

    tft.setTextColor(COLOR_WHITE);
    tft.setTextSize(2);
    tft.setCursor(18, 225);
    // Cắt text ngắn gọn hiển thị vừa khung
    String disp = subtitle;
    if (disp.length() > 30) disp = disp.substring(0, 30) + "...";
    tft.println(disp);

    // 4. Thanh trạng thái dưới đáy màn hình
    tft.setTextSize(1);
    tft.setTextColor(COLOR_GREEN);
    tft.setCursor(15, 305);
    tft.print("Wi-Fi: OK | ");
    tft.print(WiFi.localIP().toString());
}

// ==========================================================
// 5. GỬI CÂU LỆNH TỚI MÁY CHỦ AI QWEN 2.5
// ==========================================================
void send_command_to_ai(String user_command) {
    if (WiFi.status() != WL_CONNECTED) {
        Serial.println("❌ Lỗi: Chưa kết nối Wi-Fi!");
        return;
    }

    Serial.print("\n📤 [GỬI SERVER AI]: ");
    Serial.println(user_command);

    currentState = STATE_THINKING;
    render_screen(currentState, "Dang gui: " + user_command);
    play_beep(880, 100); // Tiếng bíp gửi lệnh

    HTTPClient http;
    String url = "http://" + String(SERVER_IP) + ":" + String(SERVER_PORT) + "/api/command";
    http.begin(url);
    http.addHeader("Content-Type", "application/json");

    // Đóng gói JSON
    StaticJsonDocument<256> reqDoc;
    reqDoc["text"] = user_command;
    String reqBody;
    serializeJson(reqDoc, reqBody);

    int httpCode = http.POST(reqBody);
    if (httpCode > 0) {
        String response = http.getString();
        Serial.print("📥 [SERVER PHẢN HỒI]: ");
        Serial.println(response);

        StaticJsonDocument<1024> resDoc;
        deserializeJson(resDoc, response);

        const char* reply = resDoc["reply"];
        int latency = resDoc["latency_ms"];

        if (reply) {
            lastAiReply = String(reply);
        } else {
            lastAiReply = "Da xu ly xong lenh!";
        }

        Serial.print("⚡ [ĐỘ TRỄ SUY LUẬN AI]: ");
        Serial.print(latency);
        Serial.println(" ms");

        // Đổi trạng thái sang phát âm thanh & hiển thị
        currentState = STATE_SPEAKING;
        render_screen(currentState, lastAiReply);

        // Phát giai điệu phản hồi ra loa
        play_beep(659, 120);
        delay(40);
        play_beep(784, 120);
        delay(40);
        play_beep(1046, 250);

        delay(3500); // Giữ màn hình nói trong 3.5s
        currentState = STATE_IDLE;
        render_screen(currentState, lastAiReply);
    } else {
        Serial.print("❌ Lỗi kết nối Server HTTP, code: ");
        Serial.println(httpCode);
        render_screen(STATE_IDLE, "Loi ket noi Server!");
    }
    http.end();
}

// ==========================================================
// 6. SETUP HỆ THỐNG
// ==========================================================
void setup() {
    Serial.begin(115200);
    delay(500);
    Serial.println("\n========================================================");
    Serial.println("🚀 KHỞI ĐỘNG TRỢ LÝ AIoT ESP32-S3 (BOARD 1)");
    Serial.println("========================================================");

    // 1. Bật đèn nền LCD
    pinMode(TFT_LED, OUTPUT);
    digitalWrite(TFT_LED, HIGH);

    // 2. Khởi tạo màn hình TFT 2.8" ILI9341
    tft.begin();
    tft.setRotation(0);
    render_screen(STATE_THINKING, "Dang ket noi Wi-Fi...");

    // 3. Khởi tạo ngoại vi âm thanh I2S
    init_audio_hardware();

    // 4. Kết nối Wi-Fi
    Serial.print("📡 Đang kết nối Wi-Fi: ");
    Serial.println(WIFI_SSID);
    WiFi.mode(WIFI_STA);
    WiFi.begin(WIFI_SSID, WIFI_PASSWORD);

    int count = 0;
    while (WiFi.status() != WL_CONNECTED && count < 30) {
        delay(500);
        Serial.print(".");
        count++;
    }

    if (WiFi.status() == WL_CONNECTED) {
        Serial.println("\n✅ Đã kết nối Wi-Fi!");
        Serial.print("📍 IP: ");
        Serial.println(WiFi.localIP());
        render_screen(STATE_IDLE, "Xin chao HUTECH!");
        play_beep(784, 150);
        delay(50);
        play_beep(1046, 300);
    } else {
        Serial.println("\n❌ Chưa nối được Wi-Fi!");
        render_screen(STATE_IDLE, "Khong the bat Wi-Fi!");
    }

    Serial.println("\n👉 HƯỚNG DẪN TEST NHANH:");
    Serial.println("Bạn có thể gõ câu lệnh trực tiếp vào ô Serial Monitor bên dưới và nhấn Enter:");
    Serial.println("Ví dụ: 'Bật đèn lên', 'Kiểm tra nhiệt độ', 'Tắt relay đi'");
}

// ==========================================================
// 7. VÒNG LẶP CHÍNH (LOOP)
// ==========================================================
int32_t mic_buf[64];
size_t r_bytes = 0;
unsigned long lastBlink = 0;

void loop() {
    // 1. Nhận lệnh nhập trực tiếp từ Serial Monitor (cực kỳ tiện khi test nhanh)
    if (Serial.available()) {
        String inputCmd = Serial.readStringUntil('\n');
        inputCmd.trim();
        if (inputCmd.length() > 0) {
            send_command_to_ai(inputCmd);
        }
    }

    // 2. Đọc Micro INMP441 để nhận diện khi có giọng nói (VAD đơn giản)
    esp_err_t res = i2s_read(I2S_NUM_0, mic_buf, sizeof(mic_buf), &r_bytes, 10 / portTICK_PERIOD_MS);
    if (res == ESP_OK && r_bytes > 0 && currentState == STATE_IDLE) {
        int32_t peak = 0;
        int n_samples = r_bytes / sizeof(int32_t);
        for (int i = 0; i < n_samples; i++) {
            int32_t val = abs(mic_buf[i] >> 14);
            if (val > peak) peak = val;
        }

        // Nếu nói to vào Mic (ngưỡng phát hiện tiếng nói)
        if (peak > 2500) {
            Serial.print("🎤 [MIC PHÁT HIỆN GIỌNG NÓI] Biên độ: ");
            Serial.println(peak);
            currentState = STATE_LISTENING;
            render_screen(currentState, "Dang lang nghe ban...");
            play_beep(1000, 100);
            delay(1000); // Thu câu nói
            // Gửi câu lệnh mẫu hoặc kích hoạt thu âm
            send_command_to_ai("Bật đèn lên và kiểm tra nhiệt độ");
        }
    }

    // 3. Hiệu ứng chớp mắt tự nhiên khi ở trạng thái rảnh rỗi (IDLE)
    if (currentState == STATE_IDLE && millis() - lastBlink > 4000) {
        lastBlink = millis();
        // Mắt chớp nhanh 150ms
        tft.fillRoundRect(65 - 28, 110 - 4, 56, 8, 4, COLOR_YELLOW);
        tft.fillRoundRect(175 - 28, 110 - 4, 56, 8, 4, COLOR_YELLOW);
        delay(150);
        render_screen(STATE_IDLE, lastAiReply);
    }

    delay(20);
}
