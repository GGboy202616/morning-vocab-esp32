#include "buttons.h"
#include "config.h"

void Buttons::begin() {
  const uint8_t pins[3] = {PIN_BTN_OK, PIN_BTN_AGAIN, PIN_BTN_SNOOZE};
  for (int i = 0; i < 3; i++) {
    pinMode(pins[i], INPUT_PULLUP);
    b_[i].pin = pins[i];
    b_[i].stable = false;
    b_[i].lastRaw = pressed_(pins[i]);
    b_[i].event = false;
    b_[i].changedAt = millis();
  }
}

void Buttons::update() {
  uint32_t now = millis();
  for (int i = 0; i < 3; i++) {
    bool raw = pressed_(b_[i].pin);
    if (raw != b_[i].lastRaw) {
      b_[i].lastRaw = raw;
      b_[i].changedAt = now;
    }
    if ((uint32_t)(now - b_[i].changedAt) >= BTN_DEBOUNCE_MS && raw != b_[i].stable) {
      b_[i].stable = raw;
      if (raw) b_[i].event = true;  // 只在按下的那一刻产生一次事件
    }
  }
}

bool Buttons::ok() {
  if (!b_[0].event) return false;
  b_[0].event = false;
  return true;
}

bool Buttons::again() {
  if (!b_[1].event) return false;
  b_[1].event = false;
  return true;
}

bool Buttons::snooze() {
  if (!b_[2].event) return false;
  b_[2].event = false;
  return true;
}

void Buttons::flush() {
  for (int i = 0; i < 3; i++) b_[i].event = false;
}
