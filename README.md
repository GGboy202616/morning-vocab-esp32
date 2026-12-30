# 晨读闹钟 · ESP32 每日叫醒 + 背单词

床头小设备：每天定时响铃，**把当天的单词卡过完才安静**；认识 / 不认识自动回传到电脑上的词库服务，按间隔重复决定明天复习哪些词。电脑关机或断网时，用设备里缓存的词卡照常响铃、照常背，联网后自动补传。

```
[ESP32 + 0.96" OLED + 无源蜂鸣器 + 3 个按键] ── 2.4G WiFi / HTTP ──▶ [电脑: Python 词库服务 + SQLite + 网页后台]
                 床头，USB 5V 供电                                        选词 / 排期 / 渲染中文词卡位图 / 记录进度
```

![词卡正面/背面预览](docs/card_preview.png)

> 上图为服务器实际渲染的 OLED 画面（3 倍放大）。左列是卡片正面（单词 + 音标 + “按 OK 看释义”），右列是背面（释义 + 例句/提示）。中文全部由电脑端用系统中文字体渲染成 128×64 单色位图下发，固件不需要中文字库。

---

## 1. 目录结构

```
morning-vocab-esp32/
├─ README.md                    本文件
├─ start_server.bat             双击启动词库服务（Windows）
├─ docs/card_preview.png        词卡版式预览图
├─ server/
│  ├─ app.py                    HTTP 服务（Python 标准库 + Pillow，无其它依赖）
│  ├─ storage.py                SQLite 存储、设置、词库 CRUD、CSV 导入
│  ├─ srs.py                    选词、间隔重复排期、会话、结算、统计
│  ├─ render.py                 词卡位图渲染（Pillow）与 VOCPACK 1 词卡包生成
│  ├─ admin.html                单页网页后台
│  ├─ data/seed_cet4.csv        120 个 CET-4 种子词（word, phonetic, meaning, example）
│  ├─ data/vocab.db             首次启动自动生成
│  └─ tests/test_server.py      16 个单元/集成测试
├─ tools/
│  ├─ fake_device.py            仿真 ESP32：取包、解析、答题、回传（无硬件自测）
│  ├─ prebake.py                从种子词生成固件内置兜底词卡 backup_pack.h
│  └─ preview.py                生成词卡对照图
└─ firmware/morning_alarm/
   ├─ morning_alarm.ino         入口：setup() → uiSetup()
   ├─ config.h                  ★ WiFi / 服务器地址 / 引脚 / 所有可调参数
   ├─ ui.cpp                    主状态机：同步 → 响铃 → 答题 → 结算 → 深睡
   ├─ display.h/.cpp            SSD1306 最小驱动（I2C 400 kHz，1 KB 帧缓冲）
   ├─ sysfont.h                 5×7 英文点阵（仅系统界面用）
   ├─ buzzer.h/.cpp             LEDC PWM 无源蜂鸣器，非阻塞旋律
   ├─ buttons.h/.cpp            3 键消抖
   ├─ pack.h/.cpp               词卡包解析与校验
   ├─ storage.h/.cpp            LittleFS：词卡缓存 / 待传结果队列 / 完成状态
   ├─ net.h/.cpp                WiFi、SNTP(CST-8)、HTTP GET/POST
   ├─ app_clock.h/.cpp          本地时间、下次闹钟计算
   └─ backup_pack.h             自动生成：12 个词的兜底词卡包（离线首启可用）
```

---

## 2. 硬件清单与接线

| 器件 | 默认规格 | 接法 |
|---|---|---|
| 主控 | ESP32-WROOM-32 DevKit（30/38 pin） | USB 5V 供电 + 可传数据的 USB 线 |
| 屏幕 | 0.96" SSD1306 I2C OLED 128×64（4 针） | VCC→**3V3**，GND→GND，SDA→GPIO21，SCL→GPIO22（地址 0x3C） |
| 发声 | 无源蜂鸣器 3.3V（或带三极管驱动的模块） | GPIO27→100Ω→蜂鸣器 +，−→GND |
| 按键 ×3 | 6×6 轻触按键 | OK→GPIO32，AGAIN→GPIO33，SNOOZE→GPIO25；每个按键另一端接 GND（内部上拉，低有效） |
| 其它 | 面包板、杜邦线、USB 电源适配器 5V/1A | — |

```
                 ESP32 DevKit                         SSD1306 OLED
               ┌──────────────┐                   ┌────────────────┐
   3V3 ────────┤ 3V3      GND ├──────── GND ──────┤ GND        VCC ├── (3V3)
   GND ────────┤ GND      G21 ├────────────────────┤ SDA        SCL ├──── GPIO22
               │          G27 ├──[100Ω]──(+)蜂鸣器 ┤                │
               │          G32 ├──┐                  └────────────────┘
               │          G33 ├──┤  三个按键另一端全部接 GND
               │          G25 ├──┘
               └──────────────┘
```

- 有源蜂鸣器（给电就响的两位/三位模块）不支持 PWM 旋律：把 `config.h` 的 `PIN_BUZZER` 换成模块信号脚后，仅 `HIGH/LOW` 也能响，但只会发出单音。推荐用无源蜂鸣器或“低电平触发”的无源模块。
- 不同屏幕若是 SSD1309/1.3 寸，一般同指令兼容；若是 SH1106（常见 1.3 寸）列地址需要 +2 偏移，本驱动未适配。
- 引脚都避开了启动配置脚（0/2/12/15），可放心使用内部上拉。

---

## 3. 第一步：启动电脑端词库服务

要求：Python 3.9+ 与 Pillow（开发与自测环境为 Python 3.10.4、Pillow 12.2.0）。没装的话：`pip install pillow`。

```bat
cd /d morning-vocab-esp32
python server\app.py --host 0.0.0.0 --port 8080
```

或双击 `start_server.bat`。启动后终端会打印：

```
晨读闹钟 · 词库服务已启动
  数据库    : ...\server\data\vocab.db
  后台网页  : http://127.0.0.1:8080/
  ESP32 地址: http://192.168.1.100:8080/   (把 config.h 的 SERVER_URL 填成这个)
```

- **首次启动**自动建库并导入 120 个种子词。
- 电脑和设备必须在同一路由器/热点下；**不需要外网**（设备校时用的 NTP 需要能访问外网；完全离线时设备沿用内部 RTC 走时，只要开机后成功校时过一次即可）。
- **Windows 防火墙**首次会弹“是否允许 Python 访问网络”，勾选“专用网络”并允许；没弹或点错了，用管理员 PowerShell 补一条：`netsh advfirewall firewall add rule name="MorningVocab 8080" dir=in action=allow protocol=TCP localport=8080 profile=private`。
- 电脑 IP 建议在路由器里做 DHCP 静态绑定，否则换 IP 后要改 `config.h` 的 `SERVER_URL` 重新烧录（见故障排查）。
- 后台网页：本机打开 `http://127.0.0.1:8080/`；手机在同一 WiFi 下打开 `http://<电脑IP>:8080/`。
- 服务只在家庭局域网使用、无登录鉴权，**不要做端口映射暴露到公网**。

---

## 4. 第二步：配置并烧录 ESP32

### 4.1 改 `firmware/morning_alarm/config.h`（只有三项必改）

```cpp
#define WIFI_SSID "你的2.4G WiFi名称"
#define WIFI_PASS "WiFi密码"
#define SERVER_URL "http://192.168.1.100:8080"   // 照抄服务端启动时打印的 “ESP32 地址”
#define DEVICE_ID "dev1"
```

其余默认：闹钟 07:00、每天响、音量 60%。这些默认值只在设备从未取到过服务器词卡包时使用；一旦联网，以网页后台设置为准（见第 6 节）。

### 4.2 烧录

开发环境：Arduino IDE 2（内置 arduino-cli 1.3.x）或独立 arduino-cli，加 ESP32 Arduino 核心 2.0.9（Windows 默认装在 `%LOCALAPPDATA%\Arduino15`）。ESP32 用**可传数据的 USB 线**插到电脑后：

```bash
CLI="/c/Program Files/Arduino IDE/resources/app/lib/backend/resources/arduino-cli.exe"
"$CLI" board list                                   # 看端口，如 COM3
"$CLI" compile --fqbn esp32:esp32:esp32 firmware/morning_alarm
"$CLI" upload -p COM3 --fqbn esp32:esp32:esp32 firmware/morning_alarm
"$CLI" monitor -p COM3 -c baudrate=115200           # 或 Arduino IDE 串口监视器 115200
```

- 也可以用 Arduino IDE 打开 `firmware/morning_alarm/morning_alarm.ino`，开发板选 “ESP32 Dev Module”，直接点上传。
- 找不到端口：装 CH340 或 CP2102 驱动；上传时卡在 `Connecting...` 就按住板子 BOOT 键再点上传、看到开始写入后松开。Linux 下需要把用户加入 `dialout` 组。
- 编译占用（arduino-cli 实测）：Flash `1,025,365` 字节（78%），全局变量 `98,520` 字节（30%）。

### 4.3 上电后串口应看到（115200）

```
==== MorningVocab fw 1.0.0 | boot #1 | wake=power-on/reset ====
[init] display=ok littlefs=ok doneDate=-
[net] wifi ok, ip=192.168.1.57
[net] time synced: 2026-12-30 17:10:02
[pack] GET -> HTTP 200, 16582 bytes
[pack] today's pack ready: 4 cards token=027aaf8268bc4c89
[cycle] next alarm in 71100 s -> sleep 1800 s
[sleep] deep sleep 1800 s
```

之后设备每 30 分钟自动醒来校时、刷新当天词卡与设置，再继续深睡；屏幕与 WiFi 在深睡时关闭。

---

## 5. 第三步：验收（先把闹钟设到 2 分钟后）

1. 打开网页后台 `http://127.0.0.1:8080/`，把“起床时间”改成**当前时间 + 2 分钟**，勾选今天星期，点“保存设置”。
2. 设备平时每 ≤30 分钟醒来一次；想立刻生效：按一下板子上的 **EN/RST 复位键**（模拟断电重启）。串口会显示它重新校时、取包，并算出离闹钟的秒数。
3. 到点应听到上行三音旋律循环、屏幕显示 `WAKE UP`、当前时间、`OK / AGAIN : start`、`SNOOZE +5m, left 2`：
   - 按 **SNOOZE**：停铃、显示 `Snoozing...`、深睡 5 分钟后再响（最多 2 次，之后该键等同开始答题）。
   - 按 **OK** 或 **AGAIN**（任意键）：停铃，进入背词。120 秒无人按键也会自动停铃并直接进入第一张卡。
4. 背词：正面显示单词+音标 → 按任意键翻面（`叮`一声）→ 背面显示中文释义 → 按 **OK = 认识** 进下一张；按 **AGAIN = 不认识**（低音提示），这张卡排到本轮末尾，之后补考，最多补考 2 轮。
5. 全部过完显示 `ALL DONE`、`Known 3 / 4`、`Wrong 1  Time 01:23`、`New 4  Review 0`、`Saved to server`（离线时显示 `Offline: will sync`），随后深睡。
6. 刷新网页：今日进度显示“已完成 ✓”、每张卡的“认识/不认识 · 补考次数 · 用时”，Box 分布里答对的词进了 Box 1、答错的留在 Box 0。第二天（日期变了）这些词会作为“到期复习”重新出现。
7. 验收完把闹钟改回 07:00 并保存即可；拔掉 USB 线，插到床头的 5V 充电器上。

### 按键速查

| 界面 | OK（GPIO32） | AGAIN（GPIO33） | SNOOZE（GPIO25） |
|---|---|---|---|
| 响铃 | 停铃开始背词 | 停铃开始背词 | 贪睡 +5 分钟（有次数时），否则等同开始背词 |
| 卡片正面 | 翻面看释义 | 翻面看释义 | 翻面看释义 |
| 卡片背面 | 认识 → 下一张 | 不认识 → 本轮末尾补考 | 忽略 |
| 全部完成 | 忽略 | 忽略 | 忽略 |

---

## 6. 网页后台用法（`/`）

- **闹钟与学习设置**：起床时间、响铃日（周一…周日）、每日新词（默认 4，硬上限：新词不会为了凑数超过它）、一次最多几张卡（默认 10，上限 24）、贪睡分钟/次数、音量。保存后设备在下一次联网醒来时生效：平时最迟 30 分钟；**闹钟前 15 分钟设备每 4 分钟刷新一次**，所以临时把闹钟往后/往前挪几分钟也会及时生效（设备离线时沿用缓存包里的旧闹钟）。
- **今日进度**：状态、认识/总数、用时、今日每张卡的角色与结果、近 7 天完成情况、各 Box 词数、到期复习数/待学新词数；右上角显示设备上次联网时间与 IP。
- **词库**：添加/编辑/删除词条（单词、音标、释义、例句）；搜索；每个词可点“预览/背面”查看 OLED 实际显示效果（新窗口 PNG）。
- **批量导入 CSV**：表头可选，逗号分隔，列顺序 `word,phonetic,meaning,example`（至少 word 与 meaning；2 列时按 `word,meaning`；3 列时按 `word,phonetic,meaning`）。重复单词跳过，返回新增/跳过计数与错误行。字段内不要出现英文逗号，用中文逗号/分号。
- **关于种子词库**：120 个 CET-4 高频词（含英式音标、精简中文释义与例句）。想换成自己的词书：在网页里批量导入或直接替换 `server/data/seed_cet4.csv` 后删除 `vocab.db` 重启（注意会清空学习记录）。

### 间隔重复规则（Leitner 变体）

- 新词 `box=0, reviews=0`。首次作答后 `reviews+1`，之后算复习词。
- 认识：`box = min(box+1, 6)`，下次到期 = 今天 + `[1, 2, 4, 7, 15, 30]` 天（对应 box 1…6）。
- 不认识：`box = 0`，明天到期，`lapses+1`（当天补考答对也按“不认识”结算，补考只是当天多练几遍）。
- 每日选词（按设备本地日期）：到期复习 = `reviews>0 且 due_date<=今天`，按到期日升序；新词取 `daily_new` 个。先给新词留名额，复习最多取 `session_size − 新词数` 个，超出部分顺延到以后。两者都没有时，取最弱的 3 个已学词作“巩固卡”；词库为空则设备用内置兜底包。顺序按日期做种子的确定性洗牌，有复习词时第一张固定为复习词。
- 一天只结算一次；重复上传的结果按 `(token, word_id, round)` 幂等忽略。

---

## 7. 设备行为细节

### 时间线
1. **深睡**：平时每段 ≤30 分钟醒来一次（同时校时、刷新包、补传）；距闹钟 15 分钟进入精细阶段，每段 ≤4 分钟；离闹钟不足 4 分钟就直接睡到点。
2. **到点响铃**：旋律循环；`SNOOZE` 贪睡（停铃 → 深睡到点 → 再响）；`OK/AGAIN` 开始背词；120 秒无操作自动停铃并进入第一张卡。
3. **背词**：正面 → 翻面 → 认识/不认识；不认识的卡本轮末尾补考，最多 2 轮（round 1、2）；背面 60 秒无操作按“不认识”处理，避免卡死。
4. **结算**：结果先追加写入 `/pending.txt`，再标记 `/state.bin` 今日完成，然后尝试上传；随后 `Saved to server` / `Offline: will sync`，约 7 秒后深睡到下一次闹钟。

### 断电、断网、各种意外
| 场景 | 设备行为 |
|---|---|
| WiFi 断 / 路由器重启 / 电脑关机 | 用内部 RTC 走时，到点照常响铃；用当天缓存包（没有则用内置 12 词兜底包）；结果进 `/pending.txt`，之后任何一次联网醒来先补传，再继续睡 |
| 第一次开机就没网 / 从未校时成功 | **不响铃**：屏幕循环显示 `NO WIFI / CLOCK`、`Retrying...`，每 15 秒重启重试；联网校时成功后才工作 |
| 睡觉时断电，闹钟过后才来电 | 上电校时后：若今天是响铃日、今天尚未完成、且闹钟时刻过去不到 60 分钟 → 立即响铃（补响）；超过 60 分钟则等下一次 |
| 同一天已完成，之后断电重启 | `/state.bin` 记着今天完成日期，不会二次响铃 |
| 贪睡跨过 60 分钟补响窗口，或跨过午夜 | 贪睡到点一律直接响铃（贪睡标记在 RTC 内存里，深睡保持；断电或按 RST 清零） |
| 词卡包损坏 / 截断 / 日期不是今天 | 取包失败自动回退当天有效缓存，再不行用内置兜底包；兜底包的作答不进入排期（服务器对兜底 token 直接回 `OK 0 0`，不污染统计） |
| 重复/迟到上传 | 结果表唯一约束幂等；服务器不认识 token 的批次（404）设备直接丢弃，不会堵住后面的队列 |
| 按键抖动 / 连按 | 40 ms 消抖 + 只在按下沿产生一次事件；翻面瞬间会清掉残留事件 |
| 闹钟时间在网页端改了 | 见第 6 节：平时 ≤30 分钟生效，闹钟前 15 分钟 ≤4 分钟生效；离线时沿用缓存 |
| 周几掩码全不勾 | 设备只做每 30 分钟的后台同步，不再响铃 |
| 时区 | 固定 `CST-8`（北京时间，无夏令时），跨日按本地日期 |

### 内存与耗电
- 固件静态变量约 98 KB（主要是 24 张卡的位图缓冲 50 KB + WiFi 栈），取包时堆上有约 50 KB 临时字符串，余量充足。
- 开发板深睡电流约 10–20 mA（板载 LDO/电源灯耗电），USB 供电无需考虑续航。

---

## 8. 词卡包协议（VOCPACK 1，纯文本行，便于抓包调试）

`GET /api/session?device_id=dev1` 返回（`EMPTY` 表示词库为空）：

```
MAGIC VOCPACK 1
DATE 2026-12-30
DEVICE dev1
TOKEN 027aaf8268bc4c89
ALARM 07:00 127
VOL 60
SNOOZE 5 2
COUNT 4
CARD 12 new
FRONT <2048 个十六进制字符 = 1024 字节位图>
BACK  <2048 个十六进制字符>
...（每张卡 3 行）
END
```

- 位图 = SSD1306 显存页格式：8 页 × 128 列，`byte = 列(0..127) + 页(0..7)×128`，bit0 为页内最上一行。
- `ALARM HH:MM MASK`：`MASK` bit0=周一 … bit6=周日。`VOL` 0–100。`SNOOZE 分钟 次数`。
- 结果回传 `POST /api/results`（`text/plain`）：`TOKEN <token>` 一行，随后每张卡每次作答一行 `RES <word_id> <known 0|1> <elapsed_ms> <round>`；返回 `OK <首答认识数> <总卡数>`。

### 其它接口
| 方法 路径 | 说明 |
|---|---|
| `GET /api/health` | `ok` |
| `GET /api/session?device_id=dev1` | 词卡包（同设备同日期复用同一会话/token） |
| `POST /api/results` | 回传结果（幂等） |
| `GET/POST /api/words`、`PUT/DELETE /api/words/<id>` | 词库增删改查 |
| `POST /api/words/import` | JSON `{"csv": "..."}` 批量导入 |
| `GET /api/stats`、`GET/POST /api/settings` | 统计与设置 |
| `GET /api/preview/<id>?side=front\|back&role=review&idx=2&total=10` | 词卡 PNG 预览 |

---

## 9. 无硬件自测（本机已跑通）

```bash
cd morning-vocab-esp32

# 16 个单元/集成测试：排期阶梯、选词、补考不改首答、幂等、词卡包协议、HTTP 全流程、CSV 导入、设置校验
python -m unittest discover -s server/tests -v

# 改过渲染/词库后重新生成固件兜底词卡（48.4 KB，12 个词）
python tools/prebake.py

# 看一眼词卡版式（输出 docs/card_preview.png）
python tools/preview.py

# 端到端仿真：先起服务，再让“假 ESP32”取包、答题（每 3 张故意错 1 张→触发补考）、回传两次验证幂等
python server/app.py --host 127.0.0.1 --port 8080
python tools/fake_device.py --url http://127.0.0.1:8080 --device-id dev1 --fail-every 3
# 其它模式： --dry-run 只看包结构；--close-early 只答前 3 张（模拟中途断电）
```

实测结果（2026-12-30）：`Ran 16 tests ... OK`；固件 `esp32:esp32:esp32` 编译通过；仿真设备首轮 4 张卡、1 次补考，回传 `OK 3 4`，重复回传仍为 `OK 3 4`，Box 分布 `{0:117, 1:3}`。

> 尚未做的验证：真实 ESP32 上的烧录与实机按键/响铃测试（写这份代码时板子还没插到电脑上）。实机验收请按第 5 节逐条走一遍。

---

## 10. 故障排查

| 现象 | 检查 |
|---|---|
| 串口完全没有输出 | 数据线是否只能充电；波特率 115200；按一下 EN/RST；`arduino-cli board list` 是否看到端口 |
| `[init] display=NOT FOUND` | OLED 四根线；VCC 是否接 3V3；SDA=21/SCL=22；模块地址多为 0x3C（少数 0x3D，改 `OLED_I2C_ADDR`） |
| 屏幕一直 `NO WIFI / CLOCK` | WiFi 必须是 2.4 GHz；SSID/密码是否含转义字符；路由器是否开了 AP 隔离；串口看 `[net] wifi connect failed` |
| WiFi 连上但取不到包 | `SERVER_URL` 是否为电脑当前局域网 IP 和端口；电脑防火墙是否放行 8080；浏览器从手机打开 `http://<电脑IP>:8080/api/health` 应显示 `ok`；串口 `[pack] GET -> HTTP ...` |
| 到了点不响 | 网页后台今天是否勾选为响铃日、闹钟时间是否正确；今天是否已经完成过（`/state.bin` 的 doneDate，可在后台看“今日进度 已完成”）；响铃日后台改完是否已等设备醒来刷新；音量是否为 0；无源/有源蜂鸣器是否接对；串口日志 `[cycle] ... due=1` 是否出现 |
| 响铃但没有声音/只有咔哒声 | 大概率是**有源**蜂鸣器（内部有振荡器，不支持 PWM 旋律）或接反；或 `VOL` 太低；可把音量调到 80 试 |
| 电脑 IP 变了 | 路由器里绑定静态 IP；或 Windows 里 `ipconfig` 看新 IP 后改 `config.h` 的 `SERVER_URL` 重新烧录。设备每次唤醒读串口日志 `[pack] GET -> HTTP -1` 即表示连不上 |
| 按键没反应/乱跳 | 按键是否一端 GPIO 一端 GND；是否用了 GPIO34–39（输入脚无内部上拉）；线太长可把 `BTN_DEBOUNCE_MS` 加到 60 |
| 网页打不开或样式/数据不刷新 | 强制刷新（Ctrl+F5）；看 `python server/app.py` 终端是否有 500 堆栈；`vocab.db` 是否被占用 |
| 渲染报 `找不到中文字体` | 装微软雅黑/Noto Sans SC，或把字体路径加入 `server/render.py` 的 `_FONT_DIRS`；音标用 `segoeui.ttf`/`arial.ttf`，Linux 下装 `fonts-dejavu-core` 或把含 IPA 的字体放进候选 |

---

## 11. 后续可以加的东西

- 换 1.3"/1.54" 屏或 TFT 彩屏：只改 `display.cpp` 的刷屏函数与 `render.py` 的尺寸/版式。
- 用 MAX98357A I2S 功放 + 小喇叭代替蜂鸣器：把 `buzzer.cpp` 换成 I2S 播放 PCM 提示音。
- 网页端增加“立即响铃测试卷”“暂停学习 N 天”“多设备/多人各自词库”。
- 导入现成词书：把词表整理成 `word,phonetic,meaning,example` 的 CSV，在后台批量导入即可。

---

## 许可证

本项目采用 [MIT 许可证](LICENSE) 开源，欢迎 Issue / PR。词库为常见 CET-4 词汇的简明释义与自编例句，可按需替换为你自己的词表。
