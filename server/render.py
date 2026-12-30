# -*- coding: utf-8 -*-
"""把词条渲染成 128x64 单色词卡位图（SSD1306 页格式），并生成下发用的词卡包文本。"""
import io
import os
import re
from functools import lru_cache

from PIL import Image, ImageDraw, ImageFont

W, H = 128, 64
PAGES = H // 8
BITMAP_BYTES = W * PAGES  # 1024

ROLE_TAG = {"new": "今日新词", "review": "今日复习", "bonus": "巩固复习"}

# 字体候选：优先 Windows 自带字体，其次常见 Linux/macOS 路径
_FONT_DIRS = [
    "C:/Windows/Fonts/", "/usr/share/fonts/truetype/msttcorefonts/", "/usr/share/fonts/opentype/noto/",
    "/usr/share/fonts/truetype/noto/", "/usr/share/fonts/truetype/dejavu/", "/System/Library/Fonts/",
    "/Library/Fonts/",
]
_CANDIDATES = {
    "latb": ["arialbd.ttf", "segoeuib.ttf", "DejaVuSans-Bold.ttf", "LiberationSans-Bold.ttf", "Arial Bold.ttf"],
    "lat": ["arial.ttf", "segoeui.ttf", "DejaVuSans.ttf", "LiberationSans-Regular.ttf"],
    "ipa": ["segoeui.ttf", "arial.ttf", "DejaVuSans.ttf", "LiberationSans-Regular.ttf", "NotoSans-Regular.ttf"],
    "cjk": ["msyh.ttc", "NotoSansSC-VF.ttf", "NotoSansCJK-Regular.ttc", "Deng.ttf", "simhei.ttf", "simsun.ttc",
            "wqy-microhei.ttc", "PingFang.ttc", "STHeiti Light.ttc"],
    "cjkb": ["msyhbd.ttc", "msyh.ttc", "NotoSansSC-VF.ttf", "NotoSansCJK-Bold.ttc", "Dengb.ttf", "simhei.ttf", "PingFang.ttc"],
}


@lru_cache(maxsize=None)
def _resolve(kind):
    for d in _FONT_DIRS:
        for name in _CANDIDATES[kind]:
            p = os.path.join(d, name)
            if os.path.exists(p):
                return p
    # 最后手段：Pillow 自带字体（无中文，但至少不崩）
    if kind in ("latb", "lat"):
        try:
            return ImageFont.load_default(size=20).path
        except Exception:  # noqa: BLE001
            return None
    raise RuntimeError("找不到中文字体：请安装微软雅黑/Noto Sans SC/文泉驿，或在 render._FONT_DIRS 中加入字体目录")


@lru_cache(maxsize=None)
def font(kind, size):
    path = _resolve(kind)
    if path:
        try:
            return ImageFont.truetype(path, size)
        except Exception:  # noqa: BLE001
            pass
    return ImageFont.load_default()


def _metrics(d, s, f):
    b = d.textbbox((0, 0), s, font=f)
    return b[2] - b[0], b[3] - b[1], b[0], b[1]


def _put(d, s, f, left, top):
    """以墨迹左上角 (left, top) 绘制，返回 (宽, 高)。"""
    w, h, ox, oy = _metrics(d, s, f)
    d.text((left - ox, top - oy), s, font=f, fill=1)
    return w, h


def _put_centered(d, s, f, cx, top):
    w, h, _, _ = _metrics(d, s, f)
    return _put(d, s, f, int(cx - w / 2), top)


def _put_right(d, s, f, right, top):
    w, h, _, _ = _metrics(d, s, f)
    return _put(d, s, f, right - w, top)


def ellipsize(d, s, f, max_w):
    if d.textlength(s, font=f) <= max_w:
        return s
    s = s.rstrip()
    while len(s) > 1 and d.textlength(s + "…", font=f) > max_w:
        s = s[:-1]
    return s.rstrip() + "…"


_TOKEN_RE = re.compile(r"[A-Za-z0-9'’\-\.]+|\s+|.")
_NO_LINE_START = set("；，。、：？！）】》”’…;,.!?:)]")
_NO_LINE_END = set("（(【《“‘[")


def _units(text):
    """切成不可再分的排版单元：句读粘前字、左括号粘后字、英文单词不拆、空格跟在前一单元后。"""
    units = []
    for tok in _TOKEN_RE.findall(text or ""):
        if tok.isspace():
            if units and not units[-1].endswith(" "):
                units[-1] += " "
        elif tok in _NO_LINE_START and units:
            units[-1] = units[-1].rstrip() + tok
        elif units and units[-1].rstrip() and units[-1].rstrip()[-1] in _NO_LINE_END:
            units[-1] += tok
        else:
            units.append(tok)
    return units


def wrap_text(d, text, f, max_w):
    """中英混排贪心折行；单元整体不拆，因此不会以标点开头，也不会超出 max_w（单个超长英文词除外，硬拆）。"""
    lines, cur = [], ""
    for unit in _units(text):
        cand = cur + unit
        if d.textlength(cand.rstrip(), font=f) <= max_w:
            cur = cand
            continue
        if cur.strip():
            lines.append(cur.rstrip())
        cur = unit.lstrip()
        while len(cur) > 1 and d.textlength(cur.rstrip(), font=f) > max_w and " " not in cur.rstrip():
            cut = len(cur) - 1
            while cut > 1 and d.textlength(cur[:cut], font=f) > max_w:
                cut -= 1
            lines.append(cur[:cut])
            cur = cur[cut:]
    if cur.strip():
        lines.append(cur.rstrip())
    return lines or [""]


def _fit_width(d, s, kind, sizes, max_w, min_size=None):
    """返回第一个能放下的字号与字体。"""
    for size in sizes:
        f = font(kind, size)
        if d.textlength(s, font=f) <= max_w:
            return size, f
    return sizes[-1], font(kind, sizes[-1])


# ---------------------------------------------------------------- 正面
def render_front(word, role, idx, total):
    img = Image.new("1", (W, H), 0)
    d = ImageDraw.Draw(img)
    tag = ROLE_TAG.get(role, ROLE_TAG["review"])
    hdr = "%s · %d/%d" % (tag, idx, total)
    hf = font("cjk", 10)
    hw, hh, _, _ = _metrics(d, hdr, hf)
    _put_centered(d, hdr, hf, W // 2, 1)

    hint_f = font("cjk", 10)
    hint = "按 OK 看释义"
    _, hhint, _, _ = _metrics(d, hint, hint_f)
    hint_top = H - 1 - hhint
    _put_centered(d, hint, hint_f, W // 2, hint_top)

    phonetic = (word.get("phonetic") or "").strip()
    region_top, region_bot = 1 + hh + 2, hint_top - 3
    if phonetic:
        psize, pf = _fit_width(d, phonetic, "ipa", [12, 11, 10, 9], W - 16)
        pw, ph, _, _ = _metrics(d, phonetic, pf)
        word_sizes = [30, 28, 26, 24, 22, 20, 18, 16, 15, 14]
        gap = 3
        avail_h = (region_bot - region_top) - ph - gap
        wf, txt = None, None
        for size in word_sizes:
            f = font("latb", size)
            if d.textlength(word["word"], font=f) > W - 14:
                continue
            ww, wh, _, _ = _metrics(d, word["word"], f)
            if wh <= avail_h:
                wf, txt = f, word["word"]
                break
        if wf is None:
            size = word_sizes[-1]
            wf = font("latb", size)
            txt = ellipsize(d, word["word"], wf, W - 14)
            ww, wh, _, _ = _metrics(d, txt, wf)
        else:
            ww, wh, _, _ = _metrics(d, txt, wf)
        block_h = wh + gap + ph
        top = region_top + max(0, (region_bot - region_top - block_h) // 2)
        _put_centered(d, txt, wf, W // 2, top)
        _put_centered(d, phonetic, pf, W // 2, top + wh + gap)
    else:
        avail_h = region_bot - region_top
        wf, txt, wh = None, word["word"], 0
        for size in [32, 30, 28, 26, 24, 22, 20, 18, 16, 15, 14]:
            f = font("latb", size)
            if d.textlength(word["word"], font=f) > W - 14:
                continue
            ww, wh, _, _ = _metrics(d, word["word"], f)
            if wh <= avail_h:
                wf = f
                break
        if wf is None:
            wf = font("latb", 18)
            txt = ellipsize(d, word["word"], wf, W - 14)
            _, wh, _, _ = _metrics(d, txt, wf)
        top = region_top + max(0, (avail_h - wh) // 2)
        _put_centered(d, txt, wf, W // 2, top)
    return img


# ---------------------------------------------------------------- 背面
def render_back(word, role, idx, total):
    img = Image.new("1", (W, H), 0)
    d = ImageDraw.Draw(img)
    hint = "OK 认识   AGAIN 不认识"
    hf = font("cjk", 9)
    hw, hh, _, _ = _metrics(d, hint, hf)
    hint_top = H - 1 - hh
    _put_centered(d, hint, hf, W // 2, hint_top)

    # 顶部：单词 + 右侧小标签
    tag = {"new": "新词", "review": "复习", "bonus": "巩固"}.get(role, "")
    tf = font("cjk", 10)
    tw = d.textlength(tag, font=tf) if tag else 0
    wsize, wf = _fit_width(d, word["word"], "latb", [15, 14, 13, 12, 11], W - 12 - (int(tw) + 8 if tag else 0))
    wtxt = ellipsize(d, word["word"], wf, W - 12 - (int(tw) + 8 if tag else 0))
    _, wh, _, _ = _metrics(d, wtxt, wf)
    _put(d, wtxt, wf, 5, 2)
    if tag:
        tww, th, _, _ = _metrics(d, tag, tf)
        _put_right(d, tag, tf, W - 5, 2 + max(0, (wh - th) // 2))
    line_y = 2 + max(wh, 11) + 2
    d.line((4, line_y, W - 5, line_y), fill=1)

    body_top, body_bot = line_y + 3, hint_top - 3
    body_h = body_bot - body_top
    meaning = (word.get("meaning") or "").strip()
    example = (word.get("example") or "").strip()

    # 释义自适应：从大到小找能放下的字号（最多 3 行）
    best = None
    for size in (17, 16, 15, 14, 13, 12, 11, 10):
        f = font("cjkb", size)
        lines = wrap_text(d, meaning, f, W - 10)
        line_h = size + 2
        total_h = len(lines) * line_h - 2
        if total_h <= body_h and len(lines) <= 3:
            best = (size, f, lines, line_h, total_h)
            break
    if best is None:
        size = 10
        f = font("cjkb", size)
        lines = wrap_text(d, meaning, f, W - 10)
        line_h = size + 2
        max_lines = max(1, (body_h + 2) // line_h)
        lines = lines[:max_lines]
        lines[-1] = ellipsize(d, lines[-1], f, W - 10)
        best = (size, f, lines, line_h, len(lines) * line_h - 2)
    size, f, lines, line_h, total_h = best

    show_example = bool(example) and len(lines) == 1 and size >= 13
    if show_example:
        ef = font("cjk", 9)
        text_h = 11
        gap = 2
        block_h = total_h + gap + text_h
        top = body_top + max(0, (body_h - block_h) // 2)
        _put_centered(d, lines[0], f, W // 2, top)
        ex = ellipsize(d, example, ef, W - 12)
        _put_centered(d, ex, ef, W // 2, top + total_h + gap)
    else:
        top = body_top + max(0, (body_h - total_h) // 2)
        y = top
        for ln in lines:
            _put_centered(d, ln, f, W // 2, y)
            y += line_h
    return img


def render_side(word, role, idx, total, side):
    return render_front(word, role, idx, total) if side == "front" else render_back(word, role, idx, total)


# ---------------------------------------------------------------- 位图转换
def image_to_bitmap(img):
    """PIL '1' 图 -> SSD1306 页格式 1024 字节：8 页 × 128 列，每字节 bit0 在上。"""
    assert img.size == (W, H)
    px = img.convert("1").load()
    out = bytearray(BITMAP_BYTES)
    for page in range(PAGES):
        base = page * W
        y0 = page * 8
        for col in range(W):
            b = 0
            for bit in range(8):
                if px[col, y0 + bit]:
                    b |= 1 << bit
            out[base + col] = b
    return bytes(out)


def bitmap_to_image(data):
    assert len(data) == BITMAP_BYTES
    img = Image.new("1", (W, H), 0)
    px = img.load()
    for page in range(PAGES):
        for col in range(W):
            b = data[page * W + col]
            for bit in range(8):
                if b & (1 << bit):
                    px[col, page * 8 + bit] = 1
    return img


def render_bitmap(word, role, idx, total, side):
    return image_to_bitmap(render_side(word, role, idx, total, side))


def bitmap_hex(word, role, idx, total, side):
    return render_bitmap(word, role, idx, total, side).hex()


def preview_png(word, role, idx, total, side, scale=4):
    img = render_side(word, role, idx, total, side)
    # 放大成 LED 观感：黑底亮蓝白像素
    rgb = Image.new("RGB", (W, H), (4, 10, 18))
    px1, px2 = img.load(), rgb.load()
    for y in range(H):
        for x in range(W):
            if px1[x, y]:
                px2[x, y] = (120, 215, 255)
    buf = io.BytesIO()
    rgb.resize((W * scale, H * scale), Image.NEAREST).save(buf, format="PNG")
    return buf.getvalue()


# ---------------------------------------------------------------- 词卡包
def render_pack(session, cards, settings):
    """cards: [{'position','role','word'}]，已按顺序。返回纯文本行协议。"""
    n = len(cards)
    lines = [
        "MAGIC VOCPACK 1",
        "DATE %s" % session["date"],
        "DEVICE %s" % session["device_id"],
        "TOKEN %s" % session["token"],
        "ALARM %s %d" % (settings["alarm_time"], settings["weekdays"]),
        "VOL %d" % settings["volume"],
        "SNOOZE %d %d" % (settings["snooze_min"], settings["snooze_max"]),
        "COUNT %d" % n,
    ]
    for i, card in enumerate(cards):
        w = card["word"]
        lines.append("CARD %d %s" % (w["id"], card["role"]))
        lines.append("FRONT " + bitmap_hex(w, card["role"], i + 1, n, "front"))
        lines.append("BACK " + bitmap_hex(w, card["role"], i + 1, n, "back"))
    lines.append("END")
    return "\n".join(lines) + "\n"
