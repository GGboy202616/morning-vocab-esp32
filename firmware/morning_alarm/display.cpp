#include "display.h"
#include "config.h"
#include "sysfont.h"
#include <Wire.h>

bool Display::begin() {
  Wire.begin(PIN_I2C_SDA, PIN_I2C_SCL, 400000);
  memset(buf_, 0, sizeof(buf_));
  delay(30);
  static const uint8_t init_seq[] = {
      0xAE,        // display off
      0xD5, 0x80,  // clock divide
      0xA8, 0x3F,  // multiplex 64
      0xD3, 0x00,  // display offset 0
      0x40,        // start line 0
      0x8D, 0x14,  // charge pump on
      0x20, 0x02,  // page addressing mode（与缓冲区的页布局一致）
      0xA1,        // segment remap
      0xC8,        // COM scan dec
      0xDA, 0x12,  // COM pins
      0x81, 0xCF,  // contrast
      0xD9, 0xF1,  // pre-charge
      0xDB, 0x40,  // VCOMH
      0xA4,        // resume RAM content
      0xA6,        // normal (not inverted)
      0x2E,        // deactivate scroll
      0xAF,        // display on
  };
  Wire.beginTransmission(OLED_I2C_ADDR);
  Wire.write(0x00);
  for (uint8_t c : init_seq) Wire.write(c);
  if (Wire.endTransmission() != 0) return false;
  delay(20);
  show();
  return true;
}

void Display::cmd_(uint8_t c) {
  Wire.beginTransmission(OLED_I2C_ADDR);
  Wire.write(0x00);
  Wire.write(c);
  Wire.endTransmission();
}

void Display::cmd2_(uint8_t c, uint8_t v) {
  Wire.beginTransmission(OLED_I2C_ADDR);
  Wire.write(0x00);
  Wire.write(c);
  Wire.write(v);
  Wire.endTransmission();
}

void Display::clear() { memset(buf_, 0, sizeof(buf_)); }

void Display::drawBitmap(const uint8_t* bitmap1024) { memcpy(buf_, bitmap1024, sizeof(buf_)); }

void Display::show() {
  // 页寻址模式：逐页设置页地址/列地址，然后分块写 128 列数据
  for (uint8_t page = 0; page < 8; page++) {
    Wire.beginTransmission(OLED_I2C_ADDR);
    Wire.write(0x00);
    Wire.write((uint8_t)(0xB0 | page));
    Wire.write(0x00);  // lower column = 0
    Wire.write(0x10);  // higher column = 0
    Wire.endTransmission();
    const uint8_t* src = buf_ + page * 128;
    for (uint8_t col = 0; col < 128; col += 32) {
      Wire.beginTransmission(OLED_I2C_ADDR);
      Wire.write(0x40);
      Wire.write(src + col, 32);
      Wire.endTransmission();
    }
  }
}

void Display::power(bool on) { cmd_(on ? 0xAF : 0xAE); }

void Display::setContrast(uint8_t value) { contrast_ = value; cmd2_(0x81, value); }

void Display::setPixel(int x, int y, bool on) {
  if (x < 0 || x >= 128 || y < 0 || y >= 64) return;
  uint8_t* cell = &buf_[(y >> 3) * 128 + x];
  if (on) *cell |= (uint8_t)(1u << (y & 7));
  else *cell &= (uint8_t)~(1u << (y & 7));
}

void Display::text(int x, int y, const char* s, uint8_t scale) {
  if (!s) return;
  for (; *s; s++, x += CHAR_W * scale) {
    unsigned char c = (unsigned char)*s;
    if (c < 0x20 || c > 0x7E) c = '?';
    const uint8_t* g = SYS_FONT5X7[c - 0x20];
    for (int col = 0; col < 5; col++) {
      uint8_t bits = g[col];
      for (int row = 0; row < 8; row++) {
        if (!(bits & (1u << row))) continue;
        if (scale == 1) {
          setPixel(x + col, y + row, true);
        } else {
          for (int sy = 0; sy < scale; sy++)
            for (int sx = 0; sx < scale; sx++) setPixel(x + col * scale + sx, y + row * scale + sy, true);
        }
      }
    }
  }
}

void Display::textCentered(int y, const char* s, uint8_t scale) {
  int len = (int)strlen(s);
  int w = len * CHAR_W * scale - scale;  // 最后一个字符不留间距
  int x = (128 - w) / 2;
  if (x < 0) x = 0;
  text(x, y, s, scale);
}

void Display::hline(int x, int y, int w) {
  for (int i = 0; i < w; i++) setPixel(x + i, y, true);
}
