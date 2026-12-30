#pragma once
// 三个轻触按键（内部上拉、低有效、40 ms 消抖），事件在 update() 里产生并锁存到被取走。
#include <Arduino.h>

class Buttons {
 public:
  void begin();
  void update();
  bool ok();       // 取走一次“OK/任意键”按下事件
  bool again();    // 取走一次“AGAIN/不认识”按下事件
  bool snooze();   // 取走一次“贪睡”按下事件
  void flush();    // 丢弃尚未取走的事件

 private:
  struct Btn {
    uint8_t pin;
    bool stable;       // 消抖后的状态（true=按下）
    bool lastRaw;
    bool event;
    uint32_t changedAt;
  };
  Btn b_[3];
  static bool pressed_(uint8_t pin) { return digitalRead(pin) == LOW; }
};
