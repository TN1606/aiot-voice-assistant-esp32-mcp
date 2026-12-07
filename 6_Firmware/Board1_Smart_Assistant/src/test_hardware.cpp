/*
 * =================================================================================
 * ĐỒ ÁN AIoT - TRƯỜNG ĐẠI HỌC CÔNG NGHỆ TP.HCM (HUTECH)
 * KHOA ROBOT VÀ TRÍ TUỆ NHÂN TẠO
 * =================================================================================
 * KIỂM THỬ NHANH PHẦN CỨNG BOARD 1 TRÊN PLATFORMIO
 * Target: env:esp32s3_hardware_test
 * =================================================================================
 */

#include <Arduino.h>
#include <SPI.h>
#include <Adafruit_GFX.h>
#include <Adafruit_ILI9341.h>
#include <driver/i2s.h>
#include <math.h>
#include "pin_config.h"

// Khởi tạo đối tượng màn hình TFT ILI9341
Adafruit_ILI9341 tft = Adafruit_ILI9341(TFT_CS, TFT_DC, TFT_MOSI, TFT_CLK, TFT_RST, TFT_MISO);

// Bảng màu Cyberpunk 16-bit 565
#define COLOR_BG        0x0821   // Xanh đen đậm
#define COLOR_CYAN      0x07FF   // Xanh Neon
#define COLOR_YELLOW    0xFFE0   // Vàng tươi
#define COLOR_WHITE     0xFFFF   // Trắng
#define COLOR_GREEN     0x07E0   // Xanh lá

// ==========================================================
// 1. CẤU HÌNH LOA I2S1 (MAX98357A)
// ==========================================================
void init_speaker_i2s() {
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
    Serial.println("🔊 [I2S1] Loa MAX98357A đã sẵn sàng.");
}

void play_tone(int frequency_hz, int duration_ms) {
    int sample_rate = 16000;
    int samples = (sample_rate * duration_ms) / 1000;
    int16_t buffer[256];
    size_t bytes_written;

    int buf_idx = 0;
    for (int i = 0; i < samples; i++) {
        float angle = (2.0 * M_PI * frequency_hz * i) / sample_rate;
        int16_t sample_val = (int16_t)(sin(angle) * 3000.0); // Âm lượng êm ái

        buffer[buf_idx++] = sample_val;
        buffer[buf_idx++] = sample_val;

        if (buf_idx >= 256) {
            i2s_write(I2S_NUM_1, buffer, sizeof(buffer), &bytes_written, portMAX_DELAY);
            buf_idx = 0;
        }
    }

    // DẬP TẮT TIẾNG HÚ: Đẩy dữ liệu im lặng (Zeros) để xóa sạch bộ đệm DMA
    int16_t silence[256] = {0};
    for (int k = 0; k < 4; k++) {
        i2s_write(I2S_NUM_1, silence, sizeof(silence), &bytes_written, portMAX_DELAY);
    }
    i2s_zero_dma_buffer(I2S_NUM_1);
}

// ==========================================================
// 2. CẤU HÌNH MICRO I2S0 (INMP441)
// ==========================================================
void init_mic_i2s() {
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
    Serial.println("🎤 [I2S0] Micro INMP441 đã sẵn sàng.");
}

// ==========================================================
// 3. VẼ GIAO DIỆN KHUÔN MẶT TRỢ LÝ TRÊN MÀN HÌNH TFT 2.8"
// ==========================================================
void draw_robot_face(bool blink, const char* status_text) {
    tft.fillScreen(COLOR_BG);

    // Tiêu đề
    tft.setTextColor(COLOR_CYAN);
    tft.setTextSize(2);
    tft.setCursor(20, 15);
    tft.println("HUTECH AIoT BOT");
    tft.drawFastHLine(10, 40, 220, COLOR_CYAN);

    // Mắt trợ lý ảo
    int eye_y = 120;
    int left_eye_x = 65;
    int right_eye_x = 175;

    if (blink) {
        tft.fillRoundRect(left_eye_x - 30, eye_y - 4, 60, 8, 4, COLOR_YELLOW);
        tft.fillRoundRect(right_eye_x - 30, eye_y - 4, 60, 8, 4, COLOR_YELLOW);
    } else {
        tft.fillRoundRect(left_eye_x - 30, eye_y - 35, 60, 70, 20, COLOR_CYAN);
        tft.fillRoundRect(right_eye_x - 30, eye_y - 35, 60, 70, 20, COLOR_CYAN);

        tft.fillCircle(left_eye_x, eye_y, 14, COLOR_WHITE);
        tft.fillCircle(right_eye_x, eye_y, 14, COLOR_WHITE);
    }

    // Khung trạng thái
    tft.drawRoundRect(10, 220, 220, 80, 8, COLOR_YELLOW);
    tft.setTextColor(COLOR_WHITE);
    tft.setTextSize(1);
    tft.setCursor(20, 230);
    tft.println("HARDWARE STATUS: OK");

    tft.setCursor(20, 250);
    tft.setTextColor(COLOR_GREEN);
    tft.setTextSize(2);
    tft.println(status_text);
}

// ==========================================================
// 4. SETUP & LOOP
// ==========================================================
void setup() {
    Serial.begin(115200);
    delay(500);
    Serial.println("\n========================================================");
    Serial.println("🚀 [PLATFORMIO] TEST PHẦN CỨNG ESP32-S3 BOARD 1");
    Serial.println("========================================================");

    // Bật đèn nền LCD (GPIO 21)
    pinMode(TFT_LED, OUTPUT);
    digitalWrite(TFT_LED, HIGH);
    Serial.println("💡 Đã bật đèn nền LCD (GPIO 21).");

    // Khởi tạo màn hình
    tft.begin();
    tft.setRotation(0);
    Serial.println("🖥️ Đã khởi tạo màn hình TFT 2.8\" ILI9341.");

    init_speaker_i2s();
    init_mic_i2s();

    draw_robot_face(false, "INIT SYSTEM...");

    // Phát âm thanh khởi động (Đồ - Mi - Son - Đố)
    Serial.println("🎵 Đang phát âm thanh test ra loa MAX98357A...");
    play_tone(523, 150);
    delay(50);
    play_tone(659, 150);
    delay(50);
    play_tone(784, 150);
    delay(50);
    play_tone(1046, 300);
    Serial.println("✅ Phát âm thanh thành công!");

    draw_robot_face(false, "ONLINE & READY");
}

unsigned long lastBlinkTime = 0;
int32_t mic_samples[64];
size_t bytes_read = 0;

void loop() {
    // Chớp mắt sau mỗi 3 giây
    unsigned long currentMillis = millis();
    if (currentMillis - lastBlinkTime > 3000) {
        lastBlinkTime = currentMillis;
        draw_robot_face(true, "LISTENING...");
        delay(150);
        draw_robot_face(false, "READY FOR CMD");
    }

    // Đọc Micro INMP441
    esp_err_t result = i2s_read(I2S_NUM_0, mic_samples, sizeof(mic_samples), &bytes_read, 10 / portTICK_PERIOD_MS);
    if (result == ESP_OK && bytes_read > 0) {
        int32_t max_val = 0;
        int num_samples = bytes_read / sizeof(int32_t);
        for (int i = 0; i < num_samples; i++) {
            int32_t val = abs(mic_samples[i] >> 14);
            if (val > max_val) max_val = val;
        }

        if (max_val > 1500) {
            Serial.printf("🎤 [MIC INMP441] Biên độ âm thanh: %d\n", max_val);
        }
    }

    delay(20);
}
