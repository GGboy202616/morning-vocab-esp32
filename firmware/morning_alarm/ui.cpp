// 晨读闹钟 · 主状态机
//   BOOT → (按需 WiFi：校时 / 补传 / 预取当天词卡) → [到点?] → RING → QUIZ → SUMMARY → DEEP SLEEP
//   没到点 → DEEP SLEEP（最多 30 分钟一段）→ 醒来再判断
#include <Arduino.h>
#include <stdarg.h>
#include <stdio.h>
#include <string.h>
#include <time.h>

#include "app_clock.h"
#include "backup_pack.h"
#include "buzzer.h"
#include "buttons.h"
#include "config.h"
#include "display.h"
#include "net.h"
#include "pack.h"
#include "storage.h"
#include "ui.h"

// ------------------------------------------------------------------ 全局对象
static Display s_disp;
static Buzzer s_buzzer;
static Buttons s_buttons;
static Pack s_pack;  // 约 50 KB，放在静态区
static storage::State s_state;
static uint32_t s_lastRingKey = 0xFFFFFFFFUL;

static const char* PENDING_PATH = "/pending.txt";
static const char* PACK_PATH = "/pack.txt";

// 深睡期间保持的 RTC 变量（上电清零）
RTC_DATA_ATTR static uint32_t g_rtcMagic = 0;
RTC_DATA_ATTR static uint32_t g_bootCount = 0;
RTC_DATA_ATTR static uint8_t g_snoozeUsed = 0;
RTC_DATA_ATTR static int64_t g_snoozeUntil = 0;
#define RTC_MAGIC 0x4D564333UL

static void logf_(const char* fmt, ...) {
  char buf[192];
  va_list ap;
  va_start(ap, fmt);
  vsnprintf(buf, sizeof(buf), fmt, ap);
  va_end(ap);
  Serial.println(buf);
}

static const char* wakeName(esp_sleep_wakeup_cause_t c) {
  switch (c) {
    case ESP_SLEEP_WAKEUP_TIMER: return "timer";
    case ESP_SLEEP_WAKEUP_UNDEFINED: return "power-on/reset";
    default: return "other";
  }
}

// ------------------------------------------------------------------ 深睡
static void deepSleepSeconds(uint32_t secs) {
  if (secs < 1) secs = 1;
  s_buzzer.stop();
  s_disp.power(false);
  net::wifiOff();
  logf_("[sleep] deep sleep %u s", (unsigned)secs);
  Serial.flush();
  esp_sleep_enable_timer_wakeup((uint64_t)secs * 1000000ULL);
  esp_deep_sleep_start();
}

// ------------------------------------------------------------------ 界面小工具
static void showStatus(const char* line1, const char* line2 = nullptr) {
  s_disp.power(true);
  s_disp.clear();
  size_t len = strlen(line1);
  if (len <= 10) {
    s_disp.textCentered(14, line1, 2);
  } else {
    s_disp.textCentered(18, line1, 1);
  }
  if (line2 && *line2) s_disp.textCentered(42, line2, 1);
  s_disp.show();
}

static void drawRingScreen(const appclock::DateTime& t, uint8_t snoozesLeft) {
  s_disp.power(true);
  s_disp.clear();
  s_disp.textCentered(0, "WAKE UP", 2);  // y 0..15
  char buf[20];
  snprintf(buf, sizeof(buf), "%02d:%02d", t.hh, t.mm);
  s_disp.textCentered(19, buf, 3);       // y 19..43
  s_disp.textCentered(45, "OK / AGAIN : start", 1);
  if (snoozesLeft > 0) {
    snprintf(buf, sizeof(buf), "SNOOZE +%um, left %u", (unsigned)s_pack.snoozeMin, (unsigned)snoozesLeft);
  } else {
    snprintf(buf, sizeof(buf), "SNOOZE used up");
  }
  s_disp.textCentered(55, buf, 1);
  s_disp.show();
}

struct QuizResult {
  uint8_t known = 0;
  uint8_t total = 0;
  uint8_t unknown = 0;
  uint8_t newCount = 0;
  uint8_t reviewCount = 0;
  uint32_t durationMs = 0;
  bool uploaded = false;
  bool backup = false;
};

static void drawSummary(const QuizResult& r, bool uploaded) {
  s_disp.power(true);
  s_disp.clear();
  s_disp.textCentered(2, "ALL DONE", 2);
  char buf[40];
  snprintf(buf, sizeof(buf), "Known %u / %u", (unsigned)r.known, (unsigned)r.total);
  s_disp.textCentered(23, buf, 1);
  uint32_t sec = r.durationMs / 1000;
  snprintf(buf, sizeof(buf), "Wrong %u  Time %02u:%02u", (unsigned)r.unknown, (unsigned)(sec / 60), (unsigned)(sec % 60));
  s_disp.textCentered(32, buf, 1);
  snprintf(buf, sizeof(buf), "New %u  Review %u", (unsigned)r.newCount, (unsigned)r.reviewCount);
  s_disp.textCentered(41, buf, 1);
  if (r.backup) {
    s_disp.textCentered(52, uploaded ? "Backup cards done" : "Offline: backup pack", 1);
  } else {
    s_disp.textCentered(52, uploaded ? "Saved to server" : "Offline: will sync", 1);
  }
  s_disp.show();
}

// ------------------------------------------------------------------ 词卡包 / 待传队列
static String packUrl() { return String(SERVER_URL) + "/api/session?device_id=" + DEVICE_ID; }
static String resultsUrl() { return String(SERVER_URL) + "/api/results"; }

static bool loadCachedPack() {
  String text = storage::readText(PACK_PATH);
  if (text.length() == 0) {
    s_pack.reset();
    return false;
  }
  bool ok = s_pack.parse(text.c_str(), text.length(), false);
  logf_("[pack] cache %s date=%s cards=%d token=%s", ok ? "ok" : "INVALID", s_pack.date, s_pack.count, s_pack.token);
  return ok;
}

static bool loadBackupPack() {
  String s;
  s.reserve(52000);
  for (int i = 0; i < BACKUP_PACK_LINE_COUNT; i++) {
    s += BACKUP_PACK_LINES[i];
    s += '\n';
  }
  bool ok = s_pack.parse(s.c_str(), s.length(), true);
  logf_("[pack] backup %s cards=%d", ok ? "ok" : "FAILED", s_pack.count);
  return ok;
}

static String extractToken(const String& batch) {
  int s = batch.indexOf("TOKEN ");
  if (s < 0) return String();
  int e = batch.indexOf('\n', s);
  String t = batch.substring(s + 6, e < 0 ? batch.length() : e);
  t.trim();
  return t;
}

// 把 /pending.txt 里的批次逐条 POST；成功（或服务器不认识该 token）即删除，网络失败保留剩余。
static bool flushPending() {
  if (!storage::exists(PENDING_PATH)) return true;
  String all = storage::readText(PENDING_PATH);
  int pos = 0;
  const int total = (int)all.length();
  while (pos < total) {
    int endIdx = all.indexOf("\nEND", pos);
    int cut;
    if (endIdx < 0) cut = total;
    else {
      cut = endIdx + 4;
      if (cut < total && all[cut] == '\r') cut++;
      if (cut < total && all[cut] == '\n') cut++;
    }
    String batch = all.substring(pos, cut);
    batch.trim();
    if (batch.length() == 0) { pos = cut; continue; }
    String out;
    int code = net::httpPost(resultsUrl(), batch + "\n", out, HTTP_READ_TIMEOUT_MS);
    out.trim();
    bool ok = (code == 200 && out.startsWith("OK"));
    logf_("[upload] token=%s -> HTTP %d %s", extractToken(batch).c_str(), code, out.c_str());
    if (ok || code == 404) {  // 404=服务器不认识该 token（如过期会话），丢弃以免堵队
      pos = cut;
      continue;
    }
    break;  // 网络/服务器错误：保留剩余批次，下次醒来再传
  }
  if (pos > 0) {
    String remaining = all.substring(pos);
    remaining.trim();
    if (remaining.length() == 0) storage::removeFile(PENDING_PATH);
    else storage::writeTextAtomic(PENDING_PATH, remaining + "\n");
  }
  return !storage::exists(PENDING_PATH);
}

// 确保 s_pack 是“今天的、来自服务器的”包；否则联网取；再不行用兜底包。返回 true=服务器包。
static bool ensurePackForToday(const String& today, bool showUi, bool force = false) {
  if (!force && s_pack.valid && !s_pack.backup && today == s_pack.date) return true;
  if (showUi) showStatus("Loading cards", "connecting WiFi...");
  if (net::connectWifi(WIFI_TIMEOUT_MS)) {
    if (showUi) showStatus("Loading cards", "fetching today's pack...");
    String body;
    int code = net::httpGet(packUrl(), body, HTTP_READ_TIMEOUT_MS);
    logf_("[pack] GET -> HTTP %d, %u bytes", code, (unsigned)body.length());
    if (code == 200 && body.startsWith("MAGIC VOCPACK 1")) {
      if (s_pack.parse(body.c_str(), body.length(), false) && today == s_pack.date) {
        if (!storage::writeTextAtomic(PACK_PATH, body)) logf_("[pack] warn: cache write failed");
        logf_("[pack] today's pack ready: %d cards token=%s", s_pack.count, s_pack.token);
        return true;
      }
      logf_("[pack] rejected (pack date=%s, today=%s)", s_pack.date, today.c_str());
    }
    flushPending();  // WiFi 已连上，顺手补传
  } else {
    logf_("[pack] wifi connect failed");
  }
  // 取包失败：若手里还有“今天的有效缓存/刚解析好的包”就继续用它，否则退回兜底包
  bool usable = s_pack.valid && !s_pack.backup && today == s_pack.date;
  if (!usable && loadCachedPack()) usable = s_pack.valid && !s_pack.backup && today == s_pack.date;
  if (usable) {
    logf_("[pack] fetch failed, keep cached pack for today (%d cards)", s_pack.count);
    return true;
  }
  if (showUi) showStatus("Offline: backup", "sync later when online");
  if (!loadBackupPack()) s_pack.reset();
  if (showUi) delay(1100);
  return false;
}

static bool loadAnyPack() {
  if (s_pack.valid) return true;
  if (loadCachedPack() && s_pack.valid) return true;
  if (loadBackupPack() && s_pack.valid) return true;
  s_pack.reset();  // 极端情况：连兜底包都坏了，仍保留出厂默认闹钟设置
  return false;
}

// ------------------------------------------------------------------ 答题
static void runQuiz(const char* today, QuizResult& out) {
  const uint8_t vol = s_pack.volume;
  struct QItem { uint8_t card; uint8_t round; };
  static QItem queue[QUIZ_QUEUE_CAP];
  struct Res { int32_t wordId; uint8_t known; uint32_t elapsed; uint8_t round; };
  static Res results[QUIZ_QUEUE_CAP];
  int head = 0, tail = 0, nres = 0;
  for (int i = 0; i < s_pack.count; i++) {
    queue[tail].card = (uint8_t)i;
    queue[tail].round = 0;
    tail++;
  }
  uint8_t known = 0, newCount = 0;
  for (int i = 0; i < s_pack.count; i++) {
    if (strcmp(s_pack.cards[i].role, "new") == 0) newCount++;
  }
  uint32_t quizStart = millis();
  s_disp.power(true);
  logf_("[quiz] start: %d cards (new=%u, backup=%d)", s_pack.count, (unsigned)newCount, (int)s_pack.backup);

  while (head < tail) {
    QItem it = queue[head++];
    PackCard& c = s_pack.cards[it.card];
    uint32_t shownAt = millis();

    // ---- 正面：单词 + 音标
    s_disp.drawBitmap(c.front);
    s_disp.show();
    s_buzzer.playTick(vol);
    s_buttons.flush();
    for (;;) {  // 等任意键翻面（贪睡键在这里也算“看释义”）
      s_buttons.update();
      s_buzzer.update();
      if (s_buttons.ok() || s_buttons.again() || s_buttons.snooze()) break;
      delay(5);
    }
    s_buttons.flush();

    // ---- 背面：释义；OK=认识，AGAIN=不认识
    s_disp.drawBitmap(c.back);
    s_disp.show();
    s_buzzer.playReveal(vol);
    uint32_t answerAt = millis();
    bool knownNow = false;
    for (;;) {
      s_buttons.update();
      s_buzzer.update();
      if (s_buttons.ok()) { knownNow = true; break; }
      if (s_buttons.again()) { knownNow = false; break; }
      if ((uint32_t)(millis() - answerAt) >= QUIZ_IDLE_TIMEOUT_MS) { knownNow = false; break; }
      delay(5);
    }
    uint32_t elapsed = millis() - shownAt;
    s_buttons.flush();

    results[nres].wordId = c.wordId;
    results[nres].known = knownNow ? 1 : 0;
    results[nres].elapsed = elapsed;
    results[nres].round = it.round;
    nres++;

    logf_("[quiz] card=%d round=%u -> %s (%lu ms)%s", (int)c.wordId, (unsigned)it.round, knownNow ? "KNOWN" : "AGAIN",
          (unsigned long)elapsed, (!knownNow && it.round < MAX_ROUND) ? " requeue" : "");

    if (it.round == 0 && knownNow) known++;
    if (!knownNow) {
      s_buzzer.playWrong(vol);
      if (it.round < MAX_ROUND && tail < QUIZ_QUEUE_CAP) {
        queue[tail].card = it.card;
        queue[tail].round = (uint8_t)(it.round + 1);  // 排到本轮末尾，之后补考
        tail++;
      }
      uint32_t t0 = millis();
      while ((uint32_t)(millis() - t0) < 280) {  // 让“不认识”提示音放完再出下一张
        s_buzzer.update();
        delay(5);
      }
    }
  }

  out.known = known;
  out.total = (uint8_t)s_pack.count;
  out.unknown = (uint8_t)(s_pack.count - known);
  out.newCount = newCount;
  out.reviewCount = (uint8_t)(s_pack.count - newCount);
  out.durationMs = millis() - quizStart;
  out.backup = s_pack.backup;
  out.uploaded = false;

  // 1) 结果先落盘（后面断电/断网也不丢）
  if (nres > 0) {
    String batch;
    batch.reserve((size_t)nres * 34 + 48);
    batch += "TOKEN ";
    batch += s_pack.token;
    batch += "\n";
    char line[56];
    for (int i = 0; i < nres; i++) {
      snprintf(line, sizeof(line), "RES %ld %u %lu %u\n", (long)results[i].wordId, (unsigned)results[i].known,
               (unsigned long)results[i].elapsed, (unsigned)results[i].round);
      batch += line;
    }
    batch += "END\n";
    if (!storage::appendText(PENDING_PATH, batch)) logf_("[quiz] ERROR: cannot write pending results");
  }

  // 2) 标记今天已完成，重置贪睡
  strncpy(s_state.doneDate, today, sizeof(s_state.doneDate) - 1);
  s_state.doneDate[sizeof(s_state.doneDate) - 1] = 0;
  storage::saveState(s_state);
  g_snoozeUsed = 0;
  g_snoozeUntil = 0;

  // 3) 尝试上传（WiFi 可能仍然连着，也可能需要重连）
  bool wifiOk = net::wifiConnected();
  if (!wifiOk) {
    showStatus("Uploading...", "connecting WiFi");
    wifiOk = net::connectWifi(5000);
  }
  if (wifiOk) out.uploaded = flushPending();
  out.uploaded = out.uploaded && !storage::exists(PENDING_PATH);
  logf_("[quiz] done: known=%u/%u, %lu ms, uploaded=%d", (unsigned)known, (unsigned)s_pack.count,
        (unsigned long)out.durationMs, (int)out.uploaded);
}

// ------------------------------------------------------------------ 响铃
static void runAlarmSession(const char* today) {
  // ---------- RING：响铃直到按键或超时 ----------
  g_snoozeUntil = 0;  // 已经到点响铃
  s_lastRingKey = 0xFFFFFFFFUL;
  s_buttons.flush();
  uint32_t ringStart = millis();
  s_buzzer.startAlarm(s_pack.volume);
  for (;;) {
    s_buttons.update();
    s_buzzer.update();
    int64_t now = appclock::nowEpoch();
    appclock::DateTime dt = appclock::local(now);
    uint8_t left = (g_snoozeUsed < s_pack.snoozeMax) ? (uint8_t)(s_pack.snoozeMax - g_snoozeUsed) : 0;
    uint32_t key = (uint32_t)(dt.hh * 60 + dt.mm) * 16u + left;
    if (key != s_lastRingKey) {
      s_lastRingKey = key;
      drawRingScreen(dt, left);
    }
    if (s_buttons.ok() || s_buttons.again()) break;
    if (s_buttons.snooze()) {
      if (left > 0 && s_pack.snoozeMin > 0) {
        g_snoozeUsed++;
        int64_t until = now + (int64_t)s_pack.snoozeMin * 60;
        g_snoozeUntil = until;
        s_buzzer.stop();
        logf_("[ring] snooze %u/%u, wake at +%u min", (unsigned)g_snoozeUsed, (unsigned)s_pack.snoozeMax,
              (unsigned)s_pack.snoozeMin);
        showStatus("Snoozing...", "see you soon");
        delay(450);
        deepSleepSeconds((uint32_t)(until - appclock::nowEpoch()));
        return;  // 不会到这里
      }
      // 贪睡次数用完：等同任意键，直接开始答题
      break;
    }
    if ((uint32_t)(millis() - ringStart) >= RING_AUTO_START_MS) {
      logf_("[ring] 120 s without input -> auto start quiz");
      break;
    }
    delay(5);
  }
  s_buzzer.stop();
  s_buttons.flush();
  s_disp.power(true);

  // ---------- 准备词卡 ----------
  ensurePackForToday(String(today), true);
  s_buzzer.playStart(s_pack.volume);
  delay(120);

  // ---------- QUIZ ----------
  QuizResult qr;
  runQuiz(today, qr);

  // ---------- SUMMARY ----------
  s_buzzer.playDone(s_pack.volume);
  drawSummary(qr, qr.uploaded);
  uint32_t t0 = millis();
  while ((uint32_t)(millis() - t0) < SUMMARY_SHOW_MS) {
    s_buzzer.update();
    delay(10);
  }
}

// ------------------------------------------------------------------ 每轮唤醒的主流程
static void runCycle() {
  // ----- 1. 贪睡等待中：直接睡到贪睡结束 -----
  int64_t now = appclock::nowEpoch();
  bool haveTime = appclock::timeValid();
  if (haveTime && g_snoozeUntil > now) {
    uint32_t secs = (uint32_t)(g_snoozeUntil - now);
    logf_("[cycle] snooze wait: sleep %u s", (unsigned)secs);
    deepSleepSeconds(secs);
    return;
  }

  // ----- 2. 按需联网：校时 / 补传 / 刷新当天词卡与设置 -----
  if (appclock::timeValid()) loadAnyPack();  // 先拿到调度视图（缓存包或兜底包），用于判断是否临近闹钟
  uint32_t waitPre = appclock::timeValid() ? appclock::secondsUntilNextAlarm(s_pack, now) : appclock::NO_ALARM;
  bool nearAlarm = (waitPre != appclock::NO_ALARM && waitPre <= FINAL_STRETCH_S);
  int64_t sinceSync = now - (int64_t)s_state.lastSyncEpoch;
  bool needTimeSync = !haveTime || sinceSync >= (int64_t)RESYNC_INTERVAL_S ||
                      (nearAlarm && sinceSync >= (int64_t)FINAL_STRETCH_RESYNC_S);
  bool hasPending = storage::exists(PENDING_PATH);
  if (needTimeSync || hasPending) {
    if (net::connectWifi(WIFI_TIMEOUT_MS)) {
      logf_("[net] wifi ok, ip=%s", net::localIp().c_str());
      if (needTimeSync) {
        bool synced = net::syncTime(haveTime ? 4500 : NTP_WAIT_MS);
        if (synced) {
          now = appclock::nowEpoch();
          s_state.lastSyncEpoch = (uint32_t)now;
          storage::saveState(s_state);
          haveTime = true;
          appclock::DateTime dt = appclock::local(now);
          logf_("[net] time synced: %04d-%02d-%02d %02d:%02d:%02d", dt.year, dt.mon, dt.day, dt.hh, dt.mm, dt.ss);
        } else {
          logf_("[net] NTP no reply");
        }
      }
      if (haveTime) {
        char today[12];
        appclock::dateFromEpoch(appclock::nowEpoch(), today);
        bool doneToday = (s_state.doneDate[0] != 0 && strcmp(s_state.doneDate, today) == 0);
        if (!doneToday) {
          // 每次校时醒来都重新拉一次“今天的包”：同一会话内容不变，但 ALARM/VOL/SNOOZE 等设置能及时更新，
          // 同时为可能断网的早晨准备好当天缓存。
          ensurePackForToday(String(today), false, true);
        }
        flushPending();
      }
      if (!hasPending && g_bootCount > 0) {
        // 没有待办时，后台醒来尽量快：只做了校时/预取
      }
    } else {
      logf_("[net] wifi connect failed (needTimeSync=%d pending=%d)", (int)needTimeSync, (int)hasPending);
    }
  }

  // ----- 3. 始终没有有效时间：不响铃，提示后重启重试 -----
  if (!haveTime || !appclock::timeValid()) {
    logf_("[cycle] no valid clock -> show help screen, retry in %u s", (unsigned)(REBOOT_RETRY_MS / 1000));
    showStatus("NO WIFI / CLOCK", "edit WiFi in config.h");
    delay(2500);
    showStatus("Retrying...", "check 2.4G WiFi & server");
    delay(REBOOT_RETRY_MS);
    ESP.restart();
  }

  // ----- 4. 判断今天是否到点（含贪睡后、断电补响窗口）-----
  now = appclock::nowEpoch();
  bool snoozeWake = false;
  if (g_snoozeUntil != 0 && now >= g_snoozeUntil) {  // 贪睡到点：无论当前是否落在补响窗口内，都要响
    snoozeWake = true;
    g_snoozeUntil = 0;
  }
  char today[12];
  appclock::dateFromEpoch(now, today);
  loadAnyPack();
  appclock::DateTime dt = appclock::local(now);
  bool weekdayOn = s_pack.weekdays != 0 && (s_pack.weekdays & appclock::weekdayBit(dt.wday)) != 0;
  bool alreadyDone = (s_state.doneDate[0] != 0 && strcmp(s_state.doneDate, today) == 0);
  int64_t sched = appclock::todaysAlarm(s_pack, now);
  bool due = false;
  if (snoozeWake && !alreadyDone) {
    due = true;
  } else if (weekdayOn && !alreadyDone) {
    if (now >= sched && now < sched + RING_WINDOW_S) {
      due = true;
    } else if (now < sched && sched - now <= EARLY_TOLERANCE_S) {
      delay((uint32_t)((sched - now) * 1000));  // 深睡计时提前几秒醒来：原地等到点
      now = appclock::nowEpoch();
      due = true;
    }
  }
  logf_("[cycle] now=%04d-%02d-%02d %02d:%02d:%02d wday=%d packDate=%s alarm=%02u:%02u mask=%u doneToday=%d due=%d",
        dt.year, dt.mon, dt.day, dt.hh, dt.mm, dt.ss, dt.wday, s_pack.valid ? s_pack.date : "-", (unsigned)s_pack.alarmH,
        (unsigned)s_pack.alarmM, (unsigned)s_pack.weekdays, (int)alreadyDone, (int)due);

  if (due) {
    runAlarmSession(today);
    now = appclock::nowEpoch();
    loadAnyPack();
  }

  // ----- 5. 睡到下一次闹钟：平时每段 ≤30 分钟；闹钟前 15 分钟改为每段 ≤4 分钟（及时应用网页端新设置）-----
  uint32_t wait = appclock::secondsUntilNextAlarm(s_pack, now);
  uint32_t sleepSecs;
  if (wait == appclock::NO_ALARM) {
    sleepSecs = CHUNK_SLEEP_S;
  } else if (wait > FINAL_STRETCH_S) {
    uint32_t toStretch = wait - FINAL_STRETCH_S;
    sleepSecs = (toStretch > CHUNK_SLEEP_S) ? CHUNK_SLEEP_S : toStretch;
  } else {
    sleepSecs = (wait > FINAL_STRETCH_CHUNK_S) ? FINAL_STRETCH_CHUNK_S : wait;
  }
  logf_("[cycle] next alarm in %s%u s -> sleep %u s", (wait == appclock::NO_ALARM) ? "NO_ALARM/" : "", (unsigned)wait,
        (unsigned)sleepSecs);
  deepSleepSeconds(sleepSecs);
}

// ------------------------------------------------------------------ 入口
void uiSetup() {
  Serial.begin(SERIAL_BAUD);
  delay(40);
  esp_sleep_wakeup_cause_t cause = esp_sleep_get_wakeup_cause();
  if (g_rtcMagic != RTC_MAGIC) {
    g_rtcMagic = RTC_MAGIC;
    g_bootCount = 0;
    g_snoozeUsed = 0;
    g_snoozeUntil = 0;
  }
  g_bootCount++;
  if (cause != ESP_SLEEP_WAKEUP_TIMER) {  // 上电/复位：贪睡计数清零
    g_snoozeUsed = 0;
    g_snoozeUntil = 0;
  }
  logf_("");
  logf_("==== MorningVocab fw %s | boot #%u | wake=%s ====", FW_VERSION, (unsigned)g_bootCount, wakeName(cause));

  bool dispOk = s_disp.begin();
  s_buttons.begin();
  s_buzzer.begin();
  bool fsOk = storage::begin();
  if (!storage::loadState(s_state)) {
    memset(&s_state, 0, sizeof(s_state));
    s_state.magic = storage::STATE_MAGIC;
  }
  logf_("[init] display=%s littlefs=%s doneDate=%s", dispOk ? "ok" : "NOT FOUND (check wiring 21/22)", fsOk ? "ok" : "FAIL",
        s_state.doneDate[0] ? s_state.doneDate : "-");

  runCycle();  // 正常不会返回
  deepSleepSeconds(60);
  while (true) delay(1000);
}

void uiLoop() { delay(1000); }
