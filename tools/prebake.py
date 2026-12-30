# -*- coding: utf-8 -*-
"""预烘焙兜底词卡：从种子词库取固定 12 个词，用与服务器完全相同的渲染器生成词卡包，
写成固件可编译的 backup_pack.h。设备首次开机连不上服务器、或词库为空时使用。

用法: python tools/prebake.py [输出.h]
"""
import io
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "server"))

import render  # noqa: E402
import storage  # noqa: E402

BACKUP_WORDS = [
    "ability", "abandon", "absorb", "academic", "achieve", "adapt",
    "admire", "adopt", "advance", "advise", "affect", "annual",
]
BACKUP_TOKEN = "backup0000000001"
BACKUP_DATE = "2000-01-01"


def build_pack_text():
    rows = {}
    with io.open(storage.SEED_CSV, "r", encoding="utf-8-sig") as f:
        for word, phonetic, meaning, example in storage.parse_csv_text(f.read()):
            rows[word] = {"id": 0, "word": word, "phonetic": phonetic, "meaning": meaning, "example": example}
    cards, missing = [], []
    for i, w in enumerate(BACKUP_WORDS):
        if w not in rows:
            missing.append(w)
            continue
        cards.append({"position": i, "role": "new", "word": rows[w]})
    if missing:
        raise SystemExit("种子词库缺少兜底词：%s" % ", ".join(missing))
    session = {"date": BACKUP_DATE, "device_id": "backup", "token": BACKUP_TOKEN}
    settings = {"alarm_time": "07:00", "weekdays": 127, "volume": 60, "snooze_min": 5, "snooze_max": 2}
    return render.render_pack(session, cards, settings)


def cpp_escape(s):
    return s.replace("\\", "\\\\").replace('"', '\\"')


def header_text(pack):
    lines = pack.rstrip("\n").split("\n")
    out = [
        "// 自动生成，请勿手改：python tools/prebake.py",
        "// 兜底词卡包：12 个 CET-4 种子词，正面/背面均已按 SSD1306 页格式预渲染。",
        "#pragma once",
        "",
        "#define BACKUP_PACK_TOKEN \"%s\"" % BACKUP_TOKEN,
        "#define BACKUP_PACK_LINE_COUNT %d" % len(lines),
        "",
        "static const char* const BACKUP_PACK_LINES[BACKUP_PACK_LINE_COUNT] = {",
    ]
    for ln in lines:
        out.append('  "%s",' % cpp_escape(ln))
    out += ["};", ""]
    return "\n".join(out)


def main():
    dst = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "firmware", "morning_alarm", "backup_pack.h")
    pack = build_pack_text()
    with io.open(dst, "w", encoding="utf-8", newline="\n") as f:
        f.write(header_text(pack))
    print("已生成 %s：%d 行，包大小 %.1f KB" % (dst, len(pack.rstrip("\n").split("\n")), len(pack.encode("utf-8")) / 1024.0))


if __name__ == "__main__":
    main()
