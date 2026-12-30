#pragma once
// ============================================================================
//  晨读闹钟 · 固件配置（烧录前至少要改 WIFI_SSID / WIFI_PASS / SERVER_URL）
// ============================================================================

// ---- 必须修改：WiFi 与服务器 ------------------------------------------------
// 只支持 2.4 GHz WiFi；手机热点也可以。
#define WIFI_SSID "YOUR_WIFI_SSID"
#define WIFI_PASS "YOUR_WIFI_PASSWORD"
// 电脑跑 server/app.py 时终端会打印 “ESP32 地址: http://192.168.x.x:8080/”，照抄到这里（末尾不要带 /）
#define SERVER_URL "http://192.168.1.100:8080"
// 设备名，网页后台里显示用；与服务器 settings.device_id 保持一致即可
#define DEVICE_ID "dev1"

// ---- 引脚（ESP32 DevKit，避开启动配置脚）-------------------------------------
#define OLED_I2C_ADDR 0x3C
#define PIN_I2C_SDA 21
#define PIN_I2C_SCL 22
#define PIN_BUZZER 27        // 无源蜂鸣器 PWM；有源蜂鸣器请见 README
#define PIN_BTN_OK 32        // 任意键 / 看释义 / 认识
#define PIN_BTN_AGAIN 33     // 任意键 / 看释义 / 不认识
#define PIN_BTN_SNOOZE 25    // 贪睡 +5 分钟（次数用完或答题中 = 等同于 OK）
#define BTN_DEBOUNCE_MS 40

#define BUZZER_LEDC_CHANNEL 0
#define BUZZER_LEDC_BITS 10

// ---- 出厂默认（设备还没从服务器取到词卡包、或词卡包不含这些字段时使用）----------
#define DEFAULT_ALARM_HH 7
#define DEFAULT_ALARM_MM 0
#define DEFAULT_WEEKDAYS 127       // bit0=周一 … bit6=周日（127=每天）
#define DEFAULT_VOLUME 60          // 0..100
#define DEFAULT_SNOOZE_MIN 5
#define DEFAULT_SNOOZE_MAX 2

// ---- 时间与节电 -------------------------------------------------------------
#define FW_VERSION "1.0.0"
#define SERIAL_BAUD 115200
#define WIFI_TIMEOUT_MS 8000u
#define HTTP_CONNECT_TIMEOUT_MS 5000u
#define HTTP_READ_TIMEOUT_MS 15000u
#define NTP_WAIT_MS 6000u
#define RESYNC_INTERVAL_S 1800UL   // 每 30 分钟醒来校时/收通知一次
#define CHUNK_SLEEP_S 1800u        // 深睡单段上限（秒）
#define FINAL_STRETCH_S 900u       // 闹钟前 15 分钟进入“精细刷新”阶段：小段睡眠 + 每次醒来重新拉取设置/词卡
#define FINAL_STRETCH_CHUNK_S 240u // 精细刷新阶段每段睡眠秒数
#define FINAL_STRETCH_RESYNC_S 210u // 精细刷新阶段至少每隔这么久联网刷新一次
#define RING_WINDOW_S 3600         // 闹钟时刻过后 60 分钟内仍算“到点”（断电补响窗口）
#define EARLY_TOLERANCE_S 10       // 提前不到 10 秒醒来时原地等到点
#define SUMMARY_SHOW_MS 7000UL
#define REBOOT_RETRY_MS 15000UL
#define QUIZ_IDLE_TIMEOUT_MS 60000UL

// ---- 答题规则 ---------------------------------------------------------------
#define RING_AUTO_START_MS 120000UL // 响铃 120 秒无人操作 → 自动停铃并进入答题
#define MAX_ROUND 2                 // 不认识的卡最多补考 2 轮（round 0/1/2）
#define MAX_CARDS 24                // 与服务器 session_size 上限一致
#define QUIZ_QUEUE_CAP (MAX_CARDS * (MAX_ROUND + 1))
