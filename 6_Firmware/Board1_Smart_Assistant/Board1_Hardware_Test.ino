/*
 * =================================================================================
 * ĐỒ ÁN AIoT - TRƯỜNG ĐẠI HỌC CÔNG NGHỆ TP.HCM (HUTECH)
 * KHOA ROBOT VÀ TRÍ TUỆ NHÂN TẠO
 * =================================================================================
 * MÃ NGUỒN TEST NHANH PHẦN CỨNG BOARD 1 (HARDWARE SANITY TEST)
 * Mục đích: 
 * 1. Bật đèn nền và kiểm tra Màn hình màu TFT 2.8" SPI (ILI9341)
 * 2. Vẽ giao diện khuôn mặt Trợ Lý AI HUTECH (Cyberpunk / Robot Face)
 * 3. Phát tiếng bíp giai điệu khởi động (Startup Chime) ra Loa MAX98357A (I2S1)
 * 4. Thu âm tín hiệu từ Micro INMP441 (I2S0) và in độ nhạy ra Serial Monitor
 * 
 * SƠ ĐỒ CHÂN (Theo đúng file Tài Liệu Thiết Kế Phần Cứng & Mã.md):
 * - TFT ILI9341: CS=10, DC=9, RST=14, MOSI=11, SCK=12, MISO=13, LED=21
 * - INMP441 Mic: SD=4, WS=5, SCK=6 (I2S0)
 * - MAX98357A Spk: DIN=17, LRC=18, BCLK=8 (I2S1)
 * 
 * CÀI THƯ VIỆN TRONG ARDUINO IDE (Tools -> Manage Libraries):
 * 1. "Adafruit GFX Library" (Adafruit)
 * 2. "Adafruit ILI9341" (Adafruit)
 * =================================================================================
 */

#include <SPI.h>
#include <Adafruit_GFX.h>
#include <Adafruit_ILI9341.h>
#include <driver/i2s.h>
#include <math.h>

// ==========================================================
// 1. ĐỊNH NGHĨA CHÂN NGOẠI VI
// ==========================================================
#define TFT_CS    10
#define TFT_DC     9
#define TFT_RST   14
#define TFT_MOSI  11
#define TFT_CLK   12
#define TFT_MISO  13
#define TFT_LED   21   // Chân bật đèn nền màn hình

// Chân Micro INMP441 (Bộ I2S_NUM_0)
#define I2S_MIC_SCK   6
#define I2S_MIC_WS    5
#define I2S_MIC_SD    4

// Chân Loa MAX98357A (Bộ I2S_NUM_1)
#define I2S_SPK_BCLK  8
#define I2S_SPK_LRC  18
#define I2S_SPK_DIN  17

// Khởi tạo đối tượng màn hình TFT ILI9341
Adafruit_ILI9341 tft = Adafruit_ILI9341(TFT_CS, TFT_DC, TFT_MOSI, TFT_CLK, TFT_RST, TFT_MISO);

// Màu sắc Cyberpunk 16-bit 565
#define COLOR_BG        0x0821   // Xanh đen đậm
#define COLOR_CYAN      0x07FF   // Xanh Neon
#define COLOR_YELLOW    0xFFE0   // Vàng tươi
#define COLOR_WHITE     0xFFFF   // Trắng
#define COLOR_GREEN     0x07E0   // Xanh lá

// ==========================================================
// 2. CẤU HÌNH BỘ PHÁT ÂM THANH I2S1 (MAX98357A)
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

// Hàm phát 1 tần số âm thanh (Tone) ra loa để kiểm tra
void play_tone(int frequency_hz, int duration_ms) {
    int sample_rate = 16000;
    int samples = (sample_rate * duration_ms) / 1000;
    int16_t buffer[256];
    size_t bytes_written;

    int buf_idx = 0;
    for (int i = 0; i < samples; i++) {
        float angle = (2.0 * M_PI * frequency_hz * i) / sample_rate;
        int16_t sample_val = (int16_t)(sin(angle) * 8000.0); // Biên độ vừa phải

        buffer[buf_idx++] = sample_val; // Kênh trái
        buffer[buf_idx++] = sample_val; // Kênh phải

        if (buf_idx >= 256) {
            i2s_write(I2S_NUM_1, buffer, sizeof(buffer), &bytes_written, portMAX_DELAY);
            buf_idx = 0;
        }
    }
}

// ==========================================================
// 3. CẤU HÌNH BỘ THU ÂM THANH I2S0 (INMP441)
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
// 4. HÀM VẼ KHUÔN MẶT TRỢ LÝ AI TRÊN MÀN HÌNH TFT 2.8"
// ==========================================================
void draw_robot_face(bool blink, const char* status_text) {
    tft.fillScreen(COLOR_BG);

    // 1. Tiêu đề đồ án ở trên cùng
    tft.setTextColor(COLOR_CYAN);
    tft.setTextSize(2);
    tft.setCursor(20, 15);
    tft.println("HUTECH AIoT BOT");

    tft.drawFastHLine(10, 40, 220, COLOR_CYAN);

    // 2. Vẽ 2 mắt của trợ lý ảo (Robot Eyes)
    int eye_y = 120;
    int left_eye_x = 65;
    int right_eye_x = 175;

    if (blink) {
        // Mắt chớp (đường kẻ ngang phát sáng)
        tft.fillRoundRect(left_eye_x - 30, eye_y - 4, 60, 8, 4, COLOR_YELLOW);
        tft.fillRoundRect(right_eye_x - 30, eye_y - 4, 60, 8, 4, COLOR_YELLOW);
    } else {
        // Mắt mở to tròn kiểu Sci-Fi
        tft.fillRoundRect(left_eye_x - 30, eye_y - 35, 60, 70, 20, COLOR_CYAN);
        tft.fillRoundRect(right_eye_x - 30, eye_y - 35, 60, 70, 20, COLOR_CYAN);

        // Đồng tử mắt trắng
        tft.fillCircle(left_eye_x, eye_y, 14, COLOR_WHITE);
        tft.fillCircle(right_eye_x, eye_y, 14, COLOR_WHITE);
    }

    // 3. Khung thông tin trạng thái bên dưới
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
// 5. KHỞI TẠO HỆ THỐNG
// ==========================================================
void setup() {
    Serial.begin(115200);
    delay(500);
    Serial.println("\n========================================================");
    Serial.println("🚀 KIỂM THỬ PHẦN CỨNG BOARD 1 - HUTECH AIoT ASSISTANT");
    Serial.println("========================================================");

    // 1. Bật đèn nền màn hình TFT (Chân LED GPIO 21)
    pinMode(TFT_LED, OUTPUT);
    digitalWrite(TFT_LED, HIGH); // Bật sáng đèn nền
    Serial.println("💡 Đã bật đèn nền LCD (GPIO 21).");

    // 2. Khởi tạo màn hình TFT 2.8" ILI9341
    tft.begin();
    tft.setRotation(0); // Chiều dọc (Portrait 240x320)
    Serial.println("🖥️ Đã khởi tạo màn hình TFT 2.8\" ILI9341.");

    // 3. Khởi tạo Loa và Micro I2S
    init_speaker_i2s();
    init_mic_i2s();

    // 4. Vẽ màn hình khởi động
    draw_robot_face(false, "INIT SYSTEM...");

    // 5. Phát giai điệu chào mừng ra Loa MAX98357A (Đồ - Mi - Son - Đố)
    Serial.println("🎵 Đang phát âm thanh test ra loa...");
    play_tone(523, 150); // C5
    delay(50);
    play_tone(659, 150); // E5
    delay(50);
    play_tone(784, 150); // G5
    delay(50);
    play_tone(1046, 300); // C6
    Serial.println("✅ Phát âm thanh thành công!");

    draw_robot_face(false, "ONLINE & READY");
}

// ==========================================================
// 6. VÒNG LẶP CHÍNH (LOOP)
// ==========================================================
unsigned long lastBlinkTime = 0;
bool isBlinking = false;
int32_t mic_samples[64];
size_t bytes_read = 0;

void loop() {
    // 1. Hiệu ứng mắt chớp tự nhiên sau mỗi 3 giây
    unsigned long currentMillis = millis();
    if (currentMillis - lastBlinkTime > 3000) {
        lastBlinkTime = currentMillis;
        // Chớp mắt
        draw_robot_face(true, "LISTENING...");
        delay(150);
        draw_robot_face(false, "READY FOR CMD");
    }

    // 2. Đọc mẫu âm thanh từ Micro INMP441 để đo âm lượng môi trường
    esp_err_t result = i2s_read(I2S_NUM_0, mic_samples, sizeof(mic_samples), &bytes_read, 10 / portTICK_PERIOD_MS);
    if (result == ESP_OK && bytes_read > 0) {
        // Tính năng lượng âm thanh đơn giản (Peak-to-Peak)
        int32_t max_val = 0;
        int num_samples = bytes_read / sizeof(int32_t);
        for (int i = 0; i < num_samples; i++) {
            int32_t val = abs(mic_samples[i] >> 14); // Chuẩn hóa 24-bit sang 16-bit
            if (val > max_val) max_val = val;
        }

        // Nếu nói lớn vào Micro, in thông báo ra Serial
        if (max_val > 1500) {
            Serial.print("🎤 [MIC INMP441] Phát hiện âm thanh, biên độ: ");
            Serial.println(max_val);
        }
    }

    delay(20);
}
