/*
 * =================================================================================
 * ĐỒ ÁN AIoT - TRƯỜNG ĐẠI HỌC CÔNG NGHỆ TP.HCM (HUTECH)
 * KHOA ROBOT VÀ TRÍ TUỆ NHÂN TẠO
 * =================================================================================
 * FIRMWARE CHÍNH: TRỢ LÝ AIoT ESP32-S3 (BẢN TỐI ƯU GIAO DIỆN KHÔNG NHÁY, KHÔNG LỖI CHỮ)
 * Target PlatformIO: env:esp32s3_ai_client
 * =================================================================================
 */

#include <Arduino.h>
#include <WiFi.h>
#include <HTTPClient.h>
#include <ArduinoJson.h>
#include <SPI.h>
#include <Adafruit_GFX.h>
#include <Adafruit_ILI9341.h>
#include <XPT2046_Touchscreen.h>
#include <U8g2_for_Adafruit_GFX.h>
#include <driver/i2s.h>
#include <math.h>
#include "pin_config.h"

// ==========================================================
// 1. CẤU HÌNH WI-FI & MÁY CHỦ AI
// ==========================================================
const char* WIFI_SSID     = "YOUR_WIFI_SSID";     // Mobile Hotspot / Wi-Fi 2.4GHz
const char* WIFI_PASSWORD = "YOUR_WIFI_PASSWORD"; // Mật khẩu Wi-Fi

const char* SERVER_IP     = "172.20.10.2";   // IP Laptop trên Mobile Hotspot Tn
const int   SERVER_PORT   = 8000;

#define BUTTON_BOOT 0  // Nút nhấn vật lý BOOT trên ESP32-S3

// Khởi tạo màn hình TFT ILI9341, cảm ứng XPT2046 (chung bus Hardware SPI) & bộ vẽ UTF-8
Adafruit_ILI9341 tft = Adafruit_ILI9341(&SPI, TFT_DC, TFT_CS, TFT_RST);
XPT2046_Touchscreen ts(TOUCH_CS);
U8G2_FOR_ADAFRUIT_GFX u8g2;
bool touchAvailable = false;

bool isScreenTouched() {
    if (!touchAvailable) return false;
    if (!ts.touched()) return false;
    TS_Point p = ts.getPoint();
    // Lọc nhiễu SPI giả (chạm thật có áp lực z trong khoảng 300..3900)
    return (p.z >= 300 && p.z <= 3900);
}

// Bảng màu Cyberpunk
#define COLOR_BG        0x0821   // Nền xanh đen
#define COLOR_CYAN      0x07FF   // Mắt Neon Cyan
#define COLOR_YELLOW    0xFFE0   // Cảnh báo / Suy nghĩ
#define COLOR_WHITE     0xFFFF   // Chữ trắng
#define COLOR_GREEN     0x07E0   // Thành công
#define COLOR_MAGENTA   0xF81F   // Đang nói
#define COLOR_RED       0xF800   // Lỗi

enum AssistantState {
    STATE_IDLE,       // Chờ lệnh (mắt mở bình thường)
    STATE_LISTENING,  // Đang thu âm từ micro INMP441
    STATE_THINKING,   // Đang suy luận trên RTX 5080
    STATE_SPEAKING    // Đang phát âm thanh và hiển thị
};

AssistantState currentState = STATE_IDLE;
String lastAiReply = "Hệ thống sẵn sàng!";

volatile uint32_t lastResetSeq = 0;
volatile bool resetSeqInitialized = false;
volatile bool hardwareResetRequested = false;
volatile bool remoteVoiceModeLcd = false;

unsigned long lastBlink = 0;
int bootCommandStep = 0;
bool bootButtonArmed = false;
unsigned long bootHighSince = 0;
unsigned long bootLowSince = 0;
unsigned long touchDownSince = 0;

enum RecordTrigger {
    TRIG_VAD,
    TRIG_TOUCH,
    TRIG_BOOT,
    TRIG_SERIAL
};

// Trạng thái Micro INMP441 & Bộ lọc phát hiện giọng nói tự động (VAD)
bool micInstalled = false;
bool micRightChannel = false;
bool micSignalDetected = false;
uint32_t micAcLeft = 0;
uint32_t micAcRight = 0;
int32_t micBaseRms = 0;

bool vadEnabled = true;
float vadNoiseFloor = 120.0f;
int vadSpeechStreak = 0;
int32_t lastVadRms = 0;
unsigned long vadCooldownUntil = 0;

static const size_t VAD_PREROLL_LEN = 12800; // 800ms @ 16kHz (25.6 KB)
int16_t vadPreRoll[VAD_PREROLL_LEN] = {0};
size_t vadPreRollPos = 0;
size_t vadPreRollCount = 0;
float dcPrevIn = 0.0f;
float dcPrevOut = 0.0f;

// ==========================================================
// 2. KHỞI TẠO ÂM THANH I2S (LOA & MIC)
// ==========================================================
void process_inmp441_block(const int32_t* raw32, int n, int16_t* out16, int32_t& outPeak, int32_t& outRms) {
    int32_t peak = 0;
    uint64_t sumSq = 0;
    for (int i = 0; i < n; i++) {
        // INMP441 24-bit trong slot 32-bit + HPF ~127Hz cat 50Hz/DC + he so 0.7 tranh vo tieng
        float x = (float)(raw32[i] >> 13);
        float y = x - dcPrevIn + 0.95f * dcPrevOut;
        dcPrevIn = x;
        dcPrevOut = y;
        long scaled = (long)(y * 0.7f);
        if (scaled > 32767) scaled = 32767;
        if (scaled < -32768) scaled = -32768;
        int16_t s = (int16_t)scaled;
        if (out16) out16[i] = s;
        int32_t av = abs((int32_t)s);
        if (av > peak) peak = av;
        sumSq += (uint64_t)av * (uint64_t)av;
    }
    outPeak = peak;
    outRms = n > 0 ? (int32_t)sqrt((double)sumSq / (double)n) : 0;
}

void install_mic_i2s(bool rightChannel) {
    if (micInstalled) {
        i2s_driver_uninstall(I2S_NUM_0);
        micInstalled = false;
    }
    i2s_config_t mic_config = {
        .mode = (i2s_mode_t)(I2S_MODE_MASTER | I2S_MODE_RX),
        .sample_rate = 16000,
        .bits_per_sample = I2S_BITS_PER_SAMPLE_32BIT,
        .channel_format = rightChannel ? I2S_CHANNEL_FMT_ONLY_RIGHT : I2S_CHANNEL_FMT_ONLY_LEFT,
        .communication_format = I2S_COMM_FORMAT_STAND_I2S,
        .intr_alloc_flags = ESP_INTR_FLAG_LEVEL1,
        .dma_buf_count = 8,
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
    micInstalled = true;
}

void sample_mic_stats(int warmupBlocks, int measureBlocks, int32_t& outPeak, int32_t& outRms, uint32_t& outAc) {
    int32_t raw32[256];
    int16_t pcm[256];
    size_t bytesRead = 0;

    // Cho INMP441 on dinh clock I2S va bo loc noi (dac biet luc moi bat nguon)
    dcPrevIn = 0.0f;
    dcPrevOut = 0.0f;
    for (int w = 0; w < warmupBlocks; w++) {
        i2s_read(I2S_NUM_0, raw32, sizeof(raw32), &bytesRead, 40 / portTICK_PERIOD_MS);
        if (bytesRead > 0) {
            int32_t p, r;
            process_inmp441_block(raw32, bytesRead / sizeof(int32_t), pcm, p, r);
        }
    }

    int32_t maxPeak = 0;
    uint64_t rmsSum = 0;
    uint64_t acSum = 0;
    uint32_t acCount = 0;
    int validBlocks = 0;

    for (int b = 0; b < measureBlocks; b++) {
        bytesRead = 0;
        if (i2s_read(I2S_NUM_0, raw32, sizeof(raw32), &bytesRead, 40 / portTICK_PERIOD_MS) == ESP_OK && bytesRead > 0) {
            int n = bytesRead / sizeof(int32_t);
            int32_t p = 0, r = 0;
            process_inmp441_block(raw32, n, pcm, p, r);
            if (p > maxPeak) maxPeak = p;
            rmsSum += (uint64_t)r;
            validBlocks++;
            for (int i = 1; i < n; i++) {
                acSum += (uint64_t)abs((int32_t)pcm[i] - (int32_t)pcm[i - 1]);
                acCount++;
            }
        }
    }
    outPeak = maxPeak;
    outRms = validBlocks > 0 ? (int32_t)(rmsSum / validBlocks) : 0;
    outAc = acCount > 0 ? (uint32_t)(acSum / acCount) : 0;
}

void init_audio_hardware() {
    i2s_config_t spk_config = {
        .mode = (i2s_mode_t)(I2S_MODE_MASTER | I2S_MODE_TX),
        .sample_rate = 16000,
        .bits_per_sample = I2S_BITS_PER_SAMPLE_16BIT,
        .channel_format = I2S_CHANNEL_FMT_RIGHT_LEFT,
        .communication_format = I2S_COMM_FORMAT_STAND_I2S,
        .intr_alloc_flags = ESP_INTR_FLAG_LEVEL1,
        .dma_buf_count = 8,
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

    // Tự động dò kênh LEFT (L/R=GND) hay RIGHT (L/R=3V3) của micro INMP441
    int32_t lPeak = 0, lRms = 0, rPeak = 0, rRms = 0;
    install_mic_i2s(false);
    sample_mic_stats(20, 6, lPeak, lRms, micAcLeft);

    install_mic_i2s(true);
    sample_mic_stats(20, 6, rPeak, rRms, micAcRight);

    micRightChannel = (micAcRight > micAcLeft * 2 && micAcRight > 12);
    if (!micRightChannel) {
        install_mic_i2s(false);
        int32_t dummyP = 0, dummyR = 0;
        uint32_t dummyAc = 0;
        sample_mic_stats(12, 6, dummyP, dummyR, dummyAc);
        lRms = dummyR;
        lPeak = dummyP;
    }

    micBaseRms = micRightChannel ? rRms : lRms;
    int32_t activePeak = micRightChannel ? rPeak : lPeak;
    uint32_t activeAc = micRightChannel ? micAcRight : micAcLeft;
    micSignalDetected = (activeAc >= 2 && activePeak > 5);

    vadNoiseFloor = (float)micBaseRms;
    if (vadNoiseFloor < 60.0f) vadNoiseFloor = 60.0f;
    if (vadNoiseFloor > 3500.0f) vadNoiseFloor = 3500.0f;

    Serial.printf("🎤 [INMP441] Auto-chan=%s | L(ac=%lu rms=%ld) R(ac=%lu rms=%ld) | sig=%d floor=%.0f\n",
                  micRightChannel ? "RIGHT" : "LEFT",
                  (unsigned long)micAcLeft, (long)lRms,
                  (unsigned long)micAcRight, (long)rRms,
                  (int)micSignalDetected, vadNoiseFloor);
}

void play_beep(int freq, int duration_ms) {
    int sample_rate = 16000;
    int samples = (sample_rate * duration_ms) / 1000;
    int16_t buffer[256];
    size_t bytes_written;
    int buf_idx = 0;

    for (int i = 0; i < samples; i++) {
        float angle = (2.0 * M_PI * freq * i) / sample_rate;
        int16_t val = (int16_t)(sin(angle) * 3000.0);
        buffer[buf_idx++] = val;
        buffer[buf_idx++] = val;
        if (buf_idx >= 256) {
            i2s_write(I2S_NUM_1, buffer, sizeof(buffer), &bytes_written, portMAX_DELAY);
            buf_idx = 0;
        }
    }

    int16_t silence[256] = {0};
    for (int k = 0; k < 4; k++) {
        i2s_write(I2S_NUM_1, silence, sizeof(silence), &bytes_written, portMAX_DELAY);
    }
    i2s_zero_dma_buffer(I2S_NUM_1);
}

// Phát luồng PCM 16kHz 16-bit mono từ Server ra loa I2S MAX98357A
bool play_pcm_from_url(const String& audioPath) {
    if (audioPath.length() == 0) {
        Serial.println("⚠️ [TTS] Duong dan audio rong.");
        return false;
    }
    if (WiFi.status() != WL_CONNECTED) {
        Serial.println("⚠️ [TTS] Mat ket noi Wi-Fi, khong the tai audio.");
        return false;
    }

    HTTPClient audioHttp;
    String audioUrl = "http://" + String(SERVER_IP) + ":" + String(SERVER_PORT) + audioPath;
    audioHttp.setTimeout(12000);
    audioHttp.useHTTP10(true);
    if (!audioHttp.begin(audioUrl)) {
        Serial.printf("⚠️ [TTS] audioHttp.begin that bai: %s\n", audioUrl.c_str());
        return false;
    }

    int code = audioHttp.GET();
    if (code != 200) {
        Serial.printf("⚠️ [TTS] Loi tai audio HTTP %d (%s)\n", code, audioUrl.c_str());
        audioHttp.end();
        return false;
    }

    int remaining = audioHttp.getSize();
    WiFiClient* stream = audioHttp.getStreamPtr();
    const size_t CHUNK_SAMPLES = 256;
    uint8_t monoBytes[CHUNK_SAMPLES * 2];
    int16_t stereoBuf[CHUNK_SAMPLES * 2];

    Serial.printf("🔊 [TTS] Dang phat giong noi (%d bytes) tu %s...\n", remaining, audioUrl.c_str());
    unsigned long lastDataMs = millis();
    size_t totalPlayedBytes = 0;

    while (!hardwareResetRequested && (audioHttp.connected() || stream->available() >= 2) && (remaining > 0 || remaining == -1)) {
        if (hardwareResetRequested) break;
        size_t avail = stream->available();
        if (avail >= 2) {
            size_t toRead = avail;
            if (toRead > sizeof(monoBytes)) toRead = sizeof(monoBytes);
            toRead -= (toRead % 2); // Can chan 16-bit sample

            int bytesRead = stream->readBytes(monoBytes, toRead);
            if (hardwareResetRequested) break;
            if (bytesRead > 0) {
                lastDataMs = millis();
                totalPlayedBytes += (size_t)bytesRead;
                int samples = bytesRead / 2;
                const int16_t* mono = reinterpret_cast<const int16_t*>(monoBytes);
                for (int i = 0; i < samples; i++) {
                    // Giam nhe bien do (~70%) giup am thanh trong, tranh sut ap
                    int16_t s = (int16_t)(((int32_t)mono[i] * 7) / 10);
                    stereoBuf[i * 2] = s;
                    stereoBuf[i * 2 + 1] = s;
                }
                size_t written = 0;
                i2s_write(I2S_NUM_1, stereoBuf, samples * 4, &written, portMAX_DELAY);
                if (remaining > 0) remaining -= bytesRead;
                if (hardwareResetRequested) break;
            }
        } else {
            if (remaining == 0) break;
            if (millis() - lastDataMs > 1500) break;
            delay(2);
        }
    }

    int16_t silence[256] = {0};
    size_t written = 0;
    for (int k = 0; k < 4; k++) {
        i2s_write(I2S_NUM_1, silence, sizeof(silence), &written, portMAX_DELAY);
    }
    i2s_zero_dma_buffer(I2S_NUM_1);
    audioHttp.end();
    if (hardwareResetRequested) {
        Serial.println("🛑 [TTS] Da ngat phat am thanh do nhan lenh Dat lai!");
        return false;
    }
    Serial.printf("✅ [TTS] Phat xong giong noi (%u bytes)!\n", (unsigned)totalPlayedBytes);
    return totalPlayedBytes > 0;
}

// ==========================================================
// 3. VẼ GIAO DIỆN CỤC BỘ (PARTIAL REFRESH - CHỐNG NHÁY MÀN HÌNH 100%)
// ==========================================================

// Vẽ chuỗi UTF-8 tiếng Việt có tự động xuống dòng theo từ trong khung giới hạn
void draw_utf8_wrapped(const String& text, int x, int y, int maxWidth, int lineHeight, int maxLines) {
    int cursorY = y;
    int lineCount = 0;
    String currentLine = "";
    int len = text.length();
    int i = 0;

    while (i < len && lineCount < maxLines) {
        // Bỏ qua khoảng trắng đầu dòng
        while (i < len && text[i] == ' ' && currentLine.length() == 0) {
            i++;
        }
        if (i >= len) break;

        // Xử lý ký tự xuống dòng thủ công
        if (text[i] == '\n') {
            u8g2.setCursor(x, cursorY);
            u8g2.print(currentLine);
            currentLine = "";
            cursorY += lineHeight;
            lineCount++;
            i++;
            continue;
        }

        // Lấy 1 từ tiếp theo (giữ nguyên các byte UTF-8)
        int wordStart = i;
        while (i < len && text[i] != ' ' && text[i] != '\n') {
            i++;
        }
        String word = text.substring(wordStart, i);
        String candidate = currentLine.length() > 0 ? (currentLine + " " + word) : word;

        if (u8g2.getUTF8Width(candidate.c_str()) <= maxWidth) {
            currentLine = candidate;
        } else {
            if (currentLine.length() > 0) {
                u8g2.setCursor(x, cursorY);
                u8g2.print(currentLine);
                cursorY += lineHeight;
                lineCount++;
                currentLine = word;
            } else {
                // Từ đơn dài hơn chiều rộng khung: in luôn để không lặp vô hạn
                u8g2.setCursor(x, cursorY);
                u8g2.print(word);
                cursorY += lineHeight;
                lineCount++;
                currentLine = "";
            }
        }
    }

    if (currentLine.length() > 0 && lineCount < maxLines) {
        u8g2.setCursor(x, cursorY);
        u8g2.print(currentLine);
    }
}

// Vẽ khung tĩnh ban đầu (chỉ chạy 1 lần khi khởi động)
void draw_static_ui() {
    tft.fillScreen(COLOR_BG);

    // Tiêu đề trên cùng (tiếng Việt UTF-8 đầy đủ dấu)
    u8g2.setFontMode(1);
    u8g2.setFontDirection(0);
    u8g2.setFont(u8g2_font_unifont_t_vietnamese2);
    u8g2.setForegroundColor(COLOR_CYAN);
    u8g2.setBackgroundColor(COLOR_BG);
    const char* header = "TRỢ LÝ AIoT HUTECH";
    int headerW = u8g2.getUTF8Width(header);
    int headerX = (240 - headerW) / 2;
    if (headerX < 8) headerX = 8;
    u8g2.setCursor(headerX, 26);
    u8g2.print(header);
    tft.drawFastHLine(10, 36, 220, COLOR_CYAN);

    // Vẽ viền khung chữ bên dưới
    tft.drawRoundRect(10, 180, 220, 115, 8, COLOR_CYAN);
}

// Cập nhật trạng thái Wi-Fi dưới đáy màn hình
void update_wifi_status() {
    tft.fillRect(10, 300, 220, 19, COLOR_BG);
    u8g2.setFont(u8g2_font_unifont_t_vietnamese1);
    u8g2.setBackgroundColor(COLOR_BG);
    u8g2.setCursor(12, 315);
    if (WiFi.status() == WL_CONNECTED) {
        u8g2.setForegroundColor(COLOR_GREEN);
        String msg = "Wi-Fi: OK | " + WiFi.localIP().toString();
        u8g2.print(msg);
    } else {
        u8g2.setForegroundColor(COLOR_RED);
        u8g2.print("Wi-Fi: MẤT KẾT NỐI");
    }
}

// Vẽ vùng 2 con mắt biểu cảm (chỉ xóa đúng vùng mắt, không xóa cả màn hình)
void draw_eyes(AssistantState state, bool blink = false) {
    int eye_y = 105;
    int left_x = 65;
    int right_x = 175;

    // Xóa vùng mắt 200x110 pixel
    tft.fillRect(20, 50, 200, 110, COLOR_BG);

    if (blink) {
        // Mắt chớp (vạch ngang màu vàng)
        tft.fillRoundRect(left_x - 28, eye_y - 4, 56, 8, 4, COLOR_YELLOW);
        tft.fillRoundRect(right_x - 28, eye_y - 4, 56, 8, 4, COLOR_YELLOW);
        return;
    }

    switch (state) {
        case STATE_IDLE:
            tft.fillRoundRect(left_x - 28, eye_y - 30, 56, 60, 18, COLOR_CYAN);
            tft.fillRoundRect(right_x - 28, eye_y - 30, 56, 60, 18, COLOR_CYAN);
            tft.fillCircle(left_x, eye_y, 12, COLOR_WHITE);
            tft.fillCircle(right_x, eye_y, 12, COLOR_WHITE);
            break;

        case STATE_LISTENING:
            tft.fillRoundRect(left_x - 30, eye_y - 32, 60, 64, 20, COLOR_GREEN);
            tft.fillRoundRect(right_x - 30, eye_y - 32, 60, 64, 20, COLOR_GREEN);
            tft.fillCircle(left_x, eye_y, 14, COLOR_WHITE);
            tft.fillCircle(right_x, eye_y, 14, COLOR_WHITE);
            break;

        case STATE_THINKING:
            tft.fillRoundRect(left_x - 28, eye_y - 8, 56, 16, 8, COLOR_YELLOW);
            tft.fillRoundRect(right_x - 28, eye_y - 8, 56, 16, 8, COLOR_YELLOW);
            break;

        case STATE_SPEAKING:
            tft.fillRoundRect(left_x - 28, eye_y - 25, 56, 50, 20, COLOR_MAGENTA);
            tft.fillRoundRect(right_x - 28, eye_y - 25, 56, 50, 20, COLOR_MAGENTA);
            tft.fillCircle(left_x, eye_y - 5, 12, COLOR_WHITE);
            tft.fillCircle(right_x, eye_y - 5, 12, COLOR_WHITE);
            tft.drawCircle(120, eye_y + 35, 18, COLOR_MAGENTA);
            break;
    }
}

// Cập nhật nội dung bên trong khung chữ (UTF-8 tiếng Việt đầy đủ dấu, không nháy màn hình)
void update_text_box(const String& title, const String& content) {
    tft.fillRect(12, 182, 216, 111, COLOR_BG);

    u8g2.setFontMode(1);
    u8g2.setBackgroundColor(COLOR_BG);

    // Tiêu đề khung (màu vàng)
    u8g2.setFont(u8g2_font_unifont_t_vietnamese1);
    u8g2.setForegroundColor(COLOR_YELLOW);
    u8g2.setCursor(16, 198);
    u8g2.print(title);

    // Nội dung tiếng Việt UTF-8 tự xuống dòng (màu trắng, tối đa 4 dòng)
    u8g2.setFont(u8g2_font_unifont_t_vietnamese2);
    u8g2.setForegroundColor(COLOR_WHITE);
    draw_utf8_wrapped(content, 16, 220, 206, 20, 4);
}

void perform_hardware_reset_to_idle() {
    hardwareResetRequested = false;

    // Ngắt ngay âm thanh đang phát ở loa MAX98357A
    int16_t silence[256] = {0};
    size_t written = 0;
    for (int k = 0; k < 4; k++) {
        i2s_write(I2S_NUM_1, silence, sizeof(silence), &written, portMAX_DELAY);
    }
    i2s_zero_dma_buffer(I2S_NUM_1);

    // Xóa sạch bộ đệm micro INMP441 & trạng thái VAD/nút nhấn
    i2s_zero_dma_buffer(I2S_NUM_0);
    vadPreRollCount = 0;
    vadPreRollPos = 0;
    vadSpeechStreak = 0;
    vadCooldownUntil = millis() + 1200;
    lastAiReply = "";
    touchDownSince = 0;
    bootLowSince = 0;

    // Khôi phục đúng màn hình vừa kết nối phần cứng xong
    currentState = STATE_IDLE;
    draw_static_ui();
    update_wifi_status();
    draw_eyes(STATE_IDLE);
    update_text_box("TRẠNG THÁI:", "Hệ thống sẵn sàng!");
    play_beep(1046, 90);
    Serial.println("🔄 [RESET] Da dua phan cung ve trang thai ban dau!");
}

// Task chạy nền trên Core 0 để bắt tín hiệu Đặt lại từ Dashboard tức thì
void reset_poll_task(void* pvParameters) {
    (void)pvParameters;
    for (;;) {
        if (WiFi.status() == WL_CONNECTED) {
            WiFiClient client;
            HTTPClient pollHttp;
            String url = "http://" + String(SERVER_IP) + ":" + String(SERVER_PORT) + "/api/board1/control";
            pollHttp.setConnectTimeout(800);
            pollHttp.setTimeout(800);
            if (pollHttp.begin(client, url)) {
                int code = pollHttp.GET();
                if (code == 200) {
                    String body = pollHttp.getString();
                    JsonDocument doc;
                    if (!deserializeJson(doc, body)) {
                        uint32_t seq = doc["reset_seq"] | 0;
                        String vmode = doc["voice_mode"].is<const char*>() ? doc["voice_mode"].as<String>() : String("text");
                        remoteVoiceModeLcd = (vmode == "lcd");
                        if (!resetSeqInitialized) {
                            lastResetSeq = seq;
                            resetSeqInitialized = true;
                        } else if (seq != lastResetSeq) {
                            lastResetSeq = seq;
                            hardwareResetRequested = true;
                        }
                    }
                }
                pollHttp.end();
            }
        }
        vTaskDelay(350 / portTICK_PERIOD_MS);
    }
}

// ==========================================================
// 4. XỬ LÝ PHẢN HỒI AI & THU ÂM MICRO INMP441
// ==========================================================
String truncate_utf8(const String& s, size_t maxBytes) {
    if (s.length() <= maxBytes) return s;
    size_t end = maxBytes;
    // Khong cat giua chung byte tiep noi UTF-8 (10xxxxxx)
    while (end > 0 && ((uint8_t)s[end] & 0xC0) == 0x80) {
        end--;
    }
    return s.substring(0, end) + "...";
}

void handle_ai_json_response(const String& response, bool showTranscript) {
    Serial.printf("📥 [SERVER PHAN HOI]: %s\n", response.c_str());

    JsonDocument resDoc;
    DeserializationError jsonErr = deserializeJson(resDoc, response);
    if (jsonErr) {
        Serial.printf("⚠️ [JSON] Loi phan tich phan hoi: %s\n", jsonErr.c_str());
    }

    if (hardwareResetRequested || (!jsonErr && (resDoc["aborted"] | false))) {
        perform_hardware_reset_to_idle();
        return;
    }

    if (!jsonErr && (resDoc["ignored"] | false)) {
        currentState = STATE_IDLE;
        draw_eyes(currentState);
        update_text_box("CHẾ ĐỘ WEB (PC):", "Mic LCD đang tạm tắt (bật switch trên Web).");
        i2s_zero_dma_buffer(I2S_NUM_0);
        vadPreRollCount = 0;
        vadPreRollPos = 0;
        vadSpeechStreak = 0;
        vadCooldownUntil = millis() + 2500;
        Serial.println("🔇 [VOICE] Server dang o che do Web/PC -> bo qua am thanh LCD.");
        return;
    }

    // ArduinoJson v7 co Converter<nullptr_t> -> KHONG dung toan tu '? : nullptr'
    String transcriptStr = (!jsonErr && resDoc["transcript"].is<const char*>())    ? resDoc["transcript"].as<String>()    : "";
    String replyStr      = (!jsonErr && resDoc["reply"].is<const char*>())         ? resDoc["reply"].as<String>()         : "";
    String dispTextStr   = (!jsonErr && resDoc["display_text"].is<const char*>())  ? resDoc["display_text"].as<String>()  : "";
    String audioPcmPath  = (!jsonErr && resDoc["audio_pcm_url"].is<const char*>()) ? resDoc["audio_pcm_url"].as<String>() : "";
    int latency = !jsonErr ? (resDoc["latency_ms"] | 0) : 0;

    if (replyStr.length() > 0) {
        lastAiReply = replyStr;
    } else if (dispTextStr.length() > 0) {
        lastAiReply = dispTextStr;
    } else {
        lastAiReply = "Đã thực hiện xong!";
    }

    String titleText = "PHẢN HỒI TRỢ LÝ AI:";
    if (showTranscript && transcriptStr.length() > 0) {
        titleText = truncate_utf8("Bạn: " + transcriptStr, 36);
    }

    Serial.printf("⚡ [DO TRE SUY LUAN AI]: %d ms | audio=%s\n",
                  latency, audioPcmPath.length() > 0 ? audioPcmPath.c_str() : "(none)");
    Serial.printf("💬 [AI REPLY]: %s\n", lastAiReply.c_str());

    currentState = STATE_SPEAKING;
    draw_eyes(currentState);
    update_text_box(titleText, lastAiReply);

    bool playedVoice = false;
    if (audioPcmPath.length() > 0) {
        playedVoice = play_pcm_from_url(audioPcmPath);
    } else {
        Serial.println("⚠️ [TTS] Phan hoi khong co audio_pcm_url.");
    }
    if (hardwareResetRequested) {
        perform_hardware_reset_to_idle();
        return;
    }
    if (!playedVoice) {
        play_beep(659, 100);
        delay(30);
        play_beep(1046, 200);
        for (int k = 0; k < 50; k++) {
            if (hardwareResetRequested) {
                perform_hardware_reset_to_idle();
                return;
            }
            delay(50);
        }
    } else {
        for (int k = 0; k < 24; k++) {
            if (hardwareResetRequested) {
                perform_hardware_reset_to_idle();
                return;
            }
            delay(50);
        }
    }
    if (hardwareResetRequested) {
        perform_hardware_reset_to_idle();
        return;
    }

    currentState = STATE_IDLE;
    draw_eyes(currentState);
    update_text_box(titleText, lastAiReply);
    i2s_zero_dma_buffer(I2S_NUM_0);
    vadPreRollCount = 0;
    vadPreRollPos = 0;
    vadSpeechStreak = 0;
    vadCooldownUntil = millis() + 600;
    Serial.println("💤 [NGHI NGOI]: Hoan thanh, he thong ve trang thai cho!");
}

void send_command_to_ai(String user_command, String display_title = "") {
    if (WiFi.status() != WL_CONNECTED) {
        Serial.println("❌ Lỗi: Chưa có kết nối Wi-Fi!");
        update_text_box("THÔNG BÁO:", "Chưa có kết nối Wi-Fi!");
        return;
    }

    Serial.printf("\n📤 [GUI LENH LEN SERVER AI]: %s\n", user_command.c_str());

    currentState = STATE_THINKING;
    draw_eyes(currentState);

    String showText = (display_title.length() > 0) ? display_title : user_command;
    update_text_box("RTX 5080 ĐANG SUY LUẬN...", showText);
    play_beep(880, 60);

    HTTPClient http;
    String url = "http://" + String(SERVER_IP) + ":" + String(SERVER_PORT) + "/api/command";
    http.setTimeout(15000);
    http.begin(url);
    http.addHeader("Content-Type", "application/json");

    JsonDocument reqDoc;
    reqDoc["text"] = user_command;
    String reqBody;
    serializeJson(reqDoc, reqBody);

    int httpCode = http.POST(reqBody);
    if (hardwareResetRequested) {
        http.end();
        perform_hardware_reset_to_idle();
        return;
    }
    if (httpCode >= 200 && httpCode < 300) {
        String response = http.getString();
        http.end();
        handle_ai_json_response(response, false);
    } else {
        Serial.printf("❌ Loi HTTP: %d | Body: %s\n", httpCode, httpCode > 0 ? http.getString().c_str() : "N/A");
        http.end();
        currentState = STATE_IDLE;
        draw_eyes(currentState);
        if (httpCode > 0) {
            update_text_box("LỖI SERVER:", "Server báo HTTP " + String(httpCode));
        } else {
            update_text_box("LỖI HỆ THỐNG:", "Mất kết nối Server!");
        }
    }
}

void record_and_send_voice(RecordTrigger trigger = TRIG_TOUCH) {
    if (WiFi.status() != WL_CONNECTED) {
        update_text_box("THÔNG BÁO:", "Chưa có kết nối Wi-Fi!");
        return;
    }

    bool isVad = (trigger == TRIG_VAD);
    // Ưu tiên PSRAM (7 giây @ 16kHz 16-bit = 224KB), fallback SRAM (3 giây = 96KB)
    size_t maxSamples = psramFound() ? (16000 * 7) : (16000 * 3);
    int16_t* pcmBuf = nullptr;
    if (psramFound()) {
        pcmBuf = (int16_t*)ps_malloc(maxSamples * sizeof(int16_t));
    }
    if (!pcmBuf) {
        maxSamples = 16000 * 3;
        pcmBuf = (int16_t*)malloc(maxSamples * sizeof(int16_t));
    }
    if (!pcmBuf) {
        Serial.println("❌ Khong du RAM cap phat buffer thu am!");
        update_text_box("LỖI BỘ NHỚ:", "Không đủ RAM để thu âm!");
        return;
    }

    currentState = STATE_LISTENING;

    size_t totalSamples = 0;
    if (isVad) {
        // Vẽ nhanh thanh báo xanh (~3ms) thay vì vẽ lại cả màn hình SPI (~400ms) để không làm rớt DMA I2S
        tft.fillRect(0, 0, 240, 12, COLOR_GREEN);
        // Chép lại 800ms âm thanh trước khi kích hoạt VAD để giữ trọn âm tiết đầu
        size_t copyCount = vadPreRollCount;
        if (copyCount > maxSamples) copyCount = maxSamples;
        size_t startIdx = (vadPreRollPos + VAD_PREROLL_LEN - copyCount) % VAD_PREROLL_LEN;
        for (size_t i = 0; i < copyCount; i++) {
            pcmBuf[totalSamples++] = vadPreRoll[(startIdx + i) % VAD_PREROLL_LEN];
        }
        vadPreRollCount = 0;
        vadPreRollPos = 0;
    } else {
        draw_eyes(currentState);
        update_text_box("ĐANG NGHE (MICRO)...",
                        trigger == TRIG_SERIAL ? "Đang thu âm từ micro INMP441..." : "Hãy nói lệnh tiếng Việt rồi nhả tay...");
        play_beep(1046, 70);
        i2s_zero_dma_buffer(I2S_NUM_0);
        dcPrevIn = 0.0f;
        dcPrevOut = 0.0f;
    }

    int32_t raw32[256];
    unsigned long startMs = millis();
    unsigned long lastVoiceMs = startMs;
    float silenceThresh = fmaxf(vadNoiseFloor * 1.45f, 300.0f);

    Serial.printf("🎤 [INMP441] Bat dau thu am (mode=%s)...\n",
                  isVad ? "VAD" : (trigger == TRIG_SERIAL ? "SERIAL" : "HOLD"));
    while (totalSamples < maxSamples) {
        if (hardwareResetRequested) {
            free(pcmBuf);
            perform_hardware_reset_to_idle();
            return;
        }
        if (trigger == TRIG_TOUCH && totalSamples > 6400 && !isScreenTouched()) {
            break;
        }
        if (trigger == TRIG_BOOT && totalSamples > 6400 && digitalRead(BUTTON_BOOT) == HIGH) {
            break;
        }
        if ((isVad || trigger == TRIG_SERIAL) && totalSamples >= 16000 && (millis() - lastVoiceMs >= 1100)) {
            break;
        }

        size_t bytesRead = 0;
        esp_err_t err = i2s_read(I2S_NUM_0, raw32, sizeof(raw32), &bytesRead, 30 / portTICK_PERIOD_MS);
        if (err == ESP_OK && bytesRead > 0) {
            int n = bytesRead / sizeof(int32_t);
            size_t availSpace = maxSamples - totalSamples;
            int cap = ((size_t)n <= availSpace) ? n : (int)availSpace;
            int32_t blkPeak = 0, blkRms = 0;
            process_inmp441_block(raw32, cap, pcmBuf + totalSamples, blkPeak, blkRms);
            totalSamples += cap;
            if ((float)blkRms > silenceThresh) {
                lastVoiceMs = millis();
            }
        }
    }

    size_t pcmBytes = totalSamples * sizeof(int16_t);
    int32_t peak = 0;
    uint64_t sumSq = 0;
    for (size_t i = 0; i < totalSamples; i++) {
        int32_t v = abs((int32_t)pcmBuf[i]);
        if (v > peak) peak = v;
        sumSq += (uint64_t)v * (uint64_t)v;
    }
    int32_t rms = totalSamples > 0 ? (int32_t)sqrt((double)sumSq / (double)totalSamples) : 0;
    Serial.printf("🎤 [INMP441] Da thu %.2fs (%u bytes | peak=%ld rms=%ld). Dang gui len Server...\n",
                  totalSamples / 16000.0f, (unsigned)pcmBytes, (long)peak, (long)rms);

    if (totalSamples < 4000) {
        free(pcmBuf);
        currentState = STATE_IDLE;
        draw_eyes(currentState);
        update_text_box("THÔNG BÁO:", "Âm thanh quá ngắn, hãy nói rõ hơn.");
        i2s_zero_dma_buffer(I2S_NUM_0);
        vadSpeechStreak = 0;
        vadCooldownUntil = millis() + 900;
        return;
    }

    currentState = STATE_THINKING;
    draw_eyes(currentState);
    update_text_box("FASTER-WHISPER + QWEN...", "Đang dịch giọng nói & xử lý...");
    play_beep(784, 60);

    HTTPClient http;
    String url = "http://" + String(SERVER_IP) + ":" + String(SERVER_PORT) + "/api/voice_pcm";
    http.setTimeout(20000);
    http.begin(url);
    http.addHeader("Content-Type", "application/octet-stream");
    http.addHeader("X-Sample-Rate", "16000");

    int httpCode = http.POST(reinterpret_cast<uint8_t*>(pcmBuf), pcmBytes);
    free(pcmBuf);

    if (hardwareResetRequested) {
        http.end();
        perform_hardware_reset_to_idle();
        return;
    }

    if (httpCode >= 200 && httpCode < 300) {
        String response = http.getString();
        http.end();
        handle_ai_json_response(response, true);
    } else {
        Serial.printf("❌ Loi Voice HTTP: %d\n", httpCode);
        http.end();
        currentState = STATE_IDLE;
        draw_eyes(currentState);
        update_text_box("LỖI VOICE SERVER:", httpCode > 0 ? ("HTTP " + String(httpCode)) : "Mất kết nối!");
        i2s_zero_dma_buffer(I2S_NUM_0);
        vadSpeechStreak = 0;
        vadCooldownUntil = millis() + 900;
    }
}

// ==========================================================
// 5. SETUP & LOOP
// ==========================================================

// Danh mục lệnh chuẩn: có câu tiếng Việt gửi AI và câu hiển thị sạch không lỗi font
struct CommandItem {
    const char* sendText;
    const char* displayText;
};

const CommandItem commandList[] = {
    {"Nhiệt độ và độ ẩm phòng hiện tại bao nhiêu?", "Đọc nhiệt độ & độ ẩm DHT22"},
    {"Ánh sáng trong phòng hiện tại bao nhiêu lux?", "Đọc cảm biến ánh sáng BH1750"},
    {"Kiểm tra trạng thái nút cảm biến Board 2", "Kiểm tra trạng thái Nút 2"},
    {"Chuyển sang chế độ giám sát nhanh 2 giây", "Đổi chế độ giám sát nhanh 2s"}
};

void setup() {
    Serial.begin(115200);
    delay(600);
    Serial.println("\n========================================================");
    Serial.println("🚀 [PLATFORMIO] TRO LY AIoT HUTECH (VOICE + TOUCH)");
    Serial.println("========================================================");

    pinMode(BUTTON_BOOT, INPUT_PULLUP);
    pinMode(TFT_LED, OUTPUT);
    digitalWrite(TFT_LED, HIGH);
    pinMode(TOUCH_CS, OUTPUT);
    digitalWrite(TOUCH_CS, HIGH);
    pinMode(TOUCH_IRQ, INPUT_PULLUP);

    // Khởi tạo chung Hardware SPI cho cả TFT ILI9341 & Cảm ứng XPT2046
    SPI.begin(TFT_CLK, TFT_MISO, TFT_MOSI);
    tft.begin();
    tft.setRotation(0);
    u8g2.begin(tft);

    touchAvailable = ts.begin();
    Serial.printf("🖐️ [TOUCH XPT2046] Khoi tao: %s | GPIO0 (BOOT)=%d\n",
                  touchAvailable ? "OK" : "FAIL", digitalRead(BUTTON_BOOT));
    
    // Vẽ giao diện tĩnh ban đầu
    draw_static_ui();
    draw_eyes(STATE_THINKING);
    update_text_box("TRẠNG THÁI:", "Đang kết nối Wi-Fi...");

    init_audio_hardware();

    WiFi.disconnect(true);
    delay(100);
    WiFi.mode(WIFI_STA);
    Serial.printf("📡 Ket noi Wi-Fi: %s\n", WIFI_SSID);
    WiFi.begin(WIFI_SSID, WIFI_PASSWORD);

    int count = 0;
    while (WiFi.status() != WL_CONNECTED && count < 25) {
        delay(500);
        Serial.print(".");
        count++;
    }

    update_wifi_status();

    if (WiFi.status() == WL_CONNECTED) {
        Serial.printf("\n✅ DA KET NOI WI-FI! IP: %s\n", WiFi.localIP().toString().c_str());
        currentState = STATE_IDLE;
        draw_eyes(currentState);
        update_text_box("TRẠNG THÁI:", "Hệ thống sẵn sàng!");
        play_beep(784, 120);
        delay(40);
        play_beep(1046, 250);
    } else {
        Serial.println("\n❌ Ket noi Wi-Fi that bai!");
        currentState = STATE_IDLE;
        draw_eyes(currentState);
        update_text_box("CẢNH BÁO:", "Kết nối Wi-Fi thất bại!");
    }

    i2s_zero_dma_buffer(I2S_NUM_0);
    vadCooldownUntil = millis() + 1000;

    xTaskCreatePinnedToCore(reset_poll_task, "reset_poll", 6144, nullptr, 1, nullptr, 0);

    Serial.println("\n--------------------------------------------------------");
    Serial.println("👉 CÁCH RA LỆNH CHO BOT (100% TIẾNG VIỆT):");
    Serial.println("1. Nói trực tiếp gần micro INMP441 (VAD tự nghe & tự gửi).");
    Serial.println("2. Hoặc gõ lệnh tiếng Việt qua Serial Monitor: 'Nhiệt độ bao nhiêu', 'mic', 'diag'.");
    Serial.println("--------------------------------------------------------");
}

void read_xpt2046_raw(uint16_t& z1Out, uint16_t& z2Out) {
    SPI.beginTransaction(SPISettings(2000000, MSBFIRST, SPI_MODE0));
    digitalWrite(TOUCH_CS, LOW);
    SPI.transfer(0xB1);
    z1Out = SPI.transfer16(0xC1) >> 3;
    z2Out = SPI.transfer16(0x80) >> 3;
    digitalWrite(TOUCH_CS, HIGH);
    SPI.endTransaction();
}

void loop() {
    if (hardwareResetRequested) {
        perform_hardware_reset_to_idle();
        return;
    }

    // 1. Nhận lệnh gõ từ Serial Monitor / Terminal VS Code
    if (Serial.available()) {
        String inputCmd = Serial.readStringUntil('\n');
        inputCmd.trim();
        if (inputCmd.equalsIgnoreCase("diag")) {
            bool rawTouched = touchAvailable && ts.touched();
            TS_Point p = touchAvailable ? ts.getPoint() : TS_Point(0, 0, 0);
            uint16_t rawZ1 = 0, rawZ2 = 0;
            read_xpt2046_raw(rawZ1, rawZ2);
            int32_t mPeak = 0, mRms = 0;
            uint32_t mAc = 0;
            sample_mic_stats(4, 4, mPeak, mRms, mAc);
            Serial.printf("🩺 [DIAG] WiFi=%d IP=%s RSSI=%d Heap=%lu PSRAM=%d GPIO0=%d armed=%d Touch=%d raw(%u,%u) z=%d IRQ=%d | Mic=%s sig=%d acL=%lu acR=%lu peak=%ld rms=%ld floor=%.0f vad=%d\n",
                          (int)WiFi.status(),
                          WiFi.localIP().toString().c_str(),
                          WiFi.RSSI(),
                          (unsigned long)ESP.getFreeHeap(),
                          (int)psramFound(),
                          digitalRead(BUTTON_BOOT),
                          (int)bootButtonArmed,
                          (int)rawTouched,
                          (unsigned)rawZ1, (unsigned)rawZ2,
                          (int)p.z,
                          digitalRead(TOUCH_IRQ),
                          micRightChannel ? "RIGHT" : "LEFT",
                          (int)micSignalDetected,
                          (unsigned long)micAcLeft,
                          (unsigned long)micAcRight,
                          (long)mPeak, (long)mRms,
                          vadNoiseFloor,
                          (int)vadEnabled);
            i2s_zero_dma_buffer(I2S_NUM_0);
            vadCooldownUntil = millis() + 400;
            return;
        }
        if (inputCmd.equalsIgnoreCase("mic")) {
            record_and_send_voice(TRIG_SERIAL);
            return;
        }
        if (inputCmd.equalsIgnoreCase("vad on")) {
            vadEnabled = true;
            vadCooldownUntil = millis() + 400;
            Serial.println("🎙️ [VAD] Da BAT nghe tu dong.");
            return;
        }
        if (inputCmd.equalsIgnoreCase("vad off")) {
            vadEnabled = false;
            Serial.println("🔇 [VAD] Da TAT nghe tu dong.");
            return;
        }
        if (inputCmd.length() >= 3) {
            send_command_to_ai(inputCmd, inputCmd);
            return;
        }
    }

    unsigned long nowMs = millis();

    // 2A. Cảm ứng TFT 2.8" (XPT2046) nếu có hàn chân chạm
    if (currentState == STATE_IDLE && isScreenTouched()) {
        if (touchDownSince == 0) {
            touchDownSince = nowMs;
        } else if (nowMs - touchDownSince >= 250) {
            touchDownSince = 0;
            Serial.println("🖐️ [TOUCH]: Cham giu man hinh -> thu am INMP441!");
            record_and_send_voice(TRIG_TOUCH);
            return;
        }
    } else if (touchDownSince > 0) {
        unsigned long held = nowMs - touchDownSince;
        touchDownSince = 0;
        if (held >= 40 && held < 250 && currentState == STATE_IDLE) {
            Serial.println("🖐️ [TOUCH]: Cham nhanh -> gui lenh mau!");
            CommandItem cmd = commandList[bootCommandStep % 4];
            bootCommandStep++;
            send_command_to_ai(cmd.sendText, cmd.displayText);
            return;
        }
    }

    // 2B. Nút BOOT (GPIO 0): dự phòng khi GPIO 0 hoạt động bình thường
    int bootPin = digitalRead(BUTTON_BOOT);

    if (bootPin == HIGH) {
        if (bootButtonArmed && bootLowSince > 0 && currentState == STATE_IDLE) {
            unsigned long heldMs = nowMs - bootLowSince;
            if (heldMs >= 80 && heldMs < 350) {
                bootButtonArmed = false;
                bootLowSince = 0;
                bootHighSince = 0;
                Serial.println("🔘 [NUT BOOT]: Bam nhanh -> gui lenh mau!");
                CommandItem cmd = commandList[bootCommandStep % 4];
                bootCommandStep++;
                send_command_to_ai(cmd.sendText, cmd.displayText);
                return;
            }
        }
        bootLowSince = 0;
        if (bootHighSince == 0) {
            bootHighSince = nowMs;
        } else if (!bootButtonArmed && (nowMs - bootHighSince >= 400)) {
            bootButtonArmed = true;
        }
    } else {
        bootHighSince = 0;
        if (bootButtonArmed && currentState == STATE_IDLE) {
            if (bootLowSince == 0) {
                bootLowSince = nowMs;
            } else if (nowMs - bootLowSince >= 350) {
                bootButtonArmed = false;
                bootLowSince = 0;
                Serial.println("🎤 [NUT BOOT]: Nhan giu -> thu am micro INMP441!");
                record_and_send_voice(TRIG_BOOT);
                return;
            }
        }
    }

    // 2C. Kích hoạt bằng giọng nói tự động (Smart VAD từ micro INMP441, chỉ nghe khi Web bật Nói lệnh LCD)
    bool vadPaced = false;
    if (currentState == STATE_IDLE && vadEnabled && micSignalDetected && (!resetSeqInitialized || remoteVoiceModeLcd) && nowMs >= vadCooldownUntil) {
        int32_t raw32[256];
        int16_t pcm16[256];
        size_t bytesRead = 0;
        if (i2s_read(I2S_NUM_0, raw32, sizeof(raw32), &bytesRead, 25 / portTICK_PERIOD_MS) == ESP_OK && bytesRead > 0) {
            vadPaced = true;
            int n = bytesRead / sizeof(int32_t);
            int32_t blkPeak = 0, blkRms = 0;
            process_inmp441_block(raw32, n, pcm16, blkPeak, blkRms);
            lastVadRms = blkRms;

            for (int i = 0; i < n; i++) {
                vadPreRoll[vadPreRollPos] = pcm16[i];
                vadPreRollPos = (vadPreRollPos + 1) % VAD_PREROLL_LEN;
                if (vadPreRollCount < VAD_PREROLL_LEN) vadPreRollCount++;
            }

            float triggerRms = fmaxf(vadNoiseFloor * 2.0f, 380.0f);
            if ((float)blkRms > triggerRms && blkPeak > 700) {
                vadSpeechStreak++;
                if (vadSpeechStreak >= 3) {
                    vadSpeechStreak = 0;
                    Serial.printf("🎙️ [VAD] Phat hien giong noi (rms=%ld peak=%ld floor=%.0f)\n",
                                  (long)blkRms, (long)blkPeak, vadNoiseFloor);
                    record_and_send_voice(TRIG_VAD);
                    return;
                }
            } else {
                vadSpeechStreak = 0;
                float clampedRms = (float)blkRms;
                if (clampedRms < 60.0f) clampedRms = 60.0f;
                if (clampedRms > 3500.0f) clampedRms = 3500.0f;
                vadNoiseFloor = 0.96f * vadNoiseFloor + 0.04f * clampedRms;
            }
        }
    }

    // 3. Hiệu ứng chớp mắt tự nhiên (chỉ chớp khi thật sự yên tĩnh để không ngắt DMA mic)
    if (currentState == STATE_IDLE && vadSpeechStreak == 0 &&
        (float)lastVadRms < fmaxf(vadNoiseFloor * 1.4f, 260.0f) &&
        millis() - lastBlink > 8000) {
        lastBlink = millis();
        draw_eyes(STATE_IDLE, true);  // Mắt chớp (vạch ngang)
        delay(120);
        draw_eyes(STATE_IDLE, false); // Mắt mở to tròn lại bình thường
        i2s_zero_dma_buffer(I2S_NUM_0);
        vadSpeechStreak = 0;
    }

    if (!vadPaced) delay(15);
}
