# -*- coding: utf-8 -*-
"""SQLite 存储层：建表、设置、词库 CRUD、CSV 导入、设备心跳。"""
import csv
import io
import os
import sqlite3
from datetime import datetime, timedelta, timezone

TZ = timezone(timedelta(hours=8))  # Asia/Shanghai
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DB = os.path.join(BASE_DIR, "data", "vocab.db")
SEED_CSV = os.path.join(BASE_DIR, "data", "seed_cet4.csv")

DEFAULT_SETTINGS = {
    "alarm_time": "07:00",
    "weekdays": "127",      # bit0=周一 ... bit6=周日
    "daily_new": "4",
    "session_size": "10",
    "snooze_min": "5",
    "snooze_max": "2",
    "volume": "60",
    "device_id": "dev1",
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS words (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    word TEXT NOT NULL UNIQUE,
    phonetic TEXT NOT NULL DEFAULT '',
    meaning TEXT NOT NULL,
    example TEXT NOT NULL DEFAULT '',
    box INTEGER NOT NULL DEFAULT 0,
    due_date TEXT,
    reviews INTEGER NOT NULL DEFAULT 0,
    lapses INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    last_reviewed_at TEXT
);
CREATE TABLE IF NOT EXISTS sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    token TEXT NOT NULL UNIQUE,
    device_id TEXT NOT NULL,
    date TEXT NOT NULL,
    created_at TEXT NOT NULL,
    completed_at TEXT,
    known_count INTEGER NOT NULL DEFAULT 0,
    total INTEGER NOT NULL DEFAULT 0,
    duration_ms INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS session_cards (
    session_id INTEGER NOT NULL,
    word_id INTEGER NOT NULL,
    position INTEGER NOT NULL,
    role TEXT NOT NULL,
    PRIMARY KEY (session_id, word_id)
);
CREATE TABLE IF NOT EXISTS results (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    token TEXT NOT NULL,
    word_id INTEGER NOT NULL,
    round INTEGER NOT NULL,
    known INTEGER NOT NULL,
    elapsed_ms INTEGER NOT NULL DEFAULT 0,
    answered_at TEXT NOT NULL,
    UNIQUE (token, word_id, round)
);
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS devices (
    device_id TEXT PRIMARY KEY,
    last_seen TEXT,
    last_ip TEXT,
    fw TEXT NOT NULL DEFAULT ''
);
"""


def now_local():
    return datetime.now(TZ)


def today_str(now=None):
    return (now or now_local()).strftime("%Y-%m-%d")


def connect(db_path=None):
    path = db_path or DEFAULT_DB
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    conn = sqlite3.connect(path, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(conn):
    conn.executescript(SCHEMA)
    for k, v in DEFAULT_SETTINGS.items():
        conn.execute("INSERT OR IGNORE INTO settings(key, value) VALUES (?, ?)", (k, v))
    conn.commit()


# ---------------------------------------------------------------- settings
def get_settings(conn):
    merged = dict(DEFAULT_SETTINGS)
    for row in conn.execute("SELECT key, value FROM settings"):
        merged[row["key"]] = row["value"]
    return {
        "alarm_time": merged["alarm_time"],
        "weekdays": int(merged["weekdays"]),
        "daily_new": int(merged["daily_new"]),
        "session_size": int(merged["session_size"]),
        "snooze_min": int(merged["snooze_min"]),
        "snooze_max": int(merged["snooze_max"]),
        "volume": int(merged["volume"]),
        "device_id": merged["device_id"],
    }


def validate_settings(patch):
    """校验并返回规范化后的设置字典；非法值抛 ValueError。"""
    out = {}
    if "alarm_time" in patch:
        t = str(patch["alarm_time"]).strip()
        try:
            hh, mm = t.split(":")
            hh, mm = int(hh), int(mm)
        except Exception:
            raise ValueError("alarm_time 需为 HH:MM")
        if not (0 <= hh <= 23 and 0 <= mm <= 59):
            raise ValueError("alarm_time 超出范围")
        out["alarm_time"] = "%02d:%02d" % (hh, mm)
    bounds = {
        "weekdays": (0, 127), "daily_new": (0, 30), "session_size": (1, 30),
        "snooze_min": (1, 60), "snooze_max": (0, 5), "volume": (0, 100),
    }
    for k, (lo, hi) in bounds.items():
        if k in patch:
            try:
                v = int(patch[k])
            except Exception:
                raise ValueError("%s 需为整数" % k)
            if not (lo <= v <= hi):
                raise ValueError("%s 需在 %d..%d 之间" % (k, lo, hi))
            out[k] = str(v)
    if "device_id" in patch:
        d = str(patch["device_id"]).strip()[:24]
        if not d:
            raise ValueError("device_id 不能为空")
        out["device_id"] = d
    return out


def update_settings(conn, patch):
    clean = validate_settings(patch)
    for k, v in clean.items():
        conn.execute(
            "INSERT INTO settings(key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (k, v))
    conn.commit()
    return get_settings(conn)


# ---------------------------------------------------------------- words
def _clean(v, n=400):
    s = " ".join(str(v or "").replace("\t", " ").split())
    return s[:n]


def normalize_word(raw):
    w = _clean(raw, 60)
    w = w.strip(" ,;，；")
    return w


def add_word(conn, word, phonetic="", meaning="", example=""):
    w = normalize_word(word)
    m = _clean(meaning)
    if not w:
        raise ValueError("单词不能为空")
    if not m:
        raise ValueError("释义不能为空")
    cur = conn.execute(
        "INSERT INTO words(word, phonetic, meaning, example, created_at) VALUES (?,?,?,?,?)",
        (w, _clean(phonetic, 80), m, _clean(example), now_local().strftime("%Y-%m-%d %H:%M:%S")))
    conn.commit()
    return cur.lastrowid


def update_word(conn, word_id, patch):
    row = conn.execute("SELECT * FROM words WHERE id=?", (word_id,)).fetchone()
    if not row:
        raise KeyError("词条不存在")
    word = normalize_word(patch.get("word", row["word"]))
    meaning = _clean(patch.get("meaning", row["meaning"]))
    if not word or not meaning:
        raise ValueError("单词和释义都不能为空")
    phonetic = patch.get("phonetic", row["phonetic"])
    example = patch.get("example", row["example"])
    try:
        conn.execute(
            "UPDATE words SET word=?, phonetic=?, meaning=?, example=? WHERE id=?",
            (word, _clean(phonetic, 80), meaning, _clean(example), word_id))
    except sqlite3.IntegrityError:
        raise ValueError("单词已存在：%s" % word)
    conn.commit()
    return get_word(conn, word_id)


def delete_word(conn, word_id):
    cur = conn.execute("DELETE FROM words WHERE id=?", (word_id,))
    conn.commit()
    return cur.rowcount > 0


def get_word(conn, word_id):
    row = conn.execute("SELECT * FROM words WHERE id=?", (word_id,)).fetchone()
    return dict(row) if row else None


def list_words(conn, q=None):
    if q:
        like = "%" + q.strip() + "%"
        rows = conn.execute(
            "SELECT * FROM words WHERE word LIKE ? OR meaning LIKE ? OR example LIKE ? ORDER BY id",
            (like, like, like)).fetchall()
    else:
        rows = conn.execute("SELECT * FROM words ORDER BY id").fetchall()
    return [dict(r) for r in rows]


def parse_csv_text(text):
    """解析 CSV 文本 -> [(word, phonetic, meaning, example)]；表头可选。"""
    text = text.lstrip("\ufeff")
    rows = []
    for i, rec in enumerate(csv.reader(io.StringIO(text))):
        rec = [c.strip() for c in rec]
        if not any(rec):
            continue
        if i == 0 and rec[0].lower() in ("word", "单词", "word,phonetic"):
            continue
        if len(rec) < 2:
            rows.append(("", "", "", ""))  # 占位，导入时记为跳过
            continue
        word = normalize_word(rec[0])
        if len(rec) == 2:                 # word,meaning
            phonetic, meaning, example = "", rec[1], ""
        elif len(rec) == 3:               # word,phonetic,meaning
            phonetic, meaning, example = rec[1], rec[2], ""
        else:
            phonetic, meaning, example = rec[1], rec[2], ",".join(rec[3:])
        rows.append((word, phonetic, meaning, example))
    return rows


def import_csv_text(conn, text):
    """返回 (imported, skipped, errors)。按单词去重（不区分大小写），已存在则跳过。"""
    imported, skipped, errors = 0, 0, []
    seen = set()
    for idx, (word, phonetic, meaning, example) in enumerate(parse_csv_text(text), 1):
        if not word or not meaning:
            skipped += 1
            errors.append("第 %d 行：缺少单词或释义" % idx)
            continue
        key = word.lower()
        if key in seen:
            skipped += 1
            continue
        exists = conn.execute("SELECT 1 FROM words WHERE lower(word)=?", (key,)).fetchone()
        if exists:
            skipped += 1
            seen.add(key)
            continue
        seen.add(key)
        try:
            add_word(conn, word, phonetic, meaning, example)
            imported += 1
        except Exception as e:  # noqa: BLE001
            skipped += 1
            errors.append("第 %d 行：%s" % (idx, e))
    return imported, skipped, errors


def seed_if_empty(conn, csv_path=SEED_CSV):
    if conn.execute("SELECT COUNT(*) AS c FROM words").fetchone()["c"] > 0:
        return 0
    if not os.path.exists(csv_path):
        return 0
    with io.open(csv_path, "r", encoding="utf-8-sig") as f:
        imported, _, _ = import_csv_text(conn, f.read())
    return imported


# ---------------------------------------------------------------- devices
def touch_device(conn, device_id, ip="", fw=""):
    now = now_local().strftime("%Y-%m-%d %H:%M:%S")
    conn.execute(
        "INSERT INTO devices(device_id, last_seen, last_ip, fw) VALUES (?,?,?,?) "
        "ON CONFLICT(device_id) DO UPDATE SET last_seen=excluded.last_seen, last_ip=excluded.last_ip, "
        "fw=CASE WHEN excluded.fw<>'' THEN excluded.fw ELSE devices.fw END",
        (device_id, now, ip, fw))
    conn.commit()


def get_devices(conn):
    return [dict(r) for r in conn.execute("SELECT * FROM devices ORDER BY device_id")]
