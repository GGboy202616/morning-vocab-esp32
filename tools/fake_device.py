# -*- coding: utf-8 -*-
"""仿真 ESP32：按设备协议取词卡包、解析位图、模拟作答、回传结果。
没有硬件时用来端到端验证服务端。

用法:
  python tools/fake_device.py --url http://127.0.0.1:8080 --device-id dev1
  python tools/fake_device.py --url ... --fail-every 3      # 每 3 张故意答错 1 张（会进补考）
  python tools/fake_device.py --url ... --close-early        # 只答前 3 张（模拟中途关机/断网）
  python tools/fake_device.py --url ... --dry-run            # 只看下发内容，不回传
"""
import argparse
import random
import sys
import time
import urllib.request


def fetch_pack(base, device_id):
    url = base.rstrip("/") + "/api/session?device_id=" + device_id
    with urllib.request.urlopen(url, timeout=15) as r:
        return r.read().decode("utf-8")


def parse_pack(text):
    lines = [ln.rstrip("\r") for ln in text.split("\n") if ln.strip()]
    if not lines or lines[0] != "MAGIC VOCPACK 1":
        if lines and lines[0] == "EMPTY":
            return None
        raise ValueError("不是合法的词卡包")
    pack = {"cards": []}
    cur = None
    for ln in lines[1:]:
        if ln == "END":
            break
        parts = ln.split(" ", 2)
        key = parts[0]
        if key == "CARD":
            _, wid, role = ln.split(" ")
            cur = {"word_id": int(wid), "role": role, "front": None, "back": None}
            pack["cards"].append(cur)
        elif key in ("FRONT", "BACK"):
            hexstr = parts[1].strip()
            if len(hexstr) != 2048:
                raise ValueError("位图长度不是 2048 个十六进制字符")
            cur[key.lower()] = bytes.fromhex(hexstr)
        elif key in ("DATE", "DEVICE", "TOKEN", "ALARM", "VOL", "SNOOZE", "COUNT"):
            pack[key.lower()] = parts[1]
    if any(c["front"] is None or c["back"] is None for c in pack["cards"]):
        raise ValueError("词卡不完整")
    if int(pack.get("count", -1)) != len(pack["cards"]):
        raise ValueError("COUNT 与 CARD 数量不符")
    return pack


def ink_ratio(bitmap):
    return sum(bin(b).count("1") for b in bitmap) / (len(bitmap) * 8.0)


def simulate(pack, rng, fail_every=0, close_early=False, verbose=True):
    """返回 (results, summary)；results: [(word_id, known, elapsed_ms, round)]"""
    cards = pack["cards"]
    if close_early:
        cards = cards[:3]
    queue = [(c, 0) for c in cards]
    results = []
    first_known = {}
    idx = 0
    requeues = 0
    rounds_extra = 0
    while queue:
        card, round_no = queue.pop(0)
        idx += 1
        elapsed = rng.randint(2200, 7000)
        wrong = fail_every > 0 and idx % fail_every == 0
        if wrong and round_no < 2:
            known = 0
            results.append((card["word_id"], 0, elapsed + 1500, round_no))
            if round_no == 0:
                first_known[card["word_id"]] = False
            queue.append((card, round_no + 1))
            requeues += 1
            if verbose:
                print("  #%-2d card %-4d %-6s round=%d  AGAIN(不认识)  -> 排到本轮末尾" % (idx, card["word_id"], card["role"], round_no))
        else:
            known = 1
            results.append((card["word_id"], 1, elapsed, round_no))
            if round_no == 0:
                first_known[card["word_id"]] = True
            if verbose:
                print("  #%-2d card %-4d %-6s round=%d  OK(认识)      ink front=%.1f%% back=%.1f%%" % (
                    idx, card["word_id"], card["role"], round_no, ink_ratio(card["front"]) * 100, ink_ratio(card["back"]) * 100))
    known_n = sum(1 for v in first_known.values() if v)
    return results, {"known": known_n, "total": len(first_known), "requeues": requeues, "answered": idx}


def upload(base, token, results):
    lines = ["TOKEN " + token] + ["RES %d %d %d %d" % r for r in results]
    req = urllib.request.Request(base.rstrip("/") + "/api/results", data=("\n".join(lines) + "\n").encode("utf-8"),
                                 headers={"Content-Type": "text/plain; charset=utf-8"}, method="POST")
    with urllib.request.urlopen(req, timeout=15) as r:
        return r.read().decode("utf-8").strip()


def main():
    ap = argparse.ArgumentParser(description="仿真 ESP32 设备")
    ap.add_argument("--url", default="http://127.0.0.1:8080")
    ap.add_argument("--device-id", default="dev1")
    ap.add_argument("--fail-every", type=int, default=0, help="每 N 张首答故意答错（进入补考）；0=全对")
    ap.add_argument("--close-early", action="store_true", help="只答前 3 张，模拟中途断电")
    ap.add_argument("--dry-run", action="store_true", help="只取包并解析，不回传")
    ap.add_argument("--seed", type=int, default=7)
    args = ap.parse_args()

    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:  # noqa: BLE001
            pass

    t0 = time.time()
    text = fetch_pack(args.url, args.device_id)
    pack = parse_pack(text)
    if pack is None:
        print("服务器返回 EMPTY：词库为空，设备此时会改用内置兜底词卡包。")
        return 2
    print("取包成功：%d 字节，date=%s token=%s alarm=%s vol=%s count=%s（%.0f ms）" % (
        len(text.encode("utf-8")), pack["date"], pack["token"], pack["alarm"], pack["vol"], pack["count"], (time.time() - t0) * 1000))
    if args.dry_run:
        for c in pack["cards"]:
            print("  card %-4d %-6s front_ink=%.1f%% back_ink=%.1f%%" % (c["word_id"], c["role"], ink_ratio(c["front"]) * 100, ink_ratio(c["back"]) * 100))
        return 0
    rng = random.Random(args.seed)
    results, summary = simulate(pack, rng, fail_every=args.fail_every, close_early=args.close_early)
    print("本机统计：认识 %d / %d，补考次数 %d，共作答 %d 次" % (summary["known"], summary["total"], summary["requeues"], summary["answered"]))
    reply = upload(args.url, pack["token"], results)
    print("回传服务器 -> %s" % reply)
    # 再传一次验证幂等
    reply2 = upload(args.url, pack["token"], results)
    print("重复回传   -> %s（应完全相同，不重复计分）" % reply2)
    return 0


if __name__ == "__main__":
    sys.exit(main())
