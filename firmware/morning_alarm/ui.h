#pragma once
// 应用入口：uiSetup() 在 setup() 中调用一次，此后由状态机接管（流程结束即进入深睡，不返回）。
void uiSetup();
void uiLoop();
