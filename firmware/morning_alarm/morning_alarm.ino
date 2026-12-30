// 晨读闹钟 · ESP32 固件入口
// 全部逻辑在 ui.cpp 的 runCycle() 中，流程结束即进入深睡（每次醒来都会从 setup() 重新开始）。
// 编译: arduino-cli compile --fqbn esp32:esp32:esp32 firmware/morning_alarm
#include "ui.h"

void setup() { uiSetup(); }
void loop() { uiLoop(); }
