#pragma once
// 无源蜂鸣器：LEDC PWM 发声，非阻塞旋律序列（需在循环里持续调用 update()）
#include <Arduino.h>

class Buzzer {
 public:
  struct Note {
    uint16_t freq;
    uint16_t ms;
  };
  void begin();
  void startAlarm(uint8_t volPercent);   // 循环响铃旋律
  void stop();                           // 立即静音
  void playStart(uint8_t volPercent);    // 开始答题
  void playTick(uint8_t volPercent);     // 新卡片
  void playReveal(uint8_t volPercent);   // 翻面看释义
  void playWrong(uint8_t volPercent);    // 不认识
  void playDone(uint8_t volPercent);     // 完成小曲
  void update();                         // 非阻塞推进

 private:
  const Note* seq_ = nullptr;
  uint8_t len_ = 0;
  uint8_t idx_ = 0;
  bool loop_ = false;
  bool active_ = false;
  uint32_t nextAt_ = 0;
  uint16_t duty_ = 0;
  void startSeq_(const Note* seq, uint8_t len, bool loop, uint8_t volPercent);
  void silence_();
  void tone_(uint16_t freq, uint16_t duty);
};
