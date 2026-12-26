#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
🧺 端到端測試：真的起一個信箱（隨機埠）、真的走 HTTP；手機那一端用 WORKER 鑰匙模擬。
不碰任何真的雲端、不碰手機。需要 flask（pip install -r server/requirements.txt）。
跑法：python test_chores.py   →  最後一行「N 過、0 沒過」才算過。
"""
import datetime as dt, json, sys, tempfile, threading, urllib.error, urllib.request
from pathlib import Path
HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE / "server"), str(HERE / "dispatcher")]
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

ok = fail = 0
def check(name, cond, extra=""):
    global ok, fail
    if cond: ok += 1; print("PASS", name)
    else: fail += 1; print("FAIL", name, extra)

import main as server
import chores as C
from werkzeug.serving import make_server

# 任務本、設定都放暫存資料夾，不碰真的
tmp = Path(tempfile.mkdtemp())
C.CONFIG, C.DIR, C.BOOK, C.LOG, C.REPORTS = tmp / "config.json", tmp, tmp / "tasks.json", tmp / "log.jsonl", tmp / "reports.jsonl"
REP = []
C.report = lambda text: REP.append(text)

srv = make_server("127.0.0.1", 0, server.app, threaded=True)
url = f"http://127.0.0.1:{srv.server_port}"
threading.Thread(target=srv.serve_forever, daemon=True).start()

c = C.init(url)
check("init 產生兩把不一樣的鑰匙", len(c["boss_token"]) > 30 and c["boss_token"] != c["worker_token"])
check("init 再跑一次不換鑰匙", C.init(url)["worker_token"] == c["worker_token"])
check("init 也產生第三把投遞鑰匙", len(c["drop_token"]) > 30 and len({c["boss_token"], c["worker_token"], c["drop_token"]}) == 3)
server.TOKENS.update(boss=c["boss_token"], worker=c["worker_token"], drop="")

def http(path, token=None, body=None):
    data = json.dumps(body).encode() if body is not None else None
    h = {"Content-Type": "application/json"}
    if token: h["Authorization"] = f"Bearer {token}"
    try:
        with urllib.request.urlopen(urllib.request.Request(url + path, data=data, headers=h,
                                    method="POST" if data else "GET"), timeout=5) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, None

W, B = c["worker_token"], c["boss_token"]
# ── 兩把鑰匙互相打不開 ──
check("/health 不用鑰匙、不洩漏內容", http("/health") == (200, {"ok": True, "boss": True, "worker": True, "drop": False}))
check("沒鑰匙看信箱 → 401", http("/chores/inbox")[0] == 401)
check("手機鑰匙不能派工", http("/chores", W, {"task": "x", "text": "y"})[0] == 401)
check("手機鑰匙不能讀回答", http("/chores/answers", W)[0] == 401)
check("派工鑰匙不能看手機信箱", http("/chores/inbox", B)[0] == 401)
check("派工鑰匙不能冒充手機回答", http("/chores/answer", B, {"task": "x", "ans": "done"})[0] == 401)
check("亂填 ans → 400", http("/chores/answer", W, {"task": "x", "ans": "maybe"})[0] == 400)
check("since 不是數字 → 400", http("/chores/inbox?since=abc", W)[0] == 400)

# ── 派工 → 手機收到 ──
now = dt.datetime(2026, 1, 5, 14, 0)
t = C.add("喝水", now)
did = C.tick(now)
check("現在派 → 馬上送出", any("叫" in x for x in did), did)
st, inbox = http("/chores/inbox?since=0", W)
item = inbox["items"][-1]
check("手機收到：文字、選項", item["text"] == "🧺 喝水" and item["task"] == t["id"] and "出門了" in item["choices"], item)
check("沒到下次時間不會重叫", not any("叫" in x for x in C.tick(now + dt.timedelta(minutes=5))))
t0 = C.add("信箱沒開時派的", now); server.TOKENS["boss"] = "先換掉"          # 連得到、但進不去，跟信箱沒開一樣送不出去
did = C.tick(now); server.TOKENS["boss"] = B
check("送不出去 → 講出來，任務還在", any(t0["id"] in x and "失敗" in x for x in did) and C.load()["tasks"][-1]["n"] == 0, did)
check("…信箱好了，下一圈馬上叫（不用等佔住的時間過去）", f"叫 {t0['id']} 第 1 次" in C.tick(now + dt.timedelta(seconds=10)))
C.cancel(t0["id"], now)
C.tick(now + dt.timedelta(minutes=31))
st, inbox2 = http(f"/chores/inbox?since={item['id']}", W)
check("沒打勾 30 分鐘後再叫，寫第 2 次", inbox2["items"] and inbox2["items"][-1]["text"] == "🧺 第 2 次：喝水", inbox2)

# ── 他按 ✅ → 派工的人收到一句 ──
ans = {"task": t["id"], "ans": "done", "t_phone": 1234567}
http("/chores/answer", W, ans)
check("手機重送同一個回答 → 去重", http("/chores/answer", W, ans)[1]["dup"] is True)
C.tick(now + dt.timedelta(minutes=32))
check("✅ → 派工的人收到", REP and REP[-1].startswith("✅ 他 14:32 打勾了：喝水"), REP)
check("打勾之後不再叫", C.load()["tasks"][0]["status"] == "done")

# ── 🙅 做不到＋理由 → 原話轉告 ──
t2 = C.add("去超商買牛奶", now, at="15:00", kind="urgent", until="16:00")
check("讀回時間和期限", C.plan_line(t2, now).startswith("好，15:00叫他：去超商買牛奶（16:00 前沒回"), C.plan_line(t2, now))
check("15:00 前不送", not any(t2["id"] in x for x in C.tick(now + dt.timedelta(minutes=40))))
C.tick(dt.datetime(2026, 1, 5, 15, 0))
http("/chores/answer", W, {"task": t2["id"], "ans": "cant", "reason": "店休息", "t_phone": 2})
C.tick(dt.datetime(2026, 1, 5, 15, 1))
check("🙅 理由原話轉告", REP[-1] == "🙅 他說做不到：去超商買牛奶——「店休息」", REP[-1])

# ── ⏰ 晚點 → 不吵派工的人，時間到再叫 ──
t3 = C.add("晾衣服", now)
C.tick(now)
n_rep = len(REP)
http("/chores/answer", W, {"task": t3["id"], "ans": "later", "later_min": 30, "t_phone": 3})
C.tick(now + dt.timedelta(minutes=1))
check("⏰ 晚點不吵派工的人", len(REP) == n_rep)
t3b = next(x for x in C.load()["tasks"] if x["id"] == t3["id"])
check("⏰ 30 分鐘後再叫", t3b["status"] == "later" and t3b["next"] == (now + dt.timedelta(minutes=31)).isoformat(), t3b)

# ── 收回 → 手機那張也收 ──
check("收回", C.cancel(t3["id"], now))
last = http("/chores/inbox?since=0", W)[1]["items"][-1]
check("手機收到 cancel", last["task"] == t3["id"] and last["cancel"] is True, last)

# ── 期限過了 → 告訴派工的人 ──
t4 = C.add("倒垃圾", now, until="14:30")
C.tick(now)
C.tick(dt.datetime(2026, 1, 5, 14, 31))
check("⌛ 期限過了告訴派工的人", REP[-1].startswith("⌛ 「倒垃圾」他沒回"), REP[-1])

# ── 長期 ──
try:
    C.add("續約網路", now, kind="long"); check("long 沒期限要擋", False)
except ValueError:
    check("long 沒期限要擋", True)
check("long：>46 天每 3 天", C.long_gap(now, dt.datetime(2027, 6, 30)) == 72 * 60)
check("long：25 天內每 12 小時", C.long_gap(dt.datetime(2027, 6, 20), dt.datetime(2027, 6, 30)) == 12 * 60)

# ── 睡覺不叫 ──
t5 = C.add("關瓦斯", dt.datetime(2026, 1, 6, 2, 0))
q = C.tick(dt.datetime(2026, 1, 6, 2, 0))
check("23:00–07:00 不叫，而且講出來（不要只寫還沒到時間）", any("安靜時段" in x and "關瓦斯" in x for x in q), q)
check("07:00 一到就叫", any(t5["id"] in x for x in C.tick(dt.datetime(2026, 1, 6, 7, 0))))

# ── 同一分鐘派很多件也不撞號（以前 2 個字母，同一分鐘 4 件約 1% 會撞） ──
full = {"tasks": []}
ids = [C._put(full, f"測{k}", dt.datetime(2026, 1, 7, 10, 0))["id"] for k in range(200)]
check("同一分鐘派 200 件，編號都不一樣", len(set(ids)) == 200)

# ── 投遞鑰匙：別人只能投，什麼都讀不到 ──
D = c["drop_token"]
check("沒設 DROP_TOKEN → 投遞這扇門不存在（404）", http("/chores/drop", D, {"text": "x"})[0] == 404)
server.TOKENS["drop"] = D
for path, body in (("/chores", {"task": "x", "text": "y"}), ("/chores/answers", None), ("/chores/inbox", None),
                   ("/chores/drops", None), ("/chores/answer", {"task": "x", "ans": "done"})):
    check(f"投遞鑰匙打不開 {path}", http(path, D, body)[0] == 401)
check("手機鑰匙不能投遞", http("/chores/drop", W, {"text": "x"})[0] == 401)
check("派工鑰匙也不能冒充投遞", http("/chores/drop", B, {"text": "x"})[0] == 401)
check("投遞沒 text → 400", http("/chores/drop", D, {"at": "15:00"})[0] == 400)
check("投遞亂填 kind → 400", http("/chores/drop", D, {"text": "x", "kind": "boss"})[0] == 400)
st, r = http("/chores/drop", D, {"text": "買貓砂", "at": "10:30", "until": "12:00", "kind": "urgent", "from": "家人"})
check("投遞成功只回 id，不回任何內容", st == 200 and set(r) == {"ok", "id"}, r)
http("/chores/drop", D, {"text": "續約網路", "kind": "long", "from": "家人"})      # long 沒期限 → 收不下
REP.clear()
when = dt.datetime(2026, 1, 7, 10, 0)
did = C.tick(when)
bk = [x for x in C.load()["tasks"] if x["what"] == "買貓砂"]
check("派工電腦收下投遞：時間、期限、種類、來源", bk and bk[0]["at"] == "2026-01-07T10:30:00" and bk[0]["until"] == "2026-01-07T12:00:00"
      and bk[0]["kind"] == "urgent" and bk[0]["src"] == "投遞：家人", bk)
check("收下時告訴派工的人", any(x.startswith("📥 家人派來一件：好，10:30叫他：買貓砂") for x in REP), REP)
check("收不下的也老實說", any("續約網路" in x and "收不下來" in x for x in REP), REP)
check("投遞不會直接推到手機（10:30 前沒送）", not any("買貓砂" in i["text"] for i in http("/chores/inbox?since=0", W)[1]["items"]))
C.tick(dt.datetime(2026, 1, 7, 10, 30))
check("到點照一般派工叫他", http("/chores/inbox?since=0", W)[1]["items"][-1]["text"] == "🧺 買貓砂")
check("同一件投遞不會收兩次", len([x for x in C.load()["tasks"] if x["what"] == "買貓砂"]) == 1)

# ── 時間帶時區（很多程式預設這樣寫）：不換掉的話，之後每一圈都會停在這一件，全部的家務都沒人叫 ──
iso = "2026-01-16T09:30:00+09:00"; here = dt.datetime.fromisoformat(iso).astimezone().replace(tzinfo=None)
http("/chores/drop", D, {"text": "澆花", "at": iso, "from": "家人"})
C.tick(dt.datetime(2026, 1, 7, 10, 31))
got = [x["at"] for x in C.load()["tasks"] if x["what"] == "澆花"]
check("投來的時間帶時區 → 收下，換成這台電腦的時間", got == [here.isoformat()], (got, REP[-1:]))
when = dt.datetime(2026, 1, 7, 10, 32)
with C.book() as d:                                  # 假裝有兩件被手動改壞：一件的時間、一件的「幾分鐘再叫一次」
    C._put(d, "時間壞掉", when)["next"] = iso
    C._put(d, "間隔壞掉", when)["gap"] = "十分鐘"
t6 = C.add("後面那件", when); did = C.tick(when)
check("任務本裡有壞掉的 → 只跳過壞的、講出來，後面的照叫", sum("壞掉" in x and "跳過" in x for x in did) == 2 and f"叫 {t6['id']} 第 1 次" in did, did)
C.tick(when + dt.timedelta(minutes=3))
check("…壞的那件不會叫了才發現算不出下次（不然手機每兩分鐘響一次）", not any("間隔壞掉" in i["text"] for i in http("/chores/inbox?since=0", W)[1]["items"]))
with C.book() as d:
    d["tasks"] = [x for x in d["tasks"] if "壞掉" not in x["what"]]

# ── 他按的某一個處理不了（這裡用「晚點幾分鐘」被手動改成中文）→ 跳過那一個，後面的照收 ──
cfg0 = C.CONFIG.read_text(encoding="utf-8")
C.CONFIG.write_text(json.dumps({**json.loads(cfg0), "later_min": "半小時"}), encoding="utf-8")
http("/chores/answer", W, {"task": t6["id"], "ans": "later", "t_phone": 61}); http("/chores/answer", W, {"task": t6["id"], "ans": "done", "t_phone": 62})
did = C.tick(when + dt.timedelta(minutes=4)); C.CONFIG.write_text(cfg0, encoding="utf-8")
check("一個回答處理不了 → 跳過它，後面那個照收", any("later" in x and "跳過" in x for x in did) and next(x for x in C.load()["tasks"] if x["id"] == t6["id"])["status"] == "done", did)

# ── report() 是給人換掉的：換成會上網的版本就可能失敗，不能因此停在那裡 ──
def report_down(text): raise OSError("聊天軟體連不上")
t7 = C.add("他會打勾的", when); C.tick(when); t8 = C.add("還要叫的", when, at="+2")
http("/chores/answer", W, {"task": t7["id"], "ans": "done", "t_phone": 71})
keep, C.report = C.report, report_down
try:
    did = C.tick(when + dt.timedelta(minutes=2))
except Exception as e:
    did = [f"整圈停掉：{type(e).__name__}"]
C.report = keep
check("他打勾了、但是傳話給派工的人失敗 → 勾有記到，其他家務照叫", next(x for x in C.load()["tasks"] if x["id"] == t7["id"])["status"] == "done"
      and f"叫 {t8['id']} 第 1 次" in did, did)

# ── 長輪詢：手機等著，一有新家務馬上回（以前手機每 30 秒問一次，試裝時實測平均晚 44 秒才跳） ──
import time as _t
since_now = max([0] + [i["id"] for i in http("/chores/inbox?since=0", W)[1]["items"]])
got = {}
def phone_waits():
    t0 = _t.time(); st, r = http(f"/chores/inbox?since={since_now}&wait=10", W); got["s"] = _t.time() - t0; got["r"] = r
th = threading.Thread(target=phone_waits); th.start()
_t.sleep(1.0)
C.add("長輪詢測試", dt.datetime(2026, 1, 8, 12, 0)); C.tick(dt.datetime(2026, 1, 8, 12, 0))
th.join(15)
check("長輪詢：派了 → 等著的手機 2 秒內就收到（不用等 10 秒）", got.get("s", 99) < 2.5 and got["r"]["items"], got.get("s"))
check("長輪詢：派的那件在信箱裡", any(i["text"] == "🧺 長輪詢測試" for i in http(f"/chores/inbox?since={since_now}", W)[1]["items"]))
last = http("/chores/inbox?since=0", W)[1]["items"][-1]["id"]
t0 = _t.time(); st, r = http(f"/chores/inbox?since={last}&wait=2", W)
check("長輪詢：沒新東西 → 等滿 wait 才回空的", st == 200 and r["items"] == [] and 1.8 < _t.time() - t0 < 4, _t.time() - t0)
check("wait 不是數字 → 400", http("/chores/inbox?wait=abc", W)[0] == 400)
check("run 每 10 秒一圈", C.RUN_EVERY_S == 10)

# ── 狀態 ──
check("status 看得到手機多久前來過", C.get_answers(10 ** 15)["worker_s_ago"] is not None)
check("伺服器沒設鑰匙 → 503，不會誰都能進", (server.TOKENS.update(worker=""), http("/chores/inbox", W)[0])[1] == 503)

srv.shutdown()
print(f"\n{ok} 過、{fail} 沒過")
sys.exit(1 if fail else 0)
