#pragma once
// 词卡包（VOCPACK 1 明文行协议）解析与内存表示。
#include <Arduino.h>
#include "config.h"

struct PackCard {
  int32_t wordId;
  char role[8];        // new / review / bonus
  uint8_t front[1024]; // SSD1306 页格式：8 页 × 128 列，bit0 在上
  uint8_t back[1024];
};

struct Pack {
  bool valid = false;      // 解析成功且校验通过
  bool backup = false;     // 是否为固件内置的兜底包
  char date[12] = "";      // YYYY-MM-DD（兜底包为 2000-01-01）
  char device[24] = "";
  char token[24] = "";
  uint8_t alarmH = DEFAULT_ALARM_HH;
  uint8_t alarmM = DEFAULT_ALARM_MM;
  uint8_t weekdays = DEFAULT_WEEKDAYS;
  uint8_t volume = DEFAULT_VOLUME;
  uint8_t snoozeMin = DEFAULT_SNOOZE_MIN;
  uint8_t snoozeMax = DEFAULT_SNOOZE_MAX;
  int count = 0;
  PackCard cards[MAX_CARDS];

  void reset();
  // 解析整包文本；成功返回 true，失败时 valid=false、count=0
  bool parse(const char* text, size_t len, bool isBackup);
};
