# -*- coding: utf-8 -*-
"""把若干示例词卡渲染成一张对照图，用来肉眼检查 OLED 版式。
用法: python tools/preview.py [输出.png]
"""
import io
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "server"))

from PIL import Image  # noqa: E402
import render  # noqa: E402

SAMPLES = [
    dict(word="grasp", phonetic="", meaning="v. 抓住；理解 n. 掌握", example="She quickly grasped the main idea.",
         role="new", idx=1, total=10),
    dict(word="vocabulary", phonetic="/vəˈkæbjələri/", meaning="n. 词汇；词汇量", example="Reading widens your vocabulary.",
         role="new", idx=10, total=10),
    dict(word="abandon", phonetic="/əˈbændən/", meaning="v. 放弃；抛弃；遗弃", example="They had to abandon the plan.",
         role="review", idx=2, total=10),
    dict(word="concentrate", phonetic="/ˈkɒnsntreɪt/", meaning="v. 集中（注意力）；专心于；浓缩", example="",
         role="review", idx=3, total=10),
    dict(word="accommodation", phonetic="/əˌkɒməˈdeɪʃn/", meaning="n. 住处；住宿；和解", example="",
         role="bonus", idx=1, total=3),
    dict(word="especially", phonetic="/ɪˈspeʃəli/", meaning="adv. 尤其；特别；格外", example="", role="new", idx=4, total=10),
    dict(word="thorough", phonetic="/ˈθʌrə/", meaning="adj. 彻底的；周密的；详尽的", example="", role="review", idx=5, total=10),
    dict(word="sustainable", phonetic="/səˈsteɪnəbl/", meaning="adj. 可持续的；不破坏生态的", example="", role="new", idx=6, total=10),
]


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "tools", "_preview_sheet.png")
    scale, cw, ch = 3, 128 * 3, 64 * 3
    sheet = Image.new("RGB", (cw * 2 + 16, (ch + 8) * len(SAMPLES) - 8), (40, 40, 40))
    for r, s in enumerate(SAMPLES):
        for c, side in enumerate(("front", "back")):
            png = render.preview_png(s, s["role"], s["idx"], s["total"], side, scale=scale)
            sheet.paste(Image.open(io.BytesIO(png)), (c * (cw + 16), r * (ch + 8)))
    sheet.save(out)
    print("saved", out, sheet.size)


if __name__ == "__main__":
    main()
