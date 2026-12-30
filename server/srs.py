# -*- coding: utf-8 -*-
"""间隔重复（Leitner 变体）与每日选词、会话、结算。"""
import random
import uuid
from datetime import date, datetime, timedelta

import storage

# 复习答对后落入 box 1..6，对应下次到期间隔（天）
INTERVAL_BY_BOX = {1: 1, 2: 2, 3: 4, 4: 7, 5: 15, 6: 30}
MAX_BOX = 6
BONUS_CARDS = 3
BACKUP_TOKEN = "backup0000000001"  # 与 tools/prebake.py、固件 backup_pack.h 一致


def _d(s):
    return datetime.strptime(s, "%Y-%m-%d").date()


def add_days(day, n):
    if isinstance(day, str):
        day = _d(day)
    return (day + timedelta(days=n)).strftime("%Y-%m-%d")


# ---------------------------------------------------------------- 排期
def apply_word_outcome(conn, word_id, known, today, now=None):
    """以首次作答结果更新一个词的排期。返回更新后的词条 dict。"""
    row = conn.execute("SELECT * FROM words WHERE id=?", (word_id,)).fetchone()
    if not row:
        raise KeyError("词条不存在：%s" % word_id)
    if known:
        new_box = min(int(row["box"]) + 1, MAX_BOX)
        due = add_days(today, INTERVAL_BY_BOX[new_box])
        lapses = int(row["lapses"])
    else:
        new_box = 0
        due = add_days(today, 1)
        lapses = int(row["lapses"]) + 1
    ts = (now or storage.now_local()).strftime("%Y-%m-%d %H:%M:%S")
    conn.execute(
        "UPDATE words SET box=?, due_date=?, reviews=reviews+1, lapses=?, last_reviewed_at=? WHERE id=?",
        (new_box, due, lapses, ts, word_id))
    return dict(conn.execute("SELECT * FROM words WHERE id=?", (word_id,)).fetchone())


# ---------------------------------------------------------------- 选词
def select_daily_cards(conn, today, daily_new, session_size):
    """返回 [(word_id, role)]，role ∈ new / review / bonus。"""
    rows = [dict(r) for r in conn.execute("SELECT * FROM words")]
    if not rows:
        return []
    due = [w for w in rows if w["reviews"] > 0 and w["due_date"] and w["due_date"] <= today]
    due.sort(key=lambda w: (w["due_date"], w["box"], w["id"]))
    fresh = [w for w in rows if w["reviews"] == 0]
    fresh.sort(key=lambda w: w["id"])

    new_target = min(daily_new, len(fresh))
    review_slots = max(0, session_size - new_target)
    reviews_take = due[:review_slots]
    remaining = session_size - len(reviews_take)
    new_take = fresh[:min(new_target, remaining)]

    cards = [(w["id"], "review") for w in reviews_take] + [(w["id"], "new") for w in new_take]
    if not cards:
        # 今天没有到期复习、也没有新词可学：取最弱的几张作巩固卡
        weak = sorted(rows, key=lambda w: (w["box"], w["due_date"] or "", -w["lapses"], w["id"]))
        cards = [(w["id"], "bonus") for w in weak[:min(BONUS_CARDS, len(weak))]]

    rng = random.Random("cards:%s" % today)
    rng.shuffle(cards)
    if reviews_take:
        first_review = next(i for i, c in enumerate(cards) if c[1] == "review")
        cards.insert(0, cards.pop(first_review))
    return cards


# ---------------------------------------------------------------- 会话
def get_or_create_session(conn, device_id, today=None, now=None):
    """同设备同日期复用同一会话；返回 (session_dict, cards)，cards=[{position, role, word}]。
    词库为空时返回 (None, [])。"""
    today = today or storage.today_str(now)
    now = now or storage.now_local()
    row = conn.execute(
        "SELECT * FROM sessions WHERE device_id=? AND date=? ORDER BY id DESC LIMIT 1",
        (device_id, today)).fetchone()
    if row is None:
        settings = storage.get_settings(conn)
        picked = select_daily_cards(conn, today, settings["daily_new"], settings["session_size"])
        if not picked:
            return None, []
        token = uuid.uuid4().hex[:16]
        cur = conn.execute(
            "INSERT INTO sessions(token, device_id, date, created_at, total) VALUES (?,?,?,?,?)",
            (token, device_id, today, now.strftime("%Y-%m-%d %H:%M:%S"), len(picked)))
        sid = cur.lastrowid
        conn.executemany(
            "INSERT INTO session_cards(session_id, word_id, position, role) VALUES (?,?,?,?)",
            [(sid, wid, pos, role) for pos, (wid, role) in enumerate(picked)])
        conn.commit()
        row = conn.execute("SELECT * FROM sessions WHERE id=?", (sid,)).fetchone()

    cards = []
    for c in conn.execute(
            "SELECT sc.position, sc.role, w.* FROM session_cards sc JOIN words w ON w.id = sc.word_id "
            "WHERE sc.session_id=? ORDER BY sc.position", (row["id"],)):
        cards.append({"position": c["position"], "role": c["role"], "word": dict(c)})
    return dict(row), cards


def session_cards(conn, session_id):
    cards = []
    for c in conn.execute(
            "SELECT sc.position, sc.role, w.* FROM session_cards sc JOIN words w ON w.id = sc.word_id "
            "WHERE sc.session_id=? ORDER BY sc.position", (session_id,)):
        cards.append({"position": c["position"], "role": c["role"], "word": dict(c)})
    return cards


def refresh_session_totals(conn, session_id):
    s = conn.execute("SELECT * FROM sessions WHERE id=?", (session_id,)).fetchone()
    if not s:
        return None
    total = conn.execute("SELECT COUNT(*) AS c FROM session_cards WHERE session_id=?", (session_id,)).fetchone()["c"]
    known = conn.execute(
        "SELECT COUNT(*) AS c FROM results r JOIN session_cards sc "
        "ON sc.word_id = r.word_id AND sc.session_id = ? WHERE r.token = ? AND r.round = 0 AND r.known = 1",
        (session_id, s["token"])).fetchone()["c"]
    answered = conn.execute(
        "SELECT COUNT(*) AS c FROM results r JOIN session_cards sc "
        "ON sc.word_id = r.word_id AND sc.session_id = ? WHERE r.token = ? AND r.round = 0",
        (session_id, s["token"])).fetchone()["c"]
    dur = conn.execute(
        "SELECT COALESCE(SUM(r.elapsed_ms), 0) AS d FROM results r JOIN session_cards sc "
        "ON sc.word_id = r.word_id AND sc.session_id = ? WHERE r.token = ? AND r.round <= 2",
        (session_id, s["token"])).fetchone()["d"]
    completed = s["completed_at"]
    if completed is None and total > 0 and answered >= total:
        completed = storage.now_local().strftime("%Y-%m-%d %H:%M:%S")
    conn.execute("UPDATE sessions SET known_count=?, total=?, duration_ms=?, completed_at=? WHERE id=?",
                 (known, total, dur, completed, session_id))
    return conn.execute("SELECT * FROM sessions WHERE id=?", (session_id,)).fetchone()


def record_results(conn, token, rows, now=None):
    """rows: [(word_id, known(0/1), elapsed_ms, round)]。幂等；仅 round==0 的首答触发排期。
    返回 {'known':int,'total':int,'accepted':int,'duplicates':int,'ignored':int}。"""
    now = now or storage.now_local()
    if token == BACKUP_TOKEN:
        # 设备离线兜底词卡的作答：不入库、不计排期，直接确认以清空设备的待传队列
        return {"known": 0, "total": 0, "accepted": 0, "duplicates": 0, "ignored": 0, "completed": True}
    s = conn.execute("SELECT * FROM sessions WHERE token=?", (token,)).fetchone()
    if not s:
        raise KeyError("未知会话 token")
    valid_ids = {r["word_id"] for r in conn.execute("SELECT word_id FROM session_cards WHERE session_id=?", (s["id"],))}
    accepted = duplicates = ignored = 0
    ts = now.strftime("%Y-%m-%d %H:%M:%S")
    for word_id, known, elapsed_ms, rnd in rows:
        if word_id not in valid_ids or rnd < 0 or rnd > 2 or known not in (0, 1):
            ignored += 1
            continue
        elapsed_ms = max(0, min(int(elapsed_ms), 3600_000))
        cur = conn.execute(
            "INSERT OR IGNORE INTO results(token, word_id, round, known, elapsed_ms, answered_at) VALUES (?,?,?,?,?,?)",
            (token, word_id, rnd, known, elapsed_ms, ts))
        if cur.rowcount == 0:
            duplicates += 1
            continue
        accepted += 1
        if rnd == 0:
            apply_word_outcome(conn, word_id, bool(known), s["date"], now)
    s = refresh_session_totals(conn, s["id"])
    conn.commit()
    return {"known": s["known_count"], "total": s["total"], "accepted": accepted,
            "duplicates": duplicates, "ignored": ignored, "completed": s["completed_at"] is not None}


# ---------------------------------------------------------------- 统计
def week_stats(conn, days=7, now=None):
    now = now or storage.now_local()
    out = []
    for i in range(days - 1, -1, -1):
        d = (now - timedelta(days=i)).strftime("%Y-%m-%d")
        s = conn.execute("SELECT * FROM sessions WHERE date=? ORDER BY id DESC LIMIT 1", (d,)).fetchone()
        out.append({"date": d, "done": bool(s and s["completed_at"]),
                    "known": s["known_count"] if s else 0, "total": s["total"] if s else 0})
    return out


def overview(conn, now=None):
    now = now or storage.now_local()
    today = now.strftime("%Y-%m-%d")
    settings = storage.get_settings(conn)
    boxes = {str(i): 0 for i in range(MAX_BOX + 1)}
    for r in conn.execute("SELECT box, COUNT(*) AS c FROM words GROUP BY box"):
        boxes[str(r["box"])] = r["c"]
    total_words = conn.execute("SELECT COUNT(*) AS c FROM words").fetchone()["c"]
    due_today = conn.execute("SELECT COUNT(*) AS c FROM words WHERE reviews>0 AND due_date<=?", (today,)).fetchone()["c"]
    due_tomorrow = conn.execute("SELECT COUNT(*) AS c FROM words WHERE reviews>0 AND due_date=?", (add_days(today, 1),)).fetchone()["c"]
    fresh = conn.execute("SELECT COUNT(*) AS c FROM words WHERE reviews=0").fetchone()["c"]

    sess = conn.execute("SELECT * FROM sessions WHERE date=? ORDER BY id DESC LIMIT 1", (today,)).fetchone()
    today_info = {"date": today, "session": None, "cards": []}
    if sess:
        today_info["session"] = dict(sess)
        rmap = {}
        for r in conn.execute("SELECT * FROM results WHERE token=? ORDER BY round", (sess["token"],)):
            rmap.setdefault(r["word_id"], []).append(dict(r))
        for pos, c in enumerate(conn.execute(
                "SELECT sc.position, sc.role, w.id, w.word, w.meaning, w.phonetic FROM session_cards sc "
                "JOIN words w ON w.id=sc.word_id WHERE sc.session_id=? ORDER BY sc.position", (sess["id"],))):
            c = dict(c)
            attempts = rmap.get(c["id"], [])
            first = next((a for a in attempts if a["round"] == 0), None)
            today_info["cards"].append({
                "position": c["position"], "role": c["role"], "word_id": c["id"], "word": c["word"],
                "meaning": c["meaning"], "phonetic": c["phonetic"],
                "first_known": None if first is None else bool(first["known"]),
                "elapsed_ms": first["elapsed_ms"] if first else 0,
                "attempts": len(attempts)})

    weak = [dict(r) for r in conn.execute(
        "SELECT id, word, meaning, box, lapses, due_date FROM words WHERE lapses>0 ORDER BY lapses DESC, id LIMIT 8")]
    devices = storage.get_devices(conn)
    return {
        "today": today_info,
        "week": week_stats(conn, 7, now),
        "boxes": boxes,
        "due_today": due_today,
        "due_tomorrow": due_tomorrow,
        "fresh": fresh,
        "total_words": total_words,
        "weak": weak,
        "settings": settings,
        "devices": devices,
        "server_time": now.strftime("%Y-%m-%d %H:%M:%S"),
    }
