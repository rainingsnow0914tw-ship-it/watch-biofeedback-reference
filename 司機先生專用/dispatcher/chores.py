#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""
🧺 派工 Chores dispatcher —— 家裡的「記性」：記下要做的事、到點叫人、沒打勾就再叫、把回答原話轉給派工的人。

為什麼：生活小事一直「要記得」是心智負擔。誰忘了、誰催了，兩個人都不舒服。
    → 讓電腦記、電腦叫、電腦原話傳話；人只要按 ✅／🙅／⏰。

路：這支 POST 信箱 /chores → 做事的人手機上的 App（../app）跳通知 ✅／🙅＋理由／⏰（三星錶會自動鏡像同一張通知）
    → 他按 → 信箱 /chores/answer → 這支 GET /chores/answers → 改任務本 → report() 告訴派工的人一句。

只用 Python 標準函式庫（3.10 以上）。所有東西存在這個資料夾的 data/（.gitignore 擋著）。

用法：
    python chores.py init --url http://192.168.0.23:8080    # 第一次：產生兩把鑰匙，寫 config.json
    python chores.py add "喝水"                               # 現在派
    python chores.py add "去超商買牛奶" --at 15:00 --kind urgent --until 16:00
    python chores.py add "訂機票" --kind long --until 2027-02-05
    python chores.py list                 # 看任務本
    python chores.py cancel <id>          # 不用做了（他手機上那張也會消失）
    python chores.py tick                 # 收回答＋該叫的叫，跑一圈
    python chores.py run                  # 一直跑（每 10 秒一圈，Ctrl+C 停）
    python chores.py status               # 他手機多久前來看過信箱
    python chores.py env                  # 印出 Cloud Run 要的 BOSS_TOKEN=…,WORKER_TOKEN=…,DROP_TOKEN=…（路線 B 用）
    python chores.py drop-key             # 印出給「想派工給你的人」的投遞鑰匙（只能投、什麼都讀不到）

規矩（寫在程式裡，不靠人記）：
    · 只叫做事的人：派工的人只在 ✅ 打勾、🙅 做不到（理由原話）、⌛ 期限過了 三個時候收到一句。
    · 語氣中性：不跟他說「有人在等」，也不跟派工的人說「他又沒做」。
    · 他睡覺不叫（config.json 的 quiet，預設 00:00–09:00）。
English: a tiny "household memory". add / list / cancel / tick / run / status. Standard library only.
"""
from __future__ import annotations
import argparse, datetime as dt, json, random, secrets, string, sys, time, urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
CONFIG = HERE / "config.json"
DIR = HERE / "data"
BOOK = DIR / "tasks.json"
LOG = DIR / "log.jsonl"
REPORTS = DIR / "reports.jsonl"

RUN_EVERY_S = 10   # run 多久一圈：收回答、收投遞、該叫的叫。12-09 路人實測 30 秒太慢，改 10。
# 沒打勾多久再叫一次（分鐘）。long 另外算（long_gap）。
GAP = {"normal": 30, "urgent": 10, "appliance": 20}
KINDS = ("normal", "urgent", "appliance", "long")
OPEN = ("scheduled", "nagging", "later")
CHOICES = ["在忙，晚點做", "明天做", "出門了", "東西沒了"]   # 🙅 做不到時通知上可以直接點的理由，也可以自己講／打
DEFAULT_CFG = {"url": "", "boss_token": "", "worker_token": "", "drop_token": "", "quiet": ["00:00", "09:00"], "later_min": 30,
               "worker_name": "他"}


# ─────────────── 小工具 ───────────────
def _now() -> dt.datetime:
    return dt.datetime.now().replace(microsecond=0)


def cfg() -> dict:
    try:
        return {**DEFAULT_CFG, **json.loads(CONFIG.read_text(encoding="utf-8"))}
    except Exception:
        return dict(DEFAULT_CFG)


def load() -> dict:
    try:
        d = json.loads(BOOK.read_text(encoding="utf-8"))
    except Exception:
        d = {}
    d.setdefault("tasks", []); d.setdefault("ans_since", 0); d.setdefault("drop_since", 0)
    return d


def save(d: dict) -> None:
    DIR.mkdir(parents=True, exist_ok=True)
    tmp = BOOK.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(BOOK)


def log(**kw) -> None:
    try:
        DIR.mkdir(parents=True, exist_ok=True)
        with LOG.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"t": _now().isoformat(), **kw}, ensure_ascii=False) + "\n")
    except Exception:
        pass


def _in_window(now: dt.datetime, win) -> bool:
    """win＝["00:00","09:00"]；跨午夜也算（["23:00","07:00"]）。"""
    try:
        a, b = (dt.time.fromisoformat(x) for x in win)
    except Exception:
        return False
    t = now.time()
    return (a <= t < b) if a <= b else (t >= a or t < b)


def parse_when(s: str | None, now: dt.datetime) -> dt.datetime:
    """'15:00'（今天，過了就明天）、'2026-12-10 15:00'、'2027-02-05'（那天 23:59）、'+5'（5 分鐘後）、空＝現在。"""
    if not s:
        return now
    s = s.strip()
    if s.startswith("+"):
        return now + dt.timedelta(minutes=float(s[1:]))
    if len(s) <= 5 and ":" in s:
        t = dt.datetime.combine(now.date(), dt.time.fromisoformat(s.zfill(5)))
        return t if t >= now - dt.timedelta(minutes=1) else t + dt.timedelta(days=1)
    if len(s) == 10:
        return dt.datetime.combine(dt.date.fromisoformat(s), dt.time(23, 59))
    return dt.datetime.fromisoformat(s)


def long_gap(now: dt.datetime, until: dt.datetime | None) -> int:
    """long：離期限越近叫越密（分鐘）。>46 天每 3 天、26–46 天每天、25 天以內每 12 小時。"""
    if not until:
        return 24 * 60
    days = (until - now).total_seconds() / 86400
    return 72 * 60 if days > 46 else (24 * 60 if days > 25 else 12 * 60)


def gap_min(t: dict, now: dt.datetime) -> int:
    if t.get("kind") == "long":
        return long_gap(now, dt.datetime.fromisoformat(t["until"]) if t.get("until") else None)
    return int(t.get("gap") or GAP.get(t.get("kind"), 30))


def new_id(now: dt.datetime, taken=()) -> str:
    """月日時分＋4 個亂數字母；跟任務本裡已有的撞到就重抽（同一分鐘派好幾件也不會撞號）。"""
    taken = set(taken)
    while True:
        i = now.strftime("%m%d%H%M") + "".join(random.choices(string.ascii_lowercase, k=4))
        if i not in taken:
            return i


# ─────────────── 跟信箱講話（測試時可以換掉這三個） ───────────────
def _req(path: str, body: dict | None = None, timeout: float = 15) -> dict:
    c = cfg()
    if not c["url"] or not c["boss_token"]:
        raise RuntimeError("還沒設定：先跑 python chores.py init --url <信箱網址>")
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    r = urllib.request.Request(c["url"].rstrip("/") + path, data=data, method="POST" if data else "GET",
                               headers={"Authorization": f"Bearer {c['boss_token']}",
                                        "Content-Type": "application/json; charset=utf-8"})
    with urllib.request.urlopen(r, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def send_chore(body: dict) -> dict:
    return _req("/chores", body)


def get_answers(since: int) -> dict:
    return _req(f"/chores/answers?since={int(since)}")


def get_drops(since: int) -> dict:
    return _req(f"/chores/drops?since={int(since)}")


def report(text: str) -> None:
    """告訴派工的人。預設：印出來＋寫進 data/reports.jsonl。
    想讓它傳到你的手機、你的 AI、你的聊天軟體 → 換掉這個函式就好（其他地方不用動）。"""
    print(f"📣 {text}")
    try:
        DIR.mkdir(parents=True, exist_ok=True)
        with REPORTS.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"t": _now().isoformat(), "text": text}, ensure_ascii=False) + "\n")
    except Exception:
        pass


# ─────────────── 動作 ───────────────
def add(what: str, now: dt.datetime, at: str | None = None, kind: str = "normal", until: str | None = None,
        gap: int | None = None, src: str = "") -> dict:
    what = (what or "").strip()
    if not what:
        raise ValueError("要派什麼？")
    if kind not in KINDS:
        raise ValueError(f"kind 要是 {'／'.join(KINDS)}")
    if kind == "long" and not until:
        raise ValueError("long 要有 --until（期限），才知道要多常提醒")
    t_at = parse_when(at, now)
    t_until = parse_when(until, now) if until else None
    d = load()
    t = {"id": new_id(now, (x["id"] for x in d["tasks"])), "src": src, "what": what[:200], "kind": kind, "at": t_at.isoformat(),
         "until": t_until.isoformat() if t_until else None, "gap": gap, "status": "scheduled", "n": 0,
         "last": None, "next": t_at.isoformat(), "created": now.isoformat(), "history": []}
    d["tasks"].append(t); save(d)
    log(kind="add", id=t["id"], what=t["what"], at=t["at"], until=t["until"], k=kind)
    return t


def plan_line(t: dict, now: dt.datetime) -> str:
    """記下時讀回一句（排得對不對，一看就知道）。"""
    at = dt.datetime.fromisoformat(t["at"])
    when = "現在" if at <= now + dt.timedelta(minutes=1) else (f"{at:%H:%M}" if at.date() == now.date() else f"{at:%m/%d %H:%M}")
    s = f"好，{when}叫{cfg()['worker_name']}：{t['what']}"
    if t["kind"] == "long":
        s += f"。會一直提醒到打勾（期限 {t['until'][:10]}；越接近越常叫）"
    elif t.get("until"):
        s += f"（{dt.datetime.fromisoformat(t['until']):%H:%M} 前沒回就告訴你）"
    return s


def cancel(tid: str, now: dt.datetime, why: str = "cancel") -> bool:
    d = load()
    t = next((x for x in d["tasks"] if x["id"] == tid), None)
    if not t or t["status"] not in OPEN:
        return False
    t["status"] = "cancelled"; t["history"].append({"t": now.isoformat(), "what": why})
    save(d)
    try:
        send_chore({"task": tid, "cancel": True})
    except Exception as e:
        print(f"⚠ 收回時通知手機失敗（那張通知會留著，他按了也不會怎樣）：{e}")
    log(kind="cancel", id=tid, why=why)
    return True


def apply_answer(d: dict, a: dict, now: dt.datetime) -> str | None:
    t = next((x for x in d["tasks"] if x["id"] == a.get("task")), None)
    if not t:
        return None
    t["history"].append({"t": now.isoformat(), "ans": a.get("ans"), "reason": a.get("reason") or ""})
    if t["status"] not in OPEN:   # 已經打勾／收回了又按一次 → 只記，不再傳話
        return None
    who, ans = cfg()["worker_name"], a.get("ans")
    if ans == "done":
        t["status"] = "done"; t["done"] = now.isoformat()
        msg = f"✅ {who} {now:%H:%M} 打勾了：{t['what']}"
    elif ans == "cant":
        t["status"] = "cant"; t["reason"] = (a.get("reason") or "").strip()
        msg = f"🙅 {who}說做不到：{t['what']}" + (f"——「{t['reason']}」" if t["reason"] else "（沒說理由）")
    elif ans == "later":
        m = int(a.get("later_min") or cfg()["later_min"])
        t["status"] = "later"; t["next"] = (now + dt.timedelta(minutes=m)).isoformat()
        log(kind="later", id=t["id"], min=m)
        return None   # 晚點不吵派工的人
    else:
        return None
    log(kind="answer", id=t["id"], ans=ans, reason=t.get("reason", ""))
    report(msg)
    return msg


def tick(now: dt.datetime | None = None) -> list[str]:
    """收回答 → 該叫的叫 → 過期的告訴派工的人。回這一圈做了什麼。"""
    now = now or _now()
    did = take_drops(now)
    d = load()
    # ① 收回答
    try:
        r = get_answers(d["ans_since"])
        for a in r.get("answers") or []:
            apply_answer(d, a, now)
            did.append(f"回答 {a.get('task')} {a.get('ans')}")
            d["ans_since"] = max(d["ans_since"], int(a.get("id") or 0))
    except Exception as e:
        did.append(f"收回答失敗：{e}")
    # ② 叫／過期
    quiet = _in_window(now, cfg()["quiet"])
    for t in d["tasks"]:
        if t["status"] not in OPEN:
            continue
        if t.get("until") and now > dt.datetime.fromisoformat(t["until"]):
            t["status"] = "expired"
            report(f"⌛ 「{t['what']}」{cfg()['worker_name']}沒回，{dt.datetime.fromisoformat(t['until']):%m/%d %H:%M} 已經過了")
            try:
                send_chore({"task": t["id"], "cancel": True})
            except Exception:
                pass
            log(kind="expired", id=t["id"]); did.append(f"過期 {t['id']}")
            continue
        if now < dt.datetime.fromisoformat(t["next"]):
            continue
        if quiet:
            a, b = cfg()["quiet"]
            did.append(f"🌙 安靜時段（{a}–{b}）不叫：{t['what']}，{b} 再叫（要改：config.json 的 quiet）")
            continue
        n = t["n"] + 1
        text = f"🧺 {t['what']}" if n == 1 else f"🧺 第 {n} 次：{t['what']}"
        if t["kind"] == "long" and t.get("until"):
            text += f"（{t['until'][5:10].replace('-', '/')} 前）"
        try:
            r = send_chore({"task": t["id"], "text": text, "n": n, "choices": CHOICES})
            t["n"], t["status"], t["last"] = n, "nagging", now.isoformat()
            t["next"] = (now + dt.timedelta(minutes=gap_min(t, now))).isoformat()
            log(kind="send", id=t["id"], n=n, text=text, relay_id=r.get("id"))
            did.append(f"叫 {t['id']} 第 {n} 次")
        except Exception as e:
            did.append(f"叫 {t['id']} 失敗：{e}")   # next 不動，下一圈再試
    save(d)
    return did


def take_drops(now: dt.datetime) -> list[str]:
    """⓪ 別人用投遞鑰匙投進來的 → 收進任務本（之後跟自己派的一樣排時間、追叫、睡覺不叫）。"""
    did = []
    try:
        r = get_drops(load()["drop_since"])
    except Exception as e:
        return [f"收投遞失敗：{e}"]
    for x in r.get("drops") or []:
        who = x.get("from") or "別人"
        try:
            t = add(x.get("text", ""), now, x.get("at") or None, x.get("kind") or "normal", x.get("until") or None,
                    src=f"投遞：{who}")
            report(f"📥 {who}派來一件：{plan_line(t, now)}")
            did.append(f"收下投遞 {t['id']}")
        except Exception as e:
            report(f"⚠ {who}投來的「{x.get('text', '')}」收不下來：{e}")
            did.append(f"投遞收不下：{e}")
        d = load(); d["drop_since"] = max(d["drop_since"], int(x.get("id") or 0)); save(d)
    return did


def init(url: str, force: bool = False) -> dict:
    """產生兩把鑰匙、寫 config.json。已經有了就只改網址（鑰匙不換，免得手機要重設）。"""
    c = cfg() if CONFIG.exists() else dict(DEFAULT_CFG)
    if force or not c.get("boss_token"):
        c["boss_token"] = secrets.token_urlsafe(32)
    if force or not c.get("worker_token"):
        c["worker_token"] = secrets.token_urlsafe(32)
    if force or not c.get("drop_token"):
        c["drop_token"] = secrets.token_urlsafe(32)
    if url:
        c["url"] = url.rstrip("/")
    CONFIG.write_text(json.dumps(c, ensure_ascii=False, indent=1), encoding="utf-8")
    return c


# ─────────────── CLI ───────────────
def main(argv=None):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    p = argparse.ArgumentParser(description="🧺 派工 chores dispatcher")
    sub = p.add_subparsers(dest="cmd", required=True)
    i = sub.add_parser("init", help="產生鑰匙、設定信箱網址"); i.add_argument("--url", default="")
    i.add_argument("--new-keys", action="store_true", help="兩把鑰匙都換新（手機要重新貼）")
    a = sub.add_parser("add", help="派一件事"); a.add_argument("what"); a.add_argument("--at"); a.add_argument("--until")
    a.add_argument("--kind", default="normal", choices=KINDS); a.add_argument("--gap", type=int, help="幾分鐘再叫一次")
    sub.add_parser("list"); c = sub.add_parser("cancel"); c.add_argument("id")
    sub.add_parser("tick"); sub.add_parser("run"); sub.add_parser("status"); sub.add_parser("env"); sub.add_parser("drop-key")
    o = p.parse_args(argv)
    now = _now()
    if o.cmd == "init":
        c = init(o.url, o.new_keys)
        print(f"✅ 寫好了：{CONFIG}")
        print(f"信箱網址：{c['url'] or '（還沒設，之後再跑一次 init --url ...）'}")
        print("\n── 手機 App 要貼的兩樣（只給做事的人，不要貼到公開的地方）──")
        print(f"網址：{c['url']}")
        print(f"鑰匙：{c['worker_token']}")
        print("\n想讓家人／別人派工給你：python chores.py drop-key（給他們一把只能投遞的鑰匙）")
    elif o.cmd == "add":
        t = add(o.what, now, o.at, o.kind, o.until, o.gap)
        print(plan_line(t, now), f"［{t['id']}］")
        print("\n".join(tick(now)) or "（還沒到時間）")
    elif o.cmd == "list":
        for t in load()["tasks"][-30:]:
            print(f"{t['id']}  {t['status']:<9} 第{t['n']}次  {t['what']}  下次 {t['next'][5:16]}"
                  + (f"  理由：{t['reason']}" if t.get("reason") else ""))
    elif o.cmd == "cancel":
        print("收回了" if cancel(o.id, now) else "找不到，或已經結束了")
    elif o.cmd == "tick":
        print("\n".join(tick(now)) or "（沒事）")
    elif o.cmd == "run":
        print(f"🧺 派工守著（每 {RUN_EVERY_S} 秒一圈，Ctrl+C 停）")
        while True:
            for line in tick():
                print(f"[{_now():%H:%M:%S}] {line}")
            time.sleep(RUN_EVERY_S)
    elif o.cmd == "env":
        c = cfg()
        if not c["boss_token"]:
            raise SystemExit("還沒有鑰匙：先跑 python chores.py init")
        print(f"BOSS_TOKEN={c['boss_token']},WORKER_TOKEN={c['worker_token']},DROP_TOKEN={c['drop_token']}")
    elif o.cmd == "drop-key":
        c = cfg()
        if not c["drop_token"]:
            raise SystemExit("還沒有投遞鑰匙：跑 python chores.py init（舊的設定會補上這把，其他兩把不換）")
        print("── 給想派工給你的人（只能投遞，讀不到回答、看不到你的信箱）──")
        print(f"信箱網址：{c['url']}")
        print(f"投遞鑰匙：{c['drop_token']}")
        print(f"投法：POST {c['url']}/chores/drop，Header「Authorization: Bearer <投遞鑰匙>」，"
              'body {"text": "喝水", "at": "15:00", "until": "16:00", "kind": "urgent", "from": "名字"}')
    elif o.cmd == "status":
        s = get_answers(10 ** 15).get("worker_s_ago")
        print("手機還沒來看過信箱（App 設好了嗎？）" if s is None else f"手機 {s} 秒前來看過信箱")


if __name__ == "__main__":
    main()
