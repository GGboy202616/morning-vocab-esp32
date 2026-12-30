#include "app_clock.h"
#include <stdio.h>
#include <string.h>
#include <time.h>

namespace appclock {

bool timeValid() { return time(nullptr) > 1700000000; }

int64_t nowEpoch() { return (int64_t)time(nullptr); }

DateTime local(int64_t epoch) {
  time_t e = (time_t)epoch;
  struct tm t;
  localtime_r(&e, &t);
  DateTime d;
  d.year = t.tm_year + 1900;
  d.mon = t.tm_mon + 1;
  d.day = t.tm_mday;
  d.hh = t.tm_hour;
  d.mm = t.tm_min;
  d.ss = t.tm_sec;
  d.wday = t.tm_wday;
  return d;
}

void dateFromEpoch(int64_t epoch, char out[12]) {
  DateTime d = local(epoch);
  snprintf(out, 12, "%04d-%02d-%02d", d.year, d.mon, d.day);
}

int weekdayBit(int wday) { return wday == 0 ? (1 << 6) : (1 << (wday - 1)); }

int64_t todaysAlarm(const Pack& p, int64_t now) {
  DateTime d = local(now);
  struct tm t;
  memset(&t, 0, sizeof(t));
  t.tm_year = d.year - 1900;
  t.tm_mon = d.mon - 1;
  t.tm_mday = d.day;
  t.tm_hour = p.alarmH;
  t.tm_min = p.alarmM;
  t.tm_sec = 0;
  t.tm_isdst = -1;
  return (int64_t)mktime(&t);
}

uint32_t secondsUntilNextAlarm(const Pack& p, int64_t now) {
  if (p.weekdays == 0) return NO_ALARM;
  int64_t base = todaysAlarm(p, now);
  for (int d = 0; d < 8; d++) {
    int64_t cand = base + (int64_t)d * 86400;
    if (cand <= now) continue;
    DateTime dt = local(cand);
    if (p.weekdays & weekdayBit(dt.wday)) return (uint32_t)(cand - now);
  }
  return NO_ALARM;
}

}  // namespace appclock
