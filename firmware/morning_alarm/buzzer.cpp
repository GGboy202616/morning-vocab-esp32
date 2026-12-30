#include "buzzer.h"
#include "config.h"

// 响铃旋律：E5 G5 C6 / E5 G5 C6 ↑ 循环，约 2.3 秒一轮（C 大调上行，不刺耳但足够叫醒）
static const Buzzer::Note RING_SEQ[] = {
    {659, 170}, {784, 170}, {1047, 280}, {0, 160},
    {659, 170}, {784, 170}, {1047, 280}, {0, 160},
    {784, 150}, {1047, 150}, {1319, 380}, {0, 900},
};
static const Buzzer::Note DONE_SEQ[] = {{523, 130}, {659, 130}, {784, 130}, {1047, 420}, {0, 100}};
static const Buzzer::Note START_SEQ[] = {{523, 80}, {659, 110}};
static const Buzzer::Note TICK_SEQ[] = {{880, 45}};
static const Buzzer::Note REVEAL_SEQ[] = {{1175, 55}, {0, 25}, {1568, 85}};
static const Buzzer::Note WRONG_SEQ[] = {{233, 160}, {0, 40}, {196, 220}};

void Buzzer::begin() {
  ledcSetup(BUZZER_LEDC_CHANNEL, 2000, BUZZER_LEDC_BITS);
  ledcAttachPin(PIN_BUZZER, BUZZER_LEDC_CHANNEL);
  ledcWrite(BUZZER_LEDC_CHANNEL, 0);
  active_ = false;
  seq_ = nullptr;
}

void Buzzer::tone_(uint16_t freq, uint16_t duty) {
  if (freq == 0) {
    ledcWriteTone(BUZZER_LEDC_CHANNEL, 0);
    ledcWrite(BUZZER_LEDC_CHANNEL, 0);
    return;
  }
  ledcWriteTone(BUZZER_LEDC_CHANNEL, freq);
  ledcWrite(BUZZER_LEDC_CHANNEL, duty);
}

void Buzzer::silence_() {
  ledcWriteTone(BUZZER_LEDC_CHANNEL, 0);
  ledcWrite(BUZZER_LEDC_CHANNEL, 0);
}

void Buzzer::startSeq_(const Note* seq, uint8_t len, bool loop, uint8_t volPercent) {
  if (volPercent > 100) volPercent = 100;
  // 无源蜂鸣器在 50% 占空比最响；用较小占空比做“音量”
  duty_ = (uint16_t)((uint32_t)512 * volPercent / 100);
  if (duty_ < 8 && volPercent > 0) duty_ = 8;
  seq_ = seq;
  len_ = len;
  idx_ = 0;
  loop_ = loop;
  active_ = true;
  nextAt_ = 0;
  update();
}

void Buzzer::startAlarm(uint8_t volPercent) { startSeq_(RING_SEQ, sizeof(RING_SEQ) / sizeof(RING_SEQ[0]), true, volPercent); }
void Buzzer::playStart(uint8_t v) { startSeq_(START_SEQ, sizeof(START_SEQ) / sizeof(START_SEQ[0]), false, v); }
void Buzzer::playTick(uint8_t v) { startSeq_(TICK_SEQ, sizeof(TICK_SEQ) / sizeof(TICK_SEQ[0]), false, v); }
void Buzzer::playReveal(uint8_t v) { startSeq_(REVEAL_SEQ, sizeof(REVEAL_SEQ) / sizeof(REVEAL_SEQ[0]), false, v); }
void Buzzer::playWrong(uint8_t v) { startSeq_(WRONG_SEQ, sizeof(WRONG_SEQ) / sizeof(WRONG_SEQ[0]), false, v); }
void Buzzer::playDone(uint8_t v) { startSeq_(DONE_SEQ, sizeof(DONE_SEQ) / sizeof(DONE_SEQ[0]), false, v); }

void Buzzer::stop() {
  active_ = false;
  seq_ = nullptr;
  silence_();
}

void Buzzer::update() {
  if (!active_ || seq_ == nullptr) return;
  uint32_t now = millis();
  if ((int32_t)(now - nextAt_) < 0) return;
  if (idx_ >= len_) {
    if (loop_) {
      idx_ = 0;
    } else {
      active_ = false;
      seq_ = nullptr;
      silence_();
      return;
    }
  }
  const Note& n = seq_[idx_++];
  tone_(n.freq, duty_);
  nextAt_ = now + n.ms;
  if (idx_ >= len_ && !loop_) {
    // 最后一个音符结束后由下一次 update 收尾静音
  }
}
