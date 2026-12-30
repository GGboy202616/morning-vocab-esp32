#include "pack.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static int hexNibble(char c) {
  if (c >= '0' && c <= '9') return c - '0';
  if (c >= 'a' && c <= 'f') return c - 'a' + 10;
  if (c >= 'A' && c <= 'F') return c - 'A' + 10;
  return -1;
}

static bool decodeBitmap(const char* hex, size_t len, uint8_t* out) {
  if (len != 2048) return false;
  for (size_t i = 0; i < 1024; i++) {
    int hi = hexNibble(hex[2 * i]);
    int lo = hexNibble(hex[2 * i + 1]);
    if (hi < 0 || lo < 0) return false;
    out[i] = (uint8_t)((hi << 4) | lo);
  }
  return true;
}

static void copyField(char* dst, size_t cap, const char* p, size_t l) {
  while (l > 0 && (p[l - 1] == '\r' || p[l - 1] == ' ' || p[l - 1] == '\t')) l--;
  if (l >= cap) l = cap - 1;
  memcpy(dst, p, l);
  dst[l] = 0;
}

void Pack::reset() {
  valid = false;
  backup = false;
  date[0] = 0;
  device[0] = 0;
  token[0] = 0;
  alarmH = DEFAULT_ALARM_HH;
  alarmM = DEFAULT_ALARM_MM;
  weekdays = DEFAULT_WEEKDAYS;
  volume = DEFAULT_VOLUME;
  snoozeMin = DEFAULT_SNOOZE_MIN;
  snoozeMax = DEFAULT_SNOOZE_MAX;
  count = 0;
}

bool Pack::parse(const char* text, size_t len, bool isBackup) {
  reset();
  backup = isBackup;
  if (!text || len == 0) return false;

  const char* p = text;
  const char* end = text + len;
  bool first = true, sawMagic = false, sawEnd = false, ok = true;
  bool gotFront = false, gotBack = false;
  int expectCount = -1, cur = -1;
  char tmp[96];

  while (p < end && ok) {
    const char* nl = (const char*)memchr(p, '\n', (size_t)(end - p));
    size_t l = nl ? (size_t)(nl - p) : (size_t)(end - p);
    const char* next = nl ? nl + 1 : end;
    while (l > 0 && p[l - 1] == '\r') l--;

    if (first) {
      first = false;
      if (l == 15 && memcmp(p, "MAGIC VOCPACK 1", 15) == 0) sawMagic = true;
      else return false;
      p = next;
      continue;
    }
    if (l == 0) { p = next; continue; }

    if (l >= 6 && memcmp(p, "FRONT ", 6) == 0) {
      if (cur < 0 || gotFront || !decodeBitmap(p + 6, l - 6, cards[cur].front)) ok = false;
      else gotFront = true;
    } else if (l >= 5 && memcmp(p, "BACK ", 5) == 0) {
      if (cur < 0 || gotBack || !decodeBitmap(p + 5, l - 5, cards[cur].back)) ok = false;
      else gotBack = true;
    } else if (l >= 5 && memcmp(p, "CARD ", 5) == 0) {
      if (cur >= 0 && (!gotFront || !gotBack)) { ok = false; break; }
      int id = -1;
      char role[8] = "";
      copyField(tmp, sizeof(tmp), p, l);
      if (sscanf(tmp, "CARD %d %7s", &id, role) != 2 || count >= MAX_CARDS) { ok = false; break; }
      cur = count++;
      cards[cur].wordId = id;
      strncpy(cards[cur].role, role, 7);
      cards[cur].role[7] = 0;
      gotFront = gotBack = false;
    } else if (l >= 5 && memcmp(p, "DATE ", 5) == 0) {
      copyField(date, sizeof(date), p + 5, l - 5);
    } else if (l >= 7 && memcmp(p, "DEVICE ", 7) == 0) {
      copyField(device, sizeof(device), p + 7, l - 7);
    } else if (l >= 6 && memcmp(p, "TOKEN ", 6) == 0) {
      copyField(token, sizeof(token), p + 6, l - 6);
    } else if (l >= 6 && memcmp(p, "ALARM ", 6) == 0) {
      unsigned h = 0, m = 0, w = 0;
      copyField(tmp, sizeof(tmp), p, l);
      if (sscanf(tmp, "ALARM %u:%u %u", &h, &m, &w) == 3 && h < 24 && m < 60 && w <= 127) {
        alarmH = (uint8_t)h; alarmM = (uint8_t)m; weekdays = (uint8_t)w;
      } else ok = false;
    } else if (l >= 4 && memcmp(p, "VOL ", 4) == 0) {
      int v = atoi(p + 4);
      if (v >= 0 && v <= 100) volume = (uint8_t)v;
    } else if (l >= 7 && memcmp(p, "SNOOZE ", 7) == 0) {
      unsigned a = 0, b = 0;
      copyField(tmp, sizeof(tmp), p, l);
      if (sscanf(tmp, "SNOOZE %u %u", &a, &b) == 2 && a <= 60 && b <= 5) {
        snoozeMin = (uint8_t)a; snoozeMax = (uint8_t)b;
      }
    } else if (l >= 6 && memcmp(p, "COUNT ", 6) == 0) {
      expectCount = atoi(p + 6);
    } else if (l == 3 && memcmp(p, "END", 3) == 0) {
      sawEnd = true;
      break;
    }
    p = next;
  }

  if (cur >= 0 && (!gotFront || !gotBack)) ok = false;
  valid = ok && sawMagic && sawEnd && count > 0 && expectCount == count && token[0] != 0 && date[0] != 0;
  if (!valid) count = 0;
  return valid;
}
