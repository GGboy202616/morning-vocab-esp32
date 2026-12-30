#include "storage.h"
#include <LittleFS.h>
#include <string.h>

namespace storage {

bool begin() {
  // true = 首次使用/挂载失败时自动格式化（会清掉缓存与未上传结果，仅异常时发生）
  return LittleFS.begin(true);
}

bool exists(const char* path) { return LittleFS.exists(path); }

String readText(const char* path) {
  File f = LittleFS.open(path, "r");
  if (!f) return String();
  size_t sz = f.size();
  if (sz == 0 || sz > 128 * 1024) {
    f.close();
    return String();
  }
  String out;
  out.reserve(sz + 1);
  uint8_t chunk[512];
  while (f.available()) {
    size_t n = f.read(chunk, sizeof(chunk));
    if (n == 0) break;
    out.concat((const char*)chunk, n);
  }
  f.close();
  return out;
}

bool writeTextAtomic(const char* path, const String& data) {
  String tmp = String(path) + ".tmp";
  File f = LittleFS.open(tmp.c_str(), "w");
  if (!f) return false;
  size_t written = f.write((const uint8_t*)data.c_str(), data.length());
  f.flush();
  f.close();
  if (written != data.length()) {
    LittleFS.remove(tmp.c_str());
    return false;
  }
  if (LittleFS.exists(path)) LittleFS.remove(path);
  return LittleFS.rename(tmp.c_str(), path);
}

bool appendText(const char* path, const String& data) {
  File f = LittleFS.open(path, "a");
  if (!f) f = LittleFS.open(path, "w");
  if (!f) return false;
  size_t written = f.write((const uint8_t*)data.c_str(), data.length());
  f.flush();
  f.close();
  return written == data.length();
}

bool removeFile(const char* path) {
  if (!LittleFS.exists(path)) return true;
  return LittleFS.remove(path);
}

bool loadState(State& st) {
  memset(&st, 0, sizeof(st));
  File f = LittleFS.open("/state.bin", "r");
  if (f) {
    if (f.size() == sizeof(State)) f.read((uint8_t*)&st, sizeof(State));
    f.close();
  }
  if (st.magic != STATE_MAGIC) {
    memset(&st, 0, sizeof(st));
    st.magic = STATE_MAGIC;
    return false;
  }
  st.doneDate[11] = 0;
  return true;
}

void saveState(const State& st) {
  File f = LittleFS.open("/state.tmp", "w");
  if (!f) return;
  f.write((const uint8_t*)&st, sizeof(State));
  f.flush();
  f.close();
  if (LittleFS.exists("/state.bin")) LittleFS.remove("/state.bin");
  LittleFS.rename("/state.tmp", "/state.bin");
}

}  // namespace storage
