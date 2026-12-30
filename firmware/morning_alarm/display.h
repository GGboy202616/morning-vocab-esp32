#pragma once
// SSD1306 128x64 I2C OLED 最小驱动：1 KB 帧缓冲与服务器位图页格式完全一致。
#include <Arduino.h>

class Display {
 public:
  bool begin();
  void clear();
  void drawBitmap(const uint8_t* bitmap1024);   // 整屏替换（服务器预渲染的词卡）
  void show();                                  // 整屏刷到 OLED
  void power(bool on);
  void setContrast(uint8_t value);

  // 内置 5x7 英文点阵（仅系统界面用；词卡内容全部是服务器渲染的位图）
  static const int CHAR_W = 6;                  // 5 列字形 + 1 列间距
  static const int CHAR_H = 8;
  void text(int x, int y, const char* s, uint8_t scale = 1);
  void textCentered(int y, const char* s, uint8_t scale = 1);
  void hline(int x, int y, int w);
  void setPixel(int x, int y, bool on);

 private:
  uint8_t buf_[1024];
  uint8_t contrast_ = 0xCF;
  void cmd_(uint8_t c);
  void cmd2_(uint8_t c, uint8_t v);
};
