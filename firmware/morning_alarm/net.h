#pragma once
// WiFi STA、SNTP 校时（CST-8）、HTTP GET/POST。
#include <Arduino.h>

namespace net {

bool wifiConnected();
bool connectWifi(uint32_t timeoutMs);
void wifiOff();
bool syncTime(uint32_t waitMs);            // configTzTime + 等 time() 有效；成功 true
int httpGet(const String& url, String& out, uint16_t timeoutMs);   // 返回 HTTP 状态码；连接失败为负
int httpPost(const String& url, const String& body, String& out, uint16_t timeoutMs);
String localIp();

}  // namespace net
