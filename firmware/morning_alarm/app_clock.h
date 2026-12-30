#pragma once
// 本地时间（CST-8）、下次闹钟计算、补响判断辅助。
#include <Arduino.h>
#include "pack.h"

namespace appclock {

constexpr uint32_t NO_ALARM = 0xFFFFFFFFUL;

struct DateTime {
  int year, mon, day, hh, mm, ss;
  int wday;  // 0=周日 1=周一 … 6=周六（同 struct tm）
};

bool timeValid();
int64_t nowEpoch();
DateTime local(int64_t epoch);
void dateFromEpoch(int64_t epoch, char out[12]);       // YYYY-MM-DD
int weekdayBit(int wday);                              // 周一=bit0 … 周日=bit6
int64_t todaysAlarm(const Pack& p, int64_t now);       // 今天的闹钟时刻（epoch，秒）；今天非响铃日也照算
uint32_t secondsUntilNextAlarm(const Pack& p, int64_t now);  // 严格晚于 now 的下一次响铃；无闹钟日返回 NO_ALARM

}  // namespace appclock
