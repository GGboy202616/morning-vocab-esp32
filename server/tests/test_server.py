# -*- coding: utf-8 -*-
"""服务端单元测试 + HTTP 集成测试。运行：python -m unittest discover -s server/tests -v"""
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from datetime import datetime, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
SERVER = os.path.dirname(HERE)
if SERVER not in sys.path:
    sys.path.insert(0, SERVER)

import app  # noqa: E402
import render  # noqa: E402
import srs  # noqa: E402
import storage  # noqa: E402


def make_db(seed=8):
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    conn = storage.connect(path)
    storage.init_db(conn)
    for i in range(seed):
        storage.add_word(conn, "word%02d" % i, "/wɜːd/", "n. 测试词%d" % i, "This is word %d." % i)
    conn.commit()
    return path, conn


class SrsTests(unittest.TestCase):
    def setUp(self):
        self.path, self.conn = make_db(8)

    def tearDown(self):
        self.conn.close()
        os.remove(self.path)

    def test_outcome_ladder(self):
        w = self.conn.execute("SELECT * FROM words WHERE word='word00'").fetchone()
        today = "2026-01-01"
        expect = {1: "2026-01-02", 2: "2026-01-03", 3: "2026-01-05", 4: "2026-01-08",
                  5: "2026-01-16", 6: "2026-01-31"}
        for box in range(1, 7):
            r = srs.apply_word_outcome(self.conn, w["id"], True, today)
            self.assertEqual(r["box"], box)
            self.assertEqual(r["due_date"], expect[box])
            self.assertEqual(r["reviews"], box)
            self.assertEqual(r["lapses"], 0)
        # 达到最高盒后保持 6，间隔 30 天
        r = srs.apply_word_outcome(self.conn, w["id"], True, "2026-01-31")
        self.assertEqual(r["box"], 6)
        self.assertEqual(r["due_date"], "2026-03-02")
        # 忘记：回到 box0，明天到期，失误 +1，复习次数继续累加
        r = srs.apply_word_outcome(self.conn, w["id"], False, "2026-02-01")
        self.assertEqual(r["box"], 0)
        self.assertEqual(r["due_date"], "2026-02-02")
        self.assertEqual(r["lapses"], 1)
        self.assertEqual(r["reviews"], 8)

    def test_selection_new_only(self):
        cards = srs.select_daily_cards(self.conn, "2026-01-01", daily_new=4, session_size=10)
        self.assertEqual(len(cards), 4)
        self.assertTrue(all(role == "new" for _, role in cards))
        self.assertEqual(len({wid for wid, _ in cards}), 4)

    def test_selection_review_first_then_new(self):
        settings = storage.get_settings(self.conn)
        settings["daily_new"] = 2
        settings["session_size"] = 6
        storage.update_settings(self.conn, settings)
        s, cards = srs.get_or_create_session(self.conn, "d1", today="2026-01-01")
        # 第一天没有复习：只学 daily_new=2 个新词（新词上限是硬上限，不拿新词填满空位）
        self.assertEqual(len(cards), 2)
        self.assertEqual([c["role"] for c in cards], ["new", "new"])
        # 全部答对
        rows = [(c["word"]["id"], 1, 3000, 0) for c in cards]
        r = srs.record_results(self.conn, s["token"], rows, now=datetime(2026, 1, 1, 7, 5))
        self.assertEqual((r["known"], r["total"]), (2, 2))
        self.assertTrue(r["completed"])
        # 次日：2 个到期复习 + 2 个新词；首张必为复习
        s2, cards2 = srs.get_or_create_session(self.conn, "d1", today="2026-01-02")
        self.assertNotEqual(s2["token"], s["token"])
        self.assertEqual(len(cards2), 4)
        self.assertEqual(cards2[0]["role"], "review")
        self.assertEqual(sum(1 for c in cards2 if c["role"] == "review"), 2)
        self.assertEqual(sum(1 for c in cards2 if c["role"] == "new"), 2)

    def test_review_backlog_is_capped(self):
        storage.update_settings(self.conn, {"daily_new": 4, "session_size": 10})
        # 手工把 12 个词变成到期复习，另加 4 个新词
        for i in range(12):
            storage.add_word(self.conn, "old%02d" % i, "", "adj. 旧的%d" % i)
        self.conn.execute("UPDATE words SET reviews=3, box=2, due_date='2025-12-20' WHERE word LIKE 'old%'")
        self.conn.commit()
        cards = srs.select_daily_cards(self.conn, "2026-01-01", daily_new=4, session_size=10)
        self.assertEqual(len(cards), 10)
        self.assertEqual(sum(1 for _, r in cards if r == "review"), 6)
        self.assertEqual(sum(1 for _, r in cards if r == "new"), 4)
        self.assertEqual(cards[0][1], "review")

    def test_bonus_when_nothing_due(self):
        storage.update_settings(self.conn, {"daily_new": 0, "session_size": 10})
        cards = srs.select_daily_cards(self.conn, "2026-01-01", daily_new=0, session_size=10)
        self.assertTrue(cards)
        self.assertTrue(all(r == "bonus" for _, r in cards))
        self.assertLessEqual(len(cards), srs.BONUS_CARDS)

    def test_unknown_requeues_tomorrow_and_results_idempotent(self):
        s, cards = srs.get_or_create_session(self.conn, "d1", today="2026-01-01")
        self.assertEqual(len(cards), 4)  # 默认 daily_new=4
        rows = [(cards[0]["word"]["id"], 0, 5000, 0), (cards[0]["word"]["id"], 1, 2000, 1),
                (cards[1]["word"]["id"], 1, 3000, 0)]
        r1 = srs.record_results(self.conn, s["token"], rows)
        self.assertEqual(r1["accepted"], 3)
        self.assertEqual(r1["known"], 1)
        w0 = storage.get_word(self.conn, cards[0]["word"]["id"])
        self.assertEqual((w0["box"], w0["lapses"], w0["reviews"]), (0, 1, 1))
        self.assertEqual(w0["due_date"], "2026-01-02")  # 补考答对也不改首答结果
        # 重复提交同样的结果：不重复计分、不改排期
        r2 = srs.record_results(self.conn, s["token"], rows)
        self.assertEqual(r2["accepted"], 0)
        self.assertEqual(r2["duplicates"], 3)
        self.assertEqual((r2["known"], r2["total"]), (1, 4))
        w0b = storage.get_word(self.conn, cards[0]["word"]["id"])
        self.assertEqual((w0b["box"], w0b["lapses"], w0b["reviews"]), (0, 1, 1))
        # 不属于本会话的词被忽略
        r3 = srs.record_results(self.conn, s["token"], [(99999, 1, 1000, 0), (cards[0]["word"]["id"], 1, 1000, 9)])
        self.assertEqual(r3["ignored"], 2)

    def test_session_reused_same_day(self):
        s1, c1 = srs.get_or_create_session(self.conn, "d1", today="2026-01-01")
        s2, c2 = srs.get_or_create_session(self.conn, "d1", today="2026-01-01")
        self.assertEqual(s1["token"], s2["token"])
        self.assertEqual([c["word"]["id"] for c in c1], [c["word"]["id"] for c in c2])

    def test_empty_wordbank(self):
        conn = storage.connect(":memory:")
        storage.init_db(conn)
        s, cards = srs.get_or_create_session(conn, "d1", today="2026-01-01")
        self.assertIsNone(s)
        self.assertEqual(cards, [])


class RenderTests(unittest.TestCase):
    def test_bitmap_format_and_layouts(self):
        words = [
            {"word": "grasp", "phonetic": "", "meaning": "v. 抓住；理解 n. 掌握", "example": "She grasped it."},
            {"word": "accommodation", "phonetic": "/əˌkɒməˈdeɪʃn/", "meaning": "n. 住处；住宿；和解", "example": ""},
            {"word": "concentrate", "phonetic": "/ˈkɒnsntreɪt/", "meaning": "v. 集中（注意力）；专心于；浓缩", "example": ""},
            {"word": "supercalifragilisticexpialidocious", "phonetic": "/ˌsuːpəˌkælɪfrædʒɪlɪstɪkˌekspiˌælɪˈdəʊʃəs/",
             "meaning": "adj. 极长的；难以置信的；非常了不起的", "example": "A very long example sentence that will be cut."},
            {"word": "a", "phonetic": "/ə/", "meaning": "art. 一（个）；任一", "example": "a"},
        ]
        for w in words:
            for side in ("front", "back"):
                bm = render.render_bitmap(w, "review", 3, 10, side)
                self.assertEqual(len(bm), render.BITMAP_BYTES)
                self.assertGreater(sum(bin(b).count("1") for b in bm), 40, "位图不应为空白：%s %s" % (w["word"], side))
        png = render.preview_png(words[0], "new", 1, 10, "front", scale=2)
        self.assertTrue(png.startswith(b"\x89PNG"))

    def test_pack_protocol(self):
        conn = storage.connect(":memory:")
        storage.init_db(conn)
        for i in range(3):
            storage.add_word(conn, "w%d" % i, "/w/", "n. 词%d" % i, "Sentence %d." % i)
        settings = storage.get_settings(conn)
        s, cards = srs.get_or_create_session(conn, "devX", today="2026-02-01")
        pack = render.render_pack(s, cards, settings)
        lines = pack.strip().split("\n")
        self.assertEqual(lines[0], "MAGIC VOCPACK 1")
        self.assertIn("DATE 2026-02-01", lines)
        self.assertIn("DEVICE devX", lines)
        self.assertIn("TOKEN " + s["token"], lines)
        self.assertIn("ALARM 07:00 127", lines)
        self.assertIn("VOL 60", lines)
        self.assertIn("SNOOZE 5 2", lines)
        self.assertIn("COUNT 3", lines)
        self.assertEqual(lines[-1], "END")
        self.assertEqual(sum(1 for ln in lines if ln.startswith("CARD ")), 3)
        self.assertEqual(sum(1 for ln in lines if ln.startswith("FRONT ")), 3)
        self.assertEqual(sum(1 for ln in lines if ln.startswith("BACK ")), 3)
        for ln in lines:
            if ln.startswith(("FRONT ", "BACK ")):
                hexstr = ln.split(" ", 1)[1]
                self.assertEqual(len(hexstr), 2048)
                bytes.fromhex(hexstr)
        self.assertLess(len(pack.encode("utf-8")), 64 * 1024)


class HttpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fd, cls.db = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        os.remove(cls.db)
        cls.srv = app.create_server("127.0.0.1", 0, cls.db, seed=True)
        cls.port = cls.srv.server_address[1]
        cls.thread = threading.Thread(target=cls.srv.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = "http://127.0.0.1:%d" % cls.port

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        for p in (cls.db, cls.db + "-wal", cls.db + "-shm"):
            if os.path.exists(p):
                os.remove(p)

    def req(self, method, path, body=None, ctype=None, raw=None):
        data = raw
        headers = {}
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        if ctype:
            headers["Content-Type"] = ctype
        r = urllib.request.Request(self.base + path, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(r, timeout=10) as resp:
                return resp.status, resp.headers.get("Content-Type", ""), resp.read()
        except urllib.error.HTTPError as e:
            return e.code, e.headers.get("Content-Type", ""), e.read()

    def test_01_admin_and_health(self):
        st, ct, body = self.req("GET", "/api/health")
        self.assertEqual((st, body.strip()), (200, b"ok"))
        st, ct, body = self.req("GET", "/")
        self.assertEqual(st, 200)
        self.assertIn("text/html", ct)
        self.assertIn("晨读闹钟".encode("utf-8"), body)
        st, ct, body = self.req("GET", "/api/stats")
        self.assertEqual(st, 200)
        obj = json.loads(body)
        self.assertGreaterEqual(obj["total_words"], 100, "种子词库应已导入")
        self.assertEqual(obj["settings"]["alarm_time"], "07:00")

    def test_02_full_device_flow(self):
        st, ct, body = self.req("GET", "/api/session?device_id=devT")
        self.assertEqual(st, 200)
        self.assertIn("text/plain", ct)
        text = body.decode("utf-8")
        lines = text.strip().split("\n")
        self.assertEqual(lines[0], "MAGIC VOCPACK 1")
        token = [ln.split()[1] for ln in lines if ln.startswith("TOKEN ")][0]
        count = int([ln.split()[1] for ln in lines if ln.startswith("COUNT ")][0])
        self.assertEqual(count, 4)  # 默认 daily_new=4，第一天没有复习
        cards = [ln.split()[1] for ln in lines if ln.startswith("CARD ")]
        self.assertEqual(len(cards), 4)
        # 同一天再次取卡：同一 token、同一批卡
        st, ct, body2 = self.req("GET", "/api/session?device_id=devT")
        self.assertIn("TOKEN " + token, body2.decode("utf-8"))
        # 设备回传：第 1 张不认识（round0），补考答对（round1）；其余认识
        payload = ["TOKEN " + token]
        payload.append("RES %s 0 5200 0" % cards[0])
        payload.append("RES %s 1 1800 1" % cards[0])
        for cid in cards[1:]:
            payload.append("RES %s 1 2600 0" % cid)
        payload.append("RES 999999 1 100 0")
        st, ct, body = self.req("POST", "/api/results", raw=("\n".join(payload) + "\n").encode("utf-8"),
                                ctype="text/plain; charset=utf-8")
        self.assertEqual(st, 200, body)
        self.assertEqual(body.decode("utf-8").strip(), "OK 3 4")
        # 重复上传：幂等
        st, ct, body = self.req("POST", "/api/results", raw=("\n".join(payload) + "\n").encode("utf-8"),
                                ctype="text/plain; charset=utf-8")
        self.assertEqual(body.decode("utf-8").strip(), "OK 3 4")
        # 状态：已完成，第一张记为首答不认识
        st, ct, body = self.req("GET", "/api/stats")
        t = json.loads(body)["today"]
        self.assertIsNotNone(t["session"]["completed_at"])
        self.assertEqual((t["session"]["known_count"], t["session"]["total"]), (3, 4))
        self.assertEqual(len(t["cards"]), 4)
        self.assertFalse(t["cards"][0]["first_known"])
        self.assertEqual(t["cards"][0]["attempts"], 2)
        self.assertEqual(t["cards"][1]["first_known"], True)
        # 未知 token
        st, ct, body = self.req("POST", "/api/results", raw=b"TOKEN nope\nRES 1 1 100 0\n", ctype="text/plain")
        self.assertEqual(st, 404)

    def test_03_empty_pack_returns_EMPTY(self):
        # 用独立空库验证词库为空时返回 EMPTY（设备会改用兜底包）
        fd, path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        os.remove(path)
        srv = app.create_server("127.0.0.1", 0, path, seed=False)
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        try:
            with urllib.request.urlopen("http://127.0.0.1:%d/api/session?device_id=x" % srv.server_address[1], timeout=10) as r:
                self.assertEqual(r.read().decode("utf-8").strip(), "EMPTY")
        finally:
            srv.shutdown()
            srv.server_close()
            os.remove(path)

    def test_04_words_crud_and_import(self):
        st, ct, body = self.req("POST", "/api/words", {"word": "zephyr", "phonetic": "/ˈzefə/", "meaning": "n. 和风；微风", "example": "A soft zephyr blew."})
        self.assertEqual(st, 201)
        wid = json.loads(body)["id"]
        st, ct, body = self.req("POST", "/api/words", {"word": "zephyr", "meaning": "重复"})
        self.assertEqual(st, 400)
        st, ct, body = self.req("PUT", "/api/words/%d" % wid, {"meaning": "n. 和风；西风；微风"})
        self.assertEqual(st, 200)
        self.assertIn("西风", json.loads(body)["meaning"])
        st, ct, body = self.req("GET", "/api/words?q=zephyr")
        self.assertEqual(len(json.loads(body)["words"]), 1)
        st, ct, body = self.req("GET", "/api/preview/%d?side=back&role=review&idx=2&total=10" % wid)
        self.assertEqual(st, 200)
        self.assertTrue(body.startswith(b"\x89PNG"))
        st, ct, body = self.req("DELETE", "/api/words/%d" % wid)
        self.assertEqual(st, 200)
        st, ct, body = self.req("DELETE", "/api/words/%d" % wid)
        self.assertEqual(st, 404)
        # CSV 导入：2 个新词 + 1 个重复(abandon 已在种子库) + 1 个缺释义
        csv_text = "word,phonetic,meaning,example\nquixotic,/kwɪkˈsɒtɪk/,adj. 不切实际的；空想的,He had a quixotic plan.\nabandon,,v. 放弃,dup\nnosense,,\n"
        st, ct, body = self.req("POST", "/api/words/import", {"csv": csv_text})
        self.assertEqual(st, 200)
        r = json.loads(body)
        self.assertEqual(r["imported"], 1)
        self.assertEqual(r["skipped"], 2)
        self.assertEqual(len(r["errors"]), 1)

    def test_05_settings_validation(self):
        st, ct, body = self.req("POST", "/api/settings", {"alarm_time": "6:05", "weekdays": 31, "daily_new": 5, "session_size": 12})
        self.assertEqual(st, 200)
        s = json.loads(body)
        self.assertEqual((s["alarm_time"], s["weekdays"], s["daily_new"], s["session_size"]), ("06:05", 31, 5, 12))
        st, ct, body = self.req("POST", "/api/settings", {"alarm_time": "25:00"})
        self.assertEqual(st, 400)
        st, ct, body = self.req("POST", "/api/settings", {"daily_new": -1})
        self.assertEqual(st, 400)
        # 复原
        st, ct, body = self.req("POST", "/api/settings", {"alarm_time": "07:00", "weekdays": 127, "daily_new": 4, "session_size": 10})
        self.assertEqual(st, 200)

    def test_06_parse_results_errors(self):
        token, rows = app.parse_results("TOKEN abc\nRES 1 1 100 0\nRES 2 0 50 1\n")
        self.assertEqual(token, "abc")
        self.assertEqual(rows, [(1, 1, 100, 0), (2, 0, 50, 1)])
        with self.assertRaises(ValueError):
            app.parse_results("TOKEN abc\nRES 1 5 100 0\n")
        with self.assertRaises(ValueError):
            app.parse_results("TOKEN abc\nGARBAGE\n")


if __name__ == "__main__":
    unittest.main(verbosity=2)
