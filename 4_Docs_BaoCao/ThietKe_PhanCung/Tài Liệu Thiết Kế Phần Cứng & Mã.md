# Tài Liệu Thiết Kế Phần Cứng & Mã Nguồn Mẫu ESP32-S3-WROOM-1-N16R8
*Dự án: Loa thông minh nhận diện giọng nói tích hợp Màn hình cảm ứng TFT 2.8"*

---

## I. Sơ Đồ Đấu Nối Phần Cứng (Hardware Pinout)

### 1. Nguyên Tắc Cốt Tử Khi Dùng ESP32-S3-N16R8
1. **Chân cấm sử dụng:** `GPIO 35`, `GPIO 36`, `GPIO 37` đã được nối ngầm bên trong module để giao tiếp với 8 MB Octal PSRAM. Tuyệt đối không dùng cho ngoại vi.
2. **Strapping & System Pins:**
   - Giữ nguyên `GPIO 0`, `GPIO 45`, `GPIO 46` (chân boot và cấu hình điện áp nội).
   - Giữ nguyên `GPIO 43 (U0TXD)`, `GPIO 44 (U0RXD)` cho Serial Debug/Flash.
   - Giữ nguyên `GPIO 19 (D-)`, `GPIO 20 (D+)` cho USB Native CDC/JTAG.
3. **Phân tách I2S:** ESP32-S3 có 2 bộ I2S phần cứng độc lập. Bắt buộc gán `I2S0` cho Micro INMP441 (RX) và `I2S1` cho Mạch khuếch đại MAX98357A (TX) để tránh xung đột tốc độ lấy mẫu (Sample Rate) và kênh truyền.
4. **Đấu nguồn chống reset (Brownout):**
   - Nguồn 5V từ cổng USB-C cấp song song sang chân `VIN` của MAX98357A và chân `VCC` của màn hình TFT.
   - Bắt buộc hàn 1 tụ hóa `470µF – 1000µF` (10V/16V) song song tụ gốm `100nF` sát ngay chân `VIN` và `GND` của bo MAX98357A để bù dòng tức thời khi mở âm lượng lớn.
   - Chân `3V3` của ESP32-S3 chỉ cấp nguồn cho INMP441 và đường logic màn hình.

---

### 2. Bảng Phân Bổ Chân Chi Tiết

#### A. Màn Hình TFT 2.8" ILI9341 & Cảm Ứng XPT2046 (Chung Bus SPI)
| Chân Module TFT 2.8" | Chức năng | Chân ESP32-S3 | Ghi chú kỹ thuật |
| :--- | :--- | :--- | :--- |
| **VCC** | Nguồn cấp | **5V (VBUS)** | Cấp nguồn 5V (Bo có LDO 3.3V riêng gánh đèn nền) |
| **GND** | Mass | **GND** | Nối Mass chung |
| **CS** | LCD Chip Select | **GPIO 10** | Kéo LOW khi truyền lệnh/pixel cho LCD |
| **RESET** | LCD Reset | **GPIO 14** | Kéo LOW để reset LCD (hoặc nối chân EN) |
| **DC/RS** | Data / Command | **GPIO 9** | LOW = Command, HIGH = Data Parameter |
| **SDI (MOSI)** | SPI Data In | **GPIO 11** | Nối chung với chân **T_DIN** của cảm ứng |
| **SCK** | SPI Clock | **GPIO 12** | Nối chung với chân **T_CLK** của cảm ứng |
| **LED** | Đèn nền LCD | **GPIO 21** | Điều khiển bật/tắt hoặc điều chỉnh sáng qua LEDC PWM |
| **SDO (MISO)** | SPI Data Out | **GPIO 13** | Nối chung với chân **T_DO** của cảm ứng |
| **T_CLK** | Touch Clock | **GPIO 12** | Nối chung vào SCK |
| **T_CS** | Touch Chip Select | **GPIO 1** | Chip Select riêng biệt cho IC cảm ứng XPT2046 |
| **T_DIN** | Touch Data In | **GPIO 11** | Nối chung vào MOSI |
| **T_DO** | Touch Data Out | **GPIO 13** | Nối chung vào MISO |
| **T_IRQ** | Touch Interrupt | **GPIO 2** | Ngắt phần cứng khi có chạm (kéo LOW khi chạm) |

#### B. Micro Thu Âm I2S - INMP441 (Bộ I2S0 - RX Master)
| Chân INMP441 | Chức năng | Chân ESP32-S3 | Ghi chú kỹ thuật |
| :--- | :--- | :--- | :--- |
| **VDD** | Nguồn cấp | **3.3V** | Bắt buộc 3.3V từ ESP32 (Không cấp 5V) |
| **GND** | Mass | **GND** | Nối Mass chung |
| **SD** | Serial Data Out | **GPIO 4** | Đường dữ liệu âm thanh số trả về ESP32 |
| **WS** | Word Select (LRC) | **GPIO 5** | Xung đồng bộ frame I2S (Left/Right) |
| **SCK** | Serial Clock (BCLK)| **GPIO 6** | Xung nhịp bit I2S |
| **L/R** | Left/Right Select | **GND** | Nối GND để micro xuất dữ liệu ở kênh Trái (Left Channel) |

#### C. Mạch Khuếch Đại Âm Thanh I2S - MAX98357A (Bộ I2S1 - TX Master)
| Chân MAX98357A | Chức năng | Chân ESP32-S3 | Ghi chú kỹ thuật |
| :--- | :--- | :--- | :--- |
| **VIN** | Nguồn công suất | **5V (VBUS)** | Lấy từ chân 5V cổng USB, bắt buộc đệm tụ hóa 470µF-1000µF |
| **GND** | Mass | **GND** | Nối Mass chung |
| **DIN** | Serial Data In | **GPIO 17** | Dữ liệu âm thanh phát từ ESP32 ra loa |
| **LRC (WS)** | Word Select | **GPIO 18** | Xung chọn kênh âm thanh |
| **BCLK** | Bit Clock | **GPIO 8** | Xung bit clock phát |
| **GAIN** | Hệ số khuếch đại | **GND** | Nối GND chọn mức Gain +9dB (chuẩn cho loa 4Ω/8Ω) |
| **SD_MODE** | Chế độ / Kênh | **Để hở (NC)** | Mặc định tự động trộn tín hiệu Mono (L+R)/2 |

---

## II. Hướng Dẫn Cấu Hình Dự Án

### 1. Cấu hình PlatformIO (`platformio.ini`)
Để kích hoạt đầy đủ 16 MB Flash và 8 MB Octal PSRAM của module ESP32-S3-WROOM-1-N16R8:

```ini
[env:esp32-s3-devkitc-1]
platform = espressif32
board = esp32-s3-devkitc-1
framework = espidf

; Cấu hình bộ nhớ Flash 16MB và OPI PSRAM
board_build.arduino.memory_type = qio_opi
board_build.flash_mode = qio
board_build.f_flash = 80000000L
board_upload.flash_size = 16MB

monitor_speed = 115200
monitor_filters = esp32_exception_decoder
```

### 2. Cấu hình SDK (Menuconfig) trong ESP-IDF
Mở terminal dự án và chạy lệnh:
```bash
idf.py menuconfig
```
Thiết lập các mục sau:
1. **Bật PSRAM Octal:**
   - `Component config` $\rightarrow$ `ESP PSRAM` $\rightarrow$ `Support for external, SPI-connected RAM` (Bật [x])
   - `SPI RAM config` $\rightarrow$ `Mode of SPI RAM chip in use` $\rightarrow$ Chọn **`Octal Mode PSRAM`**
   - `Set RAM clock speed` $\rightarrow$ **`80MHz`**
2. **Kích hoạt Heap Allocation trên PSRAM:**
   - `Component config` $\rightarrow$ `ESP PSRAM` $\rightarrow$ Bật `Initialize SPI RAM when booting the system`
   - Bật `Enable dynamic allocation on external RAM`
3. **Cấu hình Flash:**
   - `Serial flasher config` $\rightarrow$ `Flash size` $\rightarrow$ Chọn **`16 MB`**
   - `Flash SPI mode` $\rightarrow$ Chọn **`QIO`**

---

## III. Mã Nguồn Mẫu (ESP-IDF v5.x)
Chương trình thực hiện:
- Khởi tạo `I2S0` (Ghi âm từ INMP441, 16kHz, 32-bit slot).
- Khởi tạo `I2S1` (Phát ra MAX98357A, 16kHz, 32-bit slot).
- Cấp phát bộ đệm âm thanh trực tiếp trên **Octal PSRAM**.
- Thu tiếng từ micro và đẩy thẳng ra loa theo thời gian thực (Audio Passthrough Loop) để test phần cứng.

```c
#include <stdio.h>
#include <string.h>
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "driver/i2s_std.h"
#include "driver/gpio.h"
#include "esp_log.h"
#include "esp_heap_caps.h"

static const char *TAG = "AUDIO_APP";

// Gán chân Microphone INMP441 (I2S0 - RX)
#define I2S_MIC_SCK_IO      GPIO_NUM_6
#define I2S_MIC_WS_IO       GPIO_NUM_5
#define I2S_MIC_SD_IO       GPIO_NUM_4

// Gán chân Ampli MAX98357A (I2S1 - TX)
#define I2S_SPK_BCLK_IO     GPIO_NUM_8
#define I2S_SPK_LRC_IO      GPIO_NUM_18
#define I2S_SPK_DIN_IO      GPIO_NUM_17

#define SAMPLE_RATE         16000
#define BUFFER_SAMPLES      512

static i2s_chan_handle_t rx_chan = NULL;
static i2s_chan_handle_t tx_chan = NULL;

/**
 * @brief Khởi tạo kênh nhận I2S0 cho INMP441
 */
static void init_i2s_microphone(void)
{
    i2s_chan_config_t chan_cfg = I2S_CHANNEL_DEFAULT_CONFIG(I2S_NUM_0, I2S_ROLE_MASTER);
    ESP_ERROR_CHECK(i2s_new_channel(&chan_cfg, NULL, &rx_chan));

    i2s_std_config_t std_cfg = {
        .clk_cfg = I2S_STD_CLK_DEFAULT_CONFIG(SAMPLE_RATE),
        // INMP441 chuẩn I2S Philips: 24-bit dữ liệu trong khung 32-bit
        .slot_cfg = I2S_STD_PHILIPS_SLOT_DEFAULT_CONFIG(I2S_DATA_BIT_WIDTH_32BIT, I2S_SLOT_MODE_MONO),
        .gpio_cfg = {
            .mclk = I2S_GPIO_UNUSED,
            .bclk = I2S_MIC_SCK_IO,
            .ws = I2S_MIC_WS_IO,
            .dout = I2S_GPIO_UNUSED,
            .din = I2S_MIC_SD_IO,
            .invert_flags = {
                .mclk_inv = false,
                .bclk_inv = false,
                .ws_inv = false,
            },
        },
    };
    std_cfg.slot_cfg.slot_mask = I2S_STD_SLOT_LEFT; // Chân L/R nối GND

    ESP_ERROR_CHECK(i2s_channel_init_std_mode(rx_chan, &std_cfg));
    ESP_ERROR_CHECK(i2s_channel_enable(rx_chan));
    ESP_LOGI(TAG, "INMP441 (I2S0 RX) da san sang.");
}

/**
 * @brief Khởi tạo kênh truyền I2S1 cho MAX98357A
 */
static void init_i2s_speaker(void)
{
    i2s_chan_config_t chan_cfg = I2S_CHANNEL_DEFAULT_CONFIG(I2S_NUM_1, I2S_ROLE_MASTER);
    ESP_ERROR_CHECK(i2s_new_channel(&chan_cfg, &tx_chan, NULL));

    i2s_std_config_t std_cfg = {
        .clk_cfg = I2S_STD_CLK_DEFAULT_CONFIG(SAMPLE_RATE),
        .slot_cfg = I2S_STD_PHILIPS_SLOT_DEFAULT_CONFIG(I2S_DATA_BIT_WIDTH_32BIT, I2S_SLOT_MODE_MONO),
        .gpio_cfg = {
            .mclk = I2S_GPIO_UNUSED,
            .bclk = I2S_SPK_BCLK_IO,
            .ws = I2S_SPK_LRC_IO,
            .dout = I2S_SPK_DIN_IO,
            .din = I2S_GPIO_UNUSED,
            .invert_flags = {
                .mclk_inv = false,
                .bclk_inv = false,
                .ws_inv = false,
            },
        },
    };
    std_cfg.slot_cfg.slot_mask = I2S_STD_SLOT_LEFT;

    ESP_ERROR_CHECK(i2s_channel_init_std_mode(tx_chan, &std_cfg));
    ESP_ERROR_CHECK(i2s_channel_enable(tx_chan));
    ESP_LOGI(TAG, "MAX98357A (I2S1 TX) da san sang.");
}

/**
 * @brief Task xử lý âm thanh thời gian thực
 */
static void audio_loop_task(void *pvParameters)
{
    size_t bytes_to_read = BUFFER_SAMPLES * sizeof(int32_t);
    size_t bytes_read = 0;
    size_t bytes_written = 0;

    // Cấp phát buffer trực tiếp trên OPI PSRAM
    int32_t *audio_buffer = (int32_t *)heap_caps_malloc(bytes_to_read, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
    if (audio_buffer == NULL) {
        ESP_LOGE(TAG, "Khong the cap phat RAM tren PSRAM!");
        vTaskDelete(NULL);
        return;
    }

    ESP_LOGI(TAG, "Bat dau chu trinh thu - phat am thanh...");

    while (1) {
        // Đọc dữ liệu mẫu từ Microphone
        esp_err_t ret = i2s_channel_read(rx_chan, audio_buffer, bytes_to_read, &bytes_read, portMAX_DELAY);
        if (ret == ESP_OK && bytes_read > 0) {
            
            // Xử lý Soft Gain (Tăng âm lượng phần mềm nếu cần)
            for (int i = 0; i < bytes_read / sizeof(int32_t); i++) {
                audio_buffer[i] = audio_buffer[i] << 2; // Dịch bit tăng biên độ
            }

            // Đẩy dữ liệu ra Loa MAX98357A
            i2s_channel_write(tx_chan, audio_buffer, bytes_read, &bytes_written, portMAX_DELAY);
        }
    }

    free(audio_buffer);
    vTaskDelete(NULL);
}

void app_main(void)
{
    ESP_LOGI(TAG, "Khoi dong he thong Loa Thong Minh ESP32-S3...");

    // Khởi tạo các ngoại vi Audio
    init_i2s_microphone();
    init_i2s_speaker();

    // Ghim task audio sang Core 1 để Core 0 chuyên xử lý Wi-Fi và Network Stack
    xTaskCreatePinnedToCore(audio_loop_task, "audio_loop_task", 4096, NULL, 5, NULL, 1);
}
```