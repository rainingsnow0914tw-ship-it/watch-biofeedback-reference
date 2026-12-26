#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
⌚ 錶上阿寶的電腦端測試：真的起一個信箱、真的走 HTTP；錶／手機那端用 WORKER 鑰匙模擬；claude -p 換成假的。
跑法：python test_watch.py   →  最後一行「N 過、0 沒過」。（真的 claude -p 試一句：python dispatcher/watch_brain.py --ask "現在幾點"）
"""
import datetime as dt, json, os, shutil, subprocess, sys, tempfile, threading, time, urllib.error, urllib.request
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
import watch_brain as WB
import watch_ask as WA
from werkzeug.serving import make_server

tmp = Path(tempfile.mkdtemp())
C.CONFIG, C.DIR, C.BOOK, C.LOG, C.REPORTS = tmp / "config.json", tmp, tmp / "tasks.json", tmp / "log.jsonl", tmp / "reports.jsonl"
srv = make_server("127.0.0.1", 0, server.app, threaded=True)
url = f"http://127.0.0.1:{srv.server_port}"
threading.Thread(target=srv.serve_forever, daemon=True).start()
c = C.init(url)
cfg = json.loads(C.CONFIG.read_text(encoding="utf-8")); cfg["quiet"] = ["00:00", "00:00"]; cfg["ask_wait_s"] = 6
C.CONFIG.write_text(json.dumps(cfg), encoding="utf-8")
server.TOKENS.update(boss=c["boss_token"], worker=c["worker_token"], drop=c["drop_token"])
W, B, D = c["worker_token"], c["boss_token"], c["drop_token"]

def http(path, token=None, body=None, timeout=10):
    data = json.dumps(body).encode() if body is not None else None
    h = {"Content-Type": "application/json"}
    if token: h["Authorization"] = f"Bearer {token}"
    try:
        with urllib.request.urlopen(urllib.request.Request(url + path, data=data, headers=h,
                                    method="POST" if data else "GET"), timeout=timeout) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, None

def inbox_talk(since=0):
    return [i for i in http(f"/chores/inbox?since={since}", W)[1]["items"] if i.get("type") == "talk"]

# ── 鑰匙 ──
check("手機鑰匙不能讀他說的話（那是電腦的）", http("/talk/heard", W)[0] == 401)
check("手機鑰匙不能冒充電腦回話", http("/talk/out", W, {"kind": "reply", "text": "x"})[0] == 401)
check("手機鑰匙不能讀回答", http("/talk/answers", W)[0] == 401)
check("電腦鑰匙不能冒充他講話", http("/talk/say", B, {"text": "x"})[0] == 401)
check("投遞鑰匙什麼都碰不到", all(http(p, D, b)[0] == 401 for p, b in
      (("/talk/say", {"text": "x"}), ("/talk/heard", None), ("/talk/out", {"kind": "reply", "text": "x"}), ("/talk/answer", {"ask_id": "a", "answer": "b"}))))
check("亂填 kind → 400", http("/talk/out", B, {"kind": "boss", "text": "x"})[0] == 400)
check("ask 沒 ask_id → 400", http("/talk/out", B, {"kind": "ask", "text": "x"})[0] == 400)

# ── ① 他對錶講一句 → 電腦收到 → 想 → 回錶 ──
st, r = http("/talk/say", W, {"text": "明天會下雨嗎", "t_phone": 111})
check("手機送他講的話", st == 200 and r["ok"])
check("手機重送同一句 → 去重", http("/talk/say", W, {"text": "明天會下雨嗎", "t_phone": 111})[1]["dup"] is True)
heard = http("/talk/heard?since=0", B)[1]["heard"]
check("電腦收到一句（不是兩句）", len(heard) == 1 and heard[0]["text"] == "明天會下雨嗎", heard)

got = {}
def computer_waits():
    t0 = time.time(); got["r"] = http(f"/talk/heard?since={heard[0]['id']}&wait=10", B)[1]; got["s"] = time.time() - t0
th = threading.Thread(target=computer_waits); th.start(); time.sleep(0.8)
http("/talk/say", W, {"text": "現在幾點", "t_phone": 112}); th.join(15)
check("長輪詢：電腦等著，他一講 2 秒內就收到", got.get("s", 99) < 2.5 and got["r"]["heard"][0]["text"] == "現在幾點", got.get("s"))

CALLS = []
WB.run_claude = lambda q, sysmsg: (CALLS.append((q, sysmsg)), "明天下午八成會下雨，出門帶傘。")[1]
res = WB.handle(heard[0], now=dt.datetime(2026, 1, 5, 14, 0))
check("腦：叫 claude 時帶了「最多兩句」的規矩和現在時間", CALLS and "最多兩句" in CALLS[-1][1] and "2026-01-05 14:00" in CALLS[-1][1])
t = inbox_talk()
check("回答進了手機收件匣：reply、會唸、對到他那句", t and t[-1]["kind"] == "reply" and t[-1]["text"] == "明天下午八成會下雨，出門帶傘。"
      and t[-1]["speak"] is True and t[-1]["to"] == str(heard[0]["id"]), t[-1:])

# 太複雜 → 錶上一句、詳細留電腦
WB.run_claude = lambda q, s: "這個要回電腦看，我把步驟記下來了。\n---詳細---\n1. 先跑測試\n2. 再改 main.py"
res = WB.handle({"text": "幫我把專案的 bug 修好", "id": 5}, now=dt.datetime(2026, 1, 5, 14, 1))
check("太複雜：錶上只有一句", res["text"] == "這個要回電腦看，我把步驟記下來了。", res)
check("太複雜：詳細寫進電腦 data/brain_log.md", "2. 再改 main.py" in (tmp / "brain_log.md").read_text(encoding="utf-8"))
long = "第一句很長很長。" * 3 + "第四句。" * 40
s, d = WB.split_answer(long)
check("回太長 → 切到兩句、註明完整的在電腦", s.endswith("（完整的在電腦上）") and len(s) < 140 and d, s)

# 安靜時段只震不唸
cfg["quiet"] = ["23:00", "07:00"]; C.CONFIG.write_text(json.dumps(cfg), encoding="utf-8")
WB.run_claude = lambda q, s: "現在凌晨兩點。"
WB.handle({"text": "現在幾點", "id": 6}, now=dt.datetime(2026, 1, 6, 2, 0))
check("安靜時段：回答照送，但不唸", inbox_talk()[-1]["speak"] is False)
cfg["quiet"] = ["00:00", "00:00"]; C.CONFIG.write_text(json.dumps(cfg), encoding="utf-8")

# 找不到 claude、逾時、上限
def boom(q, s): raise FileNotFoundError()
WB.run_claude = boom
check("找不到 claude → 老實說", "找不到 Claude Code" in WB.handle({"text": "x", "id": 7})["text"])
def slow(q, s): raise subprocess.TimeoutExpired("claude", 1)
WB.run_claude = slow
check("想太久 → 叫他回電腦問", "回電腦" in WB.handle({"text": "x", "id": 8})["text"])
cfg["brain_daily_cap"] = 3; C.CONFIG.write_text(json.dumps(cfg), encoding="utf-8")
WB.run_claude = lambda q, s: "好。"
check("一天上限到了 → 不再叫 Claude", "上限" in WB.handle({"text": "x", "id": 9})["text"])
cfg["brain_daily_cap"] = 50; C.CONFIG.write_text(json.dumps(cfg), encoding="utf-8")

# ── ② 電腦的 Claude 問他 ──
WA.idle_seconds = lambda: 9999          # 假裝他不在電腦前
def phone_answers(prefix, answer, delay=0.8):
    def go():
        time.sleep(delay)
        for _ in range(20):
            asks = [i for i in inbox_talk() if i["kind"] == "ask" and i["ask_id"].startswith(prefix) and not i.get("_done")]
            if asks:
                http("/talk/answer", W, {"ask_id": asks[-1]["ask_id"], "answer": answer, "t_phone": int(time.time() * 1000)}); return
            time.sleep(0.3)
    th = threading.Thread(target=go); th.start(); return th

perm = {"hook_event_name": "PermissionRequest", "tool_name": "Bash", "tool_input": {"command": "npm install", "description": "安裝套件"}}
th = phone_answers("p", "✅ 可以"); r = WA.handle(perm); th.join()
ask = [i for i in inbox_talk() if i["kind"] == "ask"][-1]
check("錶上那張：講人話、兩顆鈕", ask["text"] == "Claude 想要執行：安裝套件，可以嗎？" and ask["choices"] == ["✅ 可以", "🙅 不行"], ask)
check("✅ → allow（照官方格式）", r == {"hookSpecificOutput": {"hookEventName": "PermissionRequest", "decision": {"behavior": "allow"}}}, r)
th = phone_answers("p", "🙅 不行"); r = WA.handle(perm); th.join()
check("🙅 → deny，告訴 Claude 他的原話", r["hookSpecificOutput"]["decision"]["behavior"] == "deny" and "🙅 不行" in r["hookSpecificOutput"]["decision"]["message"], r)
th = phone_answers("p", "不要，我回去再看"); r = WA.handle(perm); th.join()
check("講「不要…」→ deny", r["hookSpecificOutput"]["decision"]["behavior"] == "deny")
th = phone_answers("p", "好啊"); r = WA.handle(perm); th.join()
check("講「好啊」→ allow", r["hookSpecificOutput"]["decision"]["behavior"] == "allow")
t0 = time.time(); r = WA.handle(perm)
check("沒回（等滿）→ deny，叫 Claude 別自己做、等他回電腦", r["hookSpecificOutput"]["decision"]["behavior"] == "deny"
      and "不要自己做" in r["hookSpecificOutput"]["decision"]["message"] and time.time() - t0 >= 5.5, r)
WA.idle_seconds = lambda: 10
check("他在電腦前（10 秒前動過滑鼠）→ 什麼都不回、不打擾錶", WA.handle(perm) is None)
WA.idle_seconds = lambda: 9999

qd = {"hook_event_name": "PreToolUse", "tool_name": "AskUserQuestion",
      "tool_input": {"questions": [{"question": "要用哪個資料庫？", "header": "DB", "options": [{"label": "SQLite", "description": "簡單"}, {"label": "Postgres", "description": "大"}], "multiSelect": False}]}}
th = phone_answers("q", "SQLite"); r = WA.handle(qd); th.join()
q = [i for i in inbox_talk() if i["kind"] == "ask" and i["ask_id"].startswith("q")][-1]
check("選擇題：選項變成錶上的按鈕", q["choices"] == ["SQLite", "Postgres"] and "要用哪個資料庫" in q["text"], q)
check("選擇題：回 allow＋updatedInput.answers（官方代答格式）",
      r["hookSpecificOutput"]["permissionDecision"] == "allow" and r["hookSpecificOutput"]["updatedInput"]["answers"] == {"要用哪個資料庫？": "SQLite"}
      and r["hookSpecificOutput"]["updatedInput"]["questions"] == qd["tool_input"]["questions"], r)
th = phone_answers("q", "我要 Postgres 好了"); r = WA.handle(dict(qd, hook_event_name="PermissionRequest")); th.join()
check("選擇題（PermissionRequest 版）：講的話對到選項", r["hookSpecificOutput"]["decision"]["updatedInput"]["answers"] == {"要用哪個資料庫？": "Postgres"}, r)
check("選擇題沒回 → 什麼都不回（照平常在螢幕問）", WA.handle(qd) is None)

WA.handle({"hook_event_name": "Stop", "last_assistant_message": "測試全部通過了。我改了三個檔案。下一步要部署嗎？還有很多細節。"})
n = inbox_talk()[-1]
check("Claude 做完 → 錶上一句（前兩句）", n["kind"] == "note" and n["text"] == "Claude 做完了：測試全部通過了。我改了三個檔案。", n)

srv_down = server.TOKENS["boss"]; server.TOKENS["boss"] = "換掉了"
check("信箱連不上（鑰匙不對）→ 不擋路，照平常", WA.handle(perm) is None)
server.TOKENS["boss"] = srv_down
good, C.PATIENCE_S = C.CONFIG.read_text(encoding="utf-8"), 0.2
C.CONFIG.write_text(good[:len(good) // 2], encoding="utf-8")          # 設定檔寫到一半
check("設定檔讀不到 → 不擋路，照平常（不會讓 Claude Code 看到一堆紅字）", WA.handle(perm) is None)
C.CONFIG.write_text(good, encoding="utf-8")

# ── 真的像 Claude Code 那樣叫它一次：另外開一個程序，JSON 從 stdin 進、從 stdout 出，兩頭都是 UTF-8 ──
real = tmp / "real"; shutil.copytree(HERE / "dispatcher", real, ignore=shutil.ignore_patterns("data", "config.json*", "__pycache__"))
(real / "config.json").write_text(json.dumps({**cfg, "ask_when_idle_min": 0}), encoding="utf-8")
env = {k: v for k, v in os.environ.items() if k not in ("PYTHONUTF8", "PYTHONIOENCODING")}
seen, new = {i["ask_id"] for i in inbox_talk() if i["kind"] == "ask"}, []
p = subprocess.Popen([sys.executable, str(real / "watch_ask.py")], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env)
p.stdin.write(json.dumps(perm, ensure_ascii=False).encode("utf-8")); p.stdin.close()
while p.poll() is None and not new:
    new = [i for i in inbox_talk() if i["kind"] == "ask" and i["ask_id"] not in seen]; time.sleep(0.1)
if new:
    http("/talk/answer", W, {"ask_id": new[0]["ask_id"], "answer": "✅ 可以", "t_phone": 999})
back = p.stdout.read().decode("utf-8", errors="replace"); p.wait(20)
check("hook 真的跑一次：指令說明是中文 → 錶上看到的字沒有壞", bool(new) and new[0]["text"] == "Claude 想要執行：安裝套件，可以嗎？", (new, back))
check("…按了 ✅ → stdout 是 Claude Code 讀得懂的 allow", '"behavior": "allow"' in back, back)

srv.shutdown()
print(f"\n{ok} 過、{fail} 沒過")
sys.exit(1 if fail else 0)
