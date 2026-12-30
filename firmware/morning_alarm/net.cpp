#include "net.h"
#include "config.h"
#include <HTTPClient.h>
#include <WiFi.h>
#include <time.h>

namespace net {

bool wifiConnected() { return WiFi.status() == WL_CONNECTED; }

bool connectWifi(uint32_t timeoutMs) {
  if (WiFi.status() == WL_CONNECTED) return true;
  WiFi.persistent(false);
  WiFi.mode(WIFI_STA);
  WiFi.setSleep(true);
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  uint32_t t0 = millis();
  while (WiFi.status() != WL_CONNECTED && (uint32_t)(millis() - t0) < timeoutMs) {
    delay(50);
  }
  return WiFi.status() == WL_CONNECTED;
}

void wifiOff() {
  if (WiFi.getMode() == WIFI_OFF) return;
  WiFi.disconnect(true);
  WiFi.mode(WIFI_OFF);
}

bool syncTime(uint32_t waitMs) {
  // 中国标准时间 UTC+8（无夏令时）；三个 NTP 源任意一个通即可
  configTzTime("CST-8", "ntp.aliyun.com", "ntp.tencent.com", "pool.ntp.org");
  uint32_t t0 = millis();
  while ((uint32_t)(millis() - t0) < waitMs) {
    time_t now = time(nullptr);
    if (now > 1700000000) {
      delay(60);
      return true;
    }
    delay(100);
  }
  return false;
}

int httpGet(const String& url, String& out, uint16_t timeoutMs) {
  out = "";
  HTTPClient http;
  http.setConnectTimeout(HTTP_CONNECT_TIMEOUT_MS);
  http.setTimeout(timeoutMs);
  http.setFollowRedirects(HTTPC_DISABLE_FOLLOW_REDIRECTS);
  if (!http.begin(url)) return -1;
  int code = http.GET();
  if (code > 0) out = http.getString();
  http.end();
  return code;
}

int httpPost(const String& url, const String& body, String& out, uint16_t timeoutMs) {
  out = "";
  HTTPClient http;
  http.setConnectTimeout(HTTP_CONNECT_TIMEOUT_MS);
  http.setTimeout(timeoutMs);
  http.setFollowRedirects(HTTPC_DISABLE_FOLLOW_REDIRECTS);
  if (!http.begin(url)) return -1;
  http.addHeader("Content-Type", "text/plain; charset=utf-8");
  int code = http.POST((uint8_t*)body.c_str(), body.length());
  if (code > 0) out = http.getString();
  http.end();
  return code;
}

String localIp() { return WiFi.localIP().toString(); }

}  // namespace net
