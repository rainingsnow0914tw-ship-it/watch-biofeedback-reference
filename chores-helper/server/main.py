#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
🧺 家務信箱 Chores mailbox —— 很小的 Flask 伺服器，只當「信箱」，不做任何判斷。

    派工的電腦 ──POST /chores──▶  信箱  ◀──GET /chores/inbox── 做事的人的手機（長輪詢：等著，一有就回）
    派工的電腦 ◀─GET /chores/answers─ 信箱 ◀─POST /chores/answer── 他按了 ✅／🙅＋理由／⏰

三把鑰匙（Bearer token），互相打不開對方的門：
    BOSS_TOKEN   派工的電腦用：只能 POST /chores、GET /chores/answers、GET /chores/drops
    WORKER_TOKEN 做事的手機用：只能 GET /chores/inbox、POST /chores/answer
    DROP_TOKEN   （選配）給「想派工給你的人」：只能 POST /chores/drop 投一件進來。
                 看不到回答、看不到手機信箱、也不能直接推到手機——投進來的要等派工的電腦收下、排時間，才會叫人。
    → 任何一把被別人拿到，都碰不到另外兩把的東西。

資料只放記憶體（24 小時、每種最多 200 條）。伺服器重啟掉了也沒關係：
    派工那邊沒收到回答會照排程再叫一次；手機那邊回答沒送成功會一直重送（用 t_phone 去重）。

跑法：
    本機（同一個 Wi-Fi，最簡單）： python main.py --config ../dispatcher/config.json      # 預設 0.0.0.0:8080
    Cloud Run（出門也收得到）：    設環境變數 BOSS_TOKEN、WORKER_TOKEN，用 Procfile 的 gunicorn 起來
English: tiny in-memory mailbox with two bearer tokens. Local: `python main.py --config ../dispatcher/config.json`.
Cloud Run: set BOSS_TOKEN and WORKER_TOKEN env vars; the Procfile starts gunicorn.
"""
from __future__ import annotations
import argparse, hmac, json, os, sys, threading, time
from flask import Flask, request, jsonify, abort

MAX_ITEMS = 200
TTL_S = 24 * 3600
ANSWERS = ("done", "cant", "later")

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024      # 一則家務、一個回答都很小；太大的直接拒絕
_lock = threading.Lock()
_new = threading.Condition()          # 有新家務時叫醒正在等的手機（長輪詢）
LONG_POLL_MAX_S = 25
_q: dict[str, list] = {"chores": [], "answers": [], "drops": [], "heard": [], "talk_ans": []}
_seen = {"worker": 0.0}
TOKENS = {"boss": os.environ.get("BOSS_TOKEN", ""), "worker": os.environ.get("WORKER_TOKEN", ""),
          "drop": os.environ.get("DROP_TOKEN", "")}


# ─────────────── 小工具 ───────────────
def _auth(role: str) -> None:
    tok = TOKENS.get(role) or ""
    if not tok and role == "drop":
        abort(404)                       # 沒設 DROP_TOKEN＝投遞這扇門根本不存在
    if not tok:
        abort(503, f"伺服器沒設 {role.upper()}_TOKEN")
    if not hmac.compare_digest(request.headers.get("Authorization", ""), f"Bearer {tok}"):   # 常數時間比對
        abort(401)


def _push(kind: str, item: dict) -> dict:
    now_ms = int(time.time() * 1000)
    item = dict(item, id=now_ms, t_relay=now_ms)
    with _lock:
        q = _q[kind]
        while q and q[-1]["id"] >= item["id"]:       # 同一毫秒撞號就往後推
            item["id"] += 1
        q.append(item)
        cutoff = now_ms - TTL_S * 1000
        _q[kind] = [x for x in q if x["t_relay"] >= cutoff][-MAX_ITEMS:]
    with _new:
        _new.notify_all()                # 叫醒在等的人（手機等家務／回答，電腦等他說的話）
    return item


def _since(kind: str) -> list:
    try:
        since = int(request.args.get("since", "0") or "0")
    except ValueError:
        abort(400, "since 要是整數")
    cutoff = int(time.time() * 1000) - TTL_S * 1000
    with _lock:
        return [dict(x) for x in _q[kind] if x["id"] > since and x["t_relay"] >= cutoff]


def _wait_since(kind: str) -> list:
    """長輪詢：?wait=N（最多 25 秒）。沒東西就等，一有就回；每秒也自己看一次，不怕漏。"""
    try:
        wait = max(0, min(int(request.args.get("wait", "0") or "0"), LONG_POLL_MAX_S))
    except ValueError:
        abort(400, "wait 要是整數")
    deadline = time.time() + wait
    items = _since(kind)
    while not items and time.time() < deadline:
        with _new:
            _new.wait(timeout=min(1.0, max(0.0, deadline - time.time())))
        items = _since(kind)
    return items


def _body() -> dict:
    d = request.get_json(silent=True)
    if not isinstance(d, dict):
        abort(400, "body 要是 UTF-8 的 JSON 物件（Windows 上把中文直接打在 curl 指令裡常會壞掉，改存成檔用 --data-binary @檔名）")
    return d


def _short(v, n: int) -> str:
    return str(v or "").strip()[:n]


# ─────────────── 路由 ───────────────
@app.get("/health")
def health():
    """不用鑰匙。只說活著、兩把鑰匙有沒有設，不洩漏任何內容。"""
    return jsonify(ok=True, boss=bool(TOKENS["boss"]), worker=bool(TOKENS["worker"]), drop=bool(TOKENS["drop"]))


@app.post("/chores")
def post_chore():
    """派一件／再叫一次／收回：{task, text, n, choices[], cancel}。同一個 task 再派，手機會蓋掉舊的那張通知。"""
    _auth("boss")
    d = _body()
    task, text, cancel = _short(d.get("task"), 40), _short(d.get("text"), 300), bool(d.get("cancel", False))
    if not task or (not text and not cancel):
        abort(400, "要有 task；派工要有 text")
    raw = d.get("choices") if isinstance(d.get("choices"), list) else []
    choices = [_short(c, 20) for c in raw[:5] if _short(c, 20)]
    try:
        n = max(1, min(int(d.get("n", 1)), 999))
    except (TypeError, ValueError):
        n = 1
    item = _push("chores", {"task": task, "text": text, "n": n, "choices": choices, "cancel": cancel})
    return jsonify(ok=True, id=item["id"])


@app.get("/chores/inbox")
def inbox():
    """手機來看信箱。帶 ?wait=25＝長輪詢：沒東西就先等著，一有新家務馬上回（不用等下一個 30 秒）。
    為什麼：以前是手機每 30 秒問一次，試裝時實測平均晚 44 秒才跳。"""
    _auth("worker")
    _seen["worker"] = time.time()
    items = _wait_since("chores")
    _seen["worker"] = time.time()
    return jsonify(ok=True, now=int(time.time() * 1000), items=items)


@app.post("/chores/answer")
def answer():
    """他按了鈕：{task, ans: done|cant|later, reason, later_min, t_phone}。手機逾時重送 → 用 (task, ans, t_phone) 去重。"""
    _auth("worker")
    d = _body()
    task, ans = _short(d.get("task"), 40), _short(d.get("ans"), 8)
    if not task or ans not in ANSWERS:
        abort(400, "要有 task；ans 要是 done／cant／later")
    try:
        t_phone = int(d.get("t_phone") or 0)
        later = max(0, min(int(d.get("later_min") or 0), 1440))
    except (TypeError, ValueError):
        abort(400, "t_phone、later_min 要是整數")
    with _lock:
        dup = bool(t_phone) and any(x["task"] == task and x["ans"] == ans and x.get("t_phone") == t_phone
                                    for x in _q["answers"])
    if not dup:
        _push("answers", {"task": task, "ans": ans, "reason": _short(d.get("reason"), 300),
                          "later_min": later, "t_phone": t_phone})
    _seen["worker"] = time.time()
    return jsonify(ok=True, dup=dup)


@app.get("/chores/answers")
def answers():
    _auth("boss")
    seen = _seen["worker"]
    return jsonify(ok=True, answers=_since("answers"),
                   worker_s_ago=(int(time.time() - seen) if seen else None))


@app.post("/chores/drop")
def drop():
    """別人投一件進來：{text, at?, until?, kind?, from?}。只進「待收」，派工的電腦下一圈收下才排時間、才叫人。
    at／until 的寫法跟 chores.py add 一樣（'15:00'、'2027-06-30'、'+30'），用派工電腦的時區。"""
    _auth("drop")
    d = _body()
    text = _short(d.get("text"), 200)
    if not text:
        abort(400, "要有 text")
    kind = _short(d.get("kind") or "normal", 12)
    if kind not in ("normal", "urgent", "appliance", "long"):
        abort(400, "kind 要是 normal／urgent／appliance／long")
    with _lock:
        pending = len(_q["drops"])
    if pending >= MAX_ITEMS:
        abort(429, f"24 小時內投遞上限 {MAX_ITEMS} 件，太多了")
    item = _push("drops", {"text": text, "at": _short(d.get("at"), 25), "until": _short(d.get("until"), 25),
                           "kind": kind, "from": _short(d.get("from"), 20)})
    return jsonify(ok=True, id=item["id"])


@app.get("/chores/drops")
def drops():
    _auth("boss")
    return jsonify(ok=True, drops=_since("drops"))


# ─────────────── ⌚ 錶上阿寶：他對錶講一句 ⇄ 電腦上的 Claude ───────────────
# 錶 →（藍牙）→ 手機 App → POST /talk/say（手機鑰匙）→ 電腦 watch_brain.py 長輪詢 GET /talk/heard（電腦鑰匙）
# 電腦 → POST /talk/out（電腦鑰匙）→ 跟家務同一個收件匣（type=talk）→ 手機 → 叫醒錶：震、跳卡片、唸出來
# 電腦的 Claude 問他（watch_ask.py）→ /talk/out kind=ask → 錶上按鈕／講 → POST /talk/answer → 電腦 GET /talk/answers
TALK_KINDS = ("reply", "ask", "note")


@app.post("/talk/say")
def talk_say():
    """他對錶講的一句：{text, t_phone}。手機逾時重送 → 用 t_phone 去重。"""
    _auth("worker")
    d = _body()
    text = _short(d.get("text"), 500)
    if not text:
        abort(400, "要有 text")
    try:
        t_phone = int(d.get("t_phone") or 0)
    except (TypeError, ValueError):
        abort(400, "t_phone 要是整數")
    with _lock:
        old = next((x for x in _q["heard"] if t_phone and x.get("t_phone") == t_phone), None)
    item = old or _push("heard", {"text": text, "t_phone": t_phone})
    _seen["worker"] = time.time()
    return jsonify(ok=True, id=item["id"], dup=bool(old))


@app.get("/talk/heard")
def talk_heard():
    _auth("boss")
    return jsonify(ok=True, heard=_wait_since("heard"))


@app.post("/talk/out")
def talk_out():
    """電腦 → 錶：{kind: reply|ask|note, text, to?, ask_id?, choices[]?, speak?}。
    reply＝回答他問的（to＝他那句的 id）；ask＝Claude 問他（ask_id，錶上變按鈕）；note＝通知一句（例如 Claude 做完了）。"""
    _auth("boss")
    d = _body()
    kind, text = _short(d.get("kind"), 8), _short(d.get("text"), 400)
    if kind not in TALK_KINDS or not text:
        abort(400, "kind 要是 reply／ask／note，要有 text")
    raw = d.get("choices") if isinstance(d.get("choices"), list) else []
    choices = [_short(c, 24) for c in raw[:4] if _short(c, 24)]
    ask_id = _short(d.get("ask_id"), 40)
    if kind == "ask" and not ask_id:
        abort(400, "ask 要有 ask_id")
    item = _push("chores", {"type": "talk", "kind": kind, "text": text, "to": _short(d.get("to"), 20),
                            "ask_id": ask_id, "choices": choices, "speak": bool(d.get("speak", True)),
                            "task": f"talk-{ask_id or int(time.time() * 1000)}"})
    return jsonify(ok=True, id=item["id"])


@app.post("/talk/answer")
def talk_answer():
    """他在錶上回答 Claude 的問題：{ask_id, answer, t_phone}。"""
    _auth("worker")
    d = _body()
    ask_id, ans = _short(d.get("ask_id"), 40), _short(d.get("answer"), 300)
    if not ask_id or not ans:
        abort(400, "要有 ask_id、answer")
    try:
        t_phone = int(d.get("t_phone") or 0)
    except (TypeError, ValueError):
        abort(400, "t_phone 要是整數")
    with _lock:
        dup = bool(t_phone) and any(x["ask_id"] == ask_id and x.get("t_phone") == t_phone for x in _q["talk_ans"])
    if not dup:
        _push("talk_ans", {"ask_id": ask_id, "answer": ans, "t_phone": t_phone})
    _seen["worker"] = time.time()
    return jsonify(ok=True, dup=dup)


@app.get("/talk/answers")
def talk_answers():
    _auth("boss")
    return jsonify(ok=True, answers=_wait_since("talk_ans"))


# ─────────────── 本機跑 ───────────────
def main(argv=None):
    for out in (sys.stdout, sys.stderr):
        try:
            out.reconfigure(encoding="utf-8")      # Windows 中文主控台（cp950）印 emoji 會炸；錯誤訊息被別的程式接走時會變亂碼
        except Exception:
            pass
    p = argparse.ArgumentParser(description="🧺 家務信箱（本機版）")
    p.add_argument("--config", help="dispatcher/config.json（chores.py init 產生的），從裡面讀兩把鑰匙")
    p.add_argument("--host", default="0.0.0.0", help="0.0.0.0＝同一個 Wi-Fi 的手機連得到")
    p.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8080")))
    o = p.parse_args(argv)
    if o.config:
        c = json.loads(open(o.config, encoding="utf-8-sig").read())      # -sig：跟 chores.py 一樣，編輯器多塞的 BOM 也讀得懂
        TOKENS["boss"] = TOKENS["boss"] or c.get("boss_token", "")
        TOKENS["worker"] = TOKENS["worker"] or c.get("worker_token", "")
        TOKENS["drop"] = TOKENS["drop"] or c.get("drop_token", "")
    if not (TOKENS["boss"] and TOKENS["worker"]):
        raise SystemExit("沒有鑰匙：先跑 python ../dispatcher/chores.py init，再用 --config 指給我；或設 BOSS_TOKEN、WORKER_TOKEN")
    print(f"🧺 家務信箱開著：http://{o.host}:{o.port}  （Ctrl+C 關掉）")
    app.run(host=o.host, port=o.port, threaded=True)


if __name__ == "__main__":
    main()
