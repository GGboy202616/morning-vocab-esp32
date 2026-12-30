# -*- coding: utf-8 -*-
"""晨读闹钟 · 词库服务（Python 标准库 + Pillow，无其它依赖）。

启动:  python server/app.py --host 0.0.0.0 --port 8080
后台:  http://127.0.0.1:8080/
"""
import argparse
import json
import os
import re
import socket
import sys
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

import render  # noqa: E402
import srs  # noqa: E402
import storage  # noqa: E402

ADMIN_HTML = os.path.join(BASE_DIR, "admin.html")


def lan_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:  # noqa: BLE001
        return "127.0.0.1"


class Handler(BaseHTTPRequestHandler):
    server_version = "MorningVocab/1.0"
    protocol_version = "HTTP/1.1"

    # ------------------------------------------------------------ helpers
    @property
    def db_path(self):
        return self.server.db_path

    def _conn(self):
        return storage.connect(self.db_path)

    def _send(self, status, body, ctype):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass

    def _json(self, obj, status=200):
        self._send(status, json.dumps(obj, ensure_ascii=False), "application/json; charset=utf-8")

    def _text(self, text, status=200):
        self._send(status, text, "text/plain; charset=utf-8")

    def _error(self, status, msg):
        self._json({"error": msg}, status)

    def _body(self, limit=4 * 1024 * 1024):
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = 0
        if n < 0 or n > limit:
            raise ValueError("请求体过大")
        return self.rfile.read(n) if n else b""

    def _json_body(self):
        raw = self._body()
        if not raw:
            return {}
        try:
            obj = json.loads(raw.decode("utf-8"))
        except Exception:  # noqa: BLE001
            raise ValueError("JSON 解析失败")
        if not isinstance(obj, dict):
            raise ValueError("JSON 需为对象")
        return obj

    def log_message(self, fmt, *args):  # 精简访问日志
        sys.stdout.write("[%s] %s %s\n" % (self.log_date_time_string(), self.address_string(), fmt % args))
        sys.stdout.flush()

    # ------------------------------------------------------------ GET
    def do_GET(self):
        try:
            self._route_get()
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            self._error(500, "服务器内部错误：%s" % e)

    def _route_get(self):
        u = urlparse(self.path)
        path, q = u.path, parse_qs(u.query)

        if path in ("/", "/index.html"):
            with open(ADMIN_HTML, "rb") as f:
                return self._send(200, f.read(), "text/html; charset=utf-8")
        if path == "/api/health":
            return self._text("ok")
        if path == "/favicon.ico":
            return self._send(204, b"", "image/x-icon")

        conn = self._conn()
        try:
            if path == "/api/session":
                device_id = (q.get("device_id") or [None])[0]
                settings = storage.get_settings(conn)
                device_id = device_id or settings["device_id"]
                storage.touch_device(conn, device_id, self.client_address[0])
                session, cards = srs.get_or_create_session(conn, device_id)
                if not session or not cards:
                    return self._text("EMPTY\n")
                pack = render.render_pack(session, cards, settings)
                sys.stdout.write("  -> session %s date=%s cards=%d bytes=%d\n" % (
                    session["token"], session["date"], len(cards), len(pack.encode("utf-8"))))
                return self._text(pack)

            if path == "/api/stats":
                return self._json(srs.overview(conn))

            if path == "/api/settings":
                return self._json(storage.get_settings(conn))

            if path == "/api/words":
                kw = (q.get("q") or [""])[0]
                return self._json({"words": storage.list_words(conn, kw or None)})

            m = re.fullmatch(r"/api/preview/(\d+)", path)
            if m:
                w = storage.get_word(conn, int(m.group(1)))
                if not w:
                    return self._error(404, "词条不存在")
                side = (q.get("side") or ["front"])[0]
                role = (q.get("role") or ["new"])[0]
                try:
                    idx = int((q.get("idx") or ["1"])[0])
                    total = int((q.get("total") or ["10"])[0])
                except ValueError:
                    idx, total = 1, 10
                png = render.preview_png(w, role, idx, max(total, idx), "back" if side == "back" else "front")
                return self._send(200, png, "image/png")

            return self._error(404, "未找到：%s" % path)
        finally:
            conn.close()

    # ------------------------------------------------------------ POST
    def do_POST(self):
        try:
            self._route_post()
        except ValueError as e:
            self._error(400, str(e))
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            self._error(500, "服务器内部错误：%s" % e)

    def _route_post(self):
        path = urlparse(self.path).path
        conn = self._conn()
        try:
            if path == "/api/results":
                raw = self._body().decode("utf-8", "replace")
                token, rows = parse_results(raw)
                if not token:
                    return self._text("ERR missing token\n", 400)
                try:
                    r = srs.record_results(conn, token, rows)
                except KeyError:
                    return self._text("ERR unknown token\n", 404)
                for row in rows:
                    sys.stdout.write("  <- result token=%s word=%s known=%s elapsed=%sms round=%s\n" % (
                        token, row[0], row[1], row[2], row[3]))
                sys.stdout.write("  => accepted=%d dup=%d ignored=%d  known=%d/%d\n" % (
                    r["accepted"], r["duplicates"], r["ignored"], r["known"], r["total"]))
                return self._text("OK %d %d\n" % (r["known"], r["total"]))

            if path == "/api/words":
                b = self._json_body()
                try:
                    wid = storage.add_word(conn, b.get("word", ""), b.get("phonetic", ""),
                                           b.get("meaning", ""), b.get("example", ""))
                except Exception as e:  # sqlite IntegrityError 等
                    msg = str(e)
                    if "UNIQUE" in msg:
                        raise ValueError("单词已存在")
                    raise ValueError(msg)
                return self._json({"id": wid, "word": storage.get_word(conn, wid)}, 201)

            if path == "/api/words/import":
                raw = self._body().decode("utf-8-sig", "replace")
                ctype = (self.headers.get("Content-Type") or "").lower()
                text = raw
                if "application/json" in ctype:
                    try:
                        text = json.loads(raw).get("csv", "")
                    except Exception:  # noqa: BLE001
                        raise ValueError("JSON 解析失败")
                imported, skipped, errors = storage.import_csv_text(conn, text)
                return self._json({"imported": imported, "skipped": skipped, "errors": errors[:20]})

            if path == "/api/settings":
                patch = self._json_body()
                return self._json(storage.update_settings(conn, patch))

            return self._error(404, "未找到：%s" % path)
        finally:
            conn.close()

    # ------------------------------------------------------------ PUT / DELETE
    def do_PUT(self):
        try:
            self._route_put()
        except ValueError as e:
            self._error(400, str(e))
        except KeyError as e:
            self._error(404, str(e))
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            self._error(500, "服务器内部错误：%s" % e)

    def _route_put(self):
        path = urlparse(self.path).path
        m = re.fullmatch(r"/api/words/(\d+)", path)
        if not m:
            return self._error(404, "未找到：%s" % path)
        conn = self._conn()
        try:
            b = self._json_body()
            try:
                row = storage.update_word(conn, int(m.group(1)), b)
            except KeyError as e:
                return self._error(404, str(e).strip("'"))
            return self._json(row)
        finally:
            conn.close()

    def do_DELETE(self):
        try:
            path = urlparse(self.path).path
            m = re.fullmatch(r"/api/words/(\d+)", path)
            if not m:
                return self._error(404, "未找到：%s" % path)
            conn = self._conn()
            try:
                ok = storage.delete_word(conn, int(m.group(1)))
            finally:
                conn.close()
            if not ok:
                return self._error(404, "词条不存在")
            return self._json({"deleted": int(m.group(1))})
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            self._error(500, "服务器内部错误：%s" % e)


def parse_results(text):
    """解析设备回传：首行/任意行 `TOKEN <token>`，其余 `RES <word_id> <known> <elapsed_ms> <round>`。"""
    token, rows = None, []
    for ln in text.replace("\r", "").split("\n"):
        parts = ln.strip().split()
        if not parts:
            continue
        if parts[0] == "TOKEN" and len(parts) >= 2:
            token = parts[1]
        elif parts[0] == "RES" and len(parts) >= 5:
            word_id, known, elapsed, rnd = int(parts[1]), int(parts[2]), int(parts[3]), int(parts[4])
            if known not in (0, 1):
                raise ValueError("known 需为 0/1")
            rows.append((word_id, known, elapsed, rnd))
        elif parts[0] in ("TOKEN", "END", ""):
            continue
        else:
            raise ValueError("无法识别的结果行：%s" % ln[:40])
    return token, rows


def create_server(host="0.0.0.0", port=8080, db_path=None, seed=True):
    db_path = db_path or storage.DEFAULT_DB
    conn = storage.connect(db_path)
    try:
        storage.init_db(conn)
        if seed:
            n = storage.seed_if_empty(conn)
            if n:
                print("已从 seed_cet4.csv 导入种子词 %d 个" % n)
    finally:
        conn.close()
    srv = ThreadingHTTPServer((host, port), Handler)
    srv.daemon_threads = True
    srv.db_path = db_path
    return srv


def main():
    ap = argparse.ArgumentParser(description="晨读闹钟词库服务")
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=8080)
    ap.add_argument("--db", default=storage.DEFAULT_DB)
    ap.add_argument("--no-seed", action="store_true")
    args = ap.parse_args()

    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:  # noqa: BLE001
            pass

    srv = create_server(args.host, args.port, args.db, seed=not args.no_seed)
    ip = lan_ip()
    print("=" * 62)
    print("晨读闹钟 · 词库服务已启动")
    print("  数据库    : %s" % os.path.abspath(args.db))
    print("  后台网页  : http://127.0.0.1:%d/" % args.port)
    print("  ESP32 地址: http://%s:%d/   (把 config.h 的 SERVER_URL 填成这个)" % (ip, args.port))
    print("  词卡包    : http://%s:%d/api/session?device_id=dev1" % (ip, args.port))
    print("  Ctrl+C 停止")
    print("=" * 62)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止")
    finally:
        srv.server_close()


if __name__ == "__main__":
    main()
