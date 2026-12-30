#pragma once
// LittleFS 文件：/pack.txt 当天词卡包、/pending.txt 待回传结果队列、/state.bin 持久状态。
#include <Arduino.h>

namespace storage {

constexpr uint32_t STATE_MAGIC = 0x4D564333UL;  // "MVC3"

struct State {
  uint32_t magic;
  char doneDate[12];        // 已完成答题的本地日期 YYYY-MM-DD；空=从未完成
  uint32_t lastSyncEpoch;   // 上次成功 SNTP 校时的 epoch（秒）
};

bool begin();
bool exists(const char* path);
String readText(const char* path);                    // 读不到返回空串
bool writeTextAtomic(const char* path, const String& data);  // 先写 .tmp 再改名，防断电写坏
bool appendText(const char* path, const String& data);
bool removeFile(const char* path);

bool loadState(State& st);                            // 无文件/损坏 → 返回 false 并给默认值
void saveState(const State& st);

}  // namespace storage
