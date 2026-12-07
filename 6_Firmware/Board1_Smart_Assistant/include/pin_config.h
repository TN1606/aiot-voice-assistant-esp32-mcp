#pragma once

// =================================================================================
// ĐỒ ÁN AIoT - TRƯỜNG ĐẠI HỌC CÔNG NGHỆ TP.HCM (HUTECH)
// KHOA ROBOT VÀ TRÍ TUỆ NHÂN TẠO
// BẢNG PHÂN BỔ CHÂN PHẦN CỨNG ESP32-S3-WROOM-1-N16R8 (BOARD 1)
// =================================================================================

// 1. MÀN HÌNH TFT 2.8" ILI9341 & CẢM ỨNG XPT2046 (SPI BUS)
#define TFT_CS        10  // LCD Chip Select (Active LOW)
#define TFT_DC         9  // Data / Command (LOW = Command, HIGH = Data)
#define TFT_RST       14  // LCD Reset
#define TFT_MOSI      11  // SPI MOSI (Chung SDI LCD và T_DIN Touch)
#define TFT_CLK       12  // SPI Clock (Chung SCK LCD và T_CLK Touch)
#define TFT_MISO      13  // SPI MISO (Chung SDO LCD và T_DO Touch)
#define TFT_LED       21  // Đèn nền màn hình Backlight (HIGH = Bật)

#define TOUCH_CS       1  // Chip Select IC cảm ứng XPT2046
#define TOUCH_IRQ      2  // Ngắt cảm ứng (Active LOW)

// 2. MICROPHONE I2S INMP441 (BỘ I2S0 - RX MASTER)
#define I2S_MIC_SCK    6  // Bit Clock (BCLK)
#define I2S_MIC_WS     5  // Word Select / LRC (Left/Right)
#define I2S_MIC_SD     4  // Serial Data In

// 3. MẠCH KHUẾCH ĐẠI ÂM THANH I2S MAX98357A (BỘ I2S1 - TX MASTER)
#define I2S_SPK_BCLK   8  // Bit Clock (BCLK)
#define I2S_SPK_LRC   18  // Word Select / LRC
#define I2S_SPK_DIN   17  // Serial Data Out (DIN)

// CÁC CHÂN CẤM SỬ DỤNG TRÊN ESP32-S3-N16R8:
// GPIO 35, 36, 37 (Nối ngầm với 8MB Octal PSRAM)
// GPIO 0, 45, 46 (Strapping pins hệ thống)
