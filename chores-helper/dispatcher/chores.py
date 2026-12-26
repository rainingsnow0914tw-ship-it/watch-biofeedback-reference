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
    python chores.py init --url http://192.168.x.x:8080     # 第一次：產生三把鑰匙，寫 config.json（x.x 換成你電腦的 IP）
    python chores.py add "喝水"                               # 現在派
    python chores.py add "去超商買牛奶" --at 15:00 --kind urgent --until 16:00
    python chores.py add "續約網路" --kind long --until 2027-06-30
    python chores.py list                 # 看任務本
    python chores.py cancel <id>          # 不用做了（他手機上那張也會消失）
    python chores.py tick                 # 收回答＋該叫的叫，跑一圈
    python chores.py run                  # 一直跑（每 10 秒一圈，Ctrl+C 停）
    python chores.py status               # 他手機多久前來看過信箱
    python chores.py env                  # 印出 Cloud Run 要的 BOSS_TOKEN=…,WORKER_TOKEN=…,DROP_TOKEN=…（路線 B 用）
    python chores.py drop-key             # 印出給「想派工給你的人」的投遞鑰匙（只能投、什麼都讀不到）

兩個視窗可以同時開：一個 run 一直守著，另一個隨時 add／cancel／list。任務本不會互相蓋掉（怎麼做到的，看下面「檔案」那一段）。

規矩（寫在程式裡，不靠人記）：
    · 只叫做事的人：派工的人只在 ✅ 打勾、🙅 做不到（理由原話）、⌛ 期限過了 三個時候收到一句。
    · 語氣中性：不跟他說「有人在等」，也不跟派工的人說「他又沒做」。
    · 他睡覺不叫（config.json 的 quiet，預設 23:00–07:00；這是示範值，請改成自己家的）。
    · 讀不到、存不進去就停手並且講出來：不把讀不到當成「沒有任務」，也不先叫了人才發現記不下來。
English: a tiny "household memory". add / list / cancel / tick / run / status. Standard library only.
Safe to use from two windows at once (one `run`, one for add/cancel); see `book()`.
"""
from __future__ import annotations
import argparse, contextlib, copy, datetime as dt, json, os, random, secrets, shutil, string, sys, time, urllib.request
from pathlib import Path
try:
    import msvcrt                # Windows 的檔案鎖
except ImportError:
    import fcntl                 # Mac／Linux 的檔案鎖
    msvcrt = None

HERE = Path(__file__).resolve().parent
CONFIG = HERE / "config.json"
DIR = HERE / "data"
BOOK = DIR / "tasks.json"
LOG = DIR / "log.jsonl"
REPORTS = DIR / "reports.jsonl"

RUN_EVERY_S = 10   # run 多久一圈：收回答、收投遞、該叫的叫。原本 30 秒，試裝時實測手機平均晚四十幾秒才跳，太慢
HOLD_MIN = 2       # 「這一件我來叫」先佔住幾分鐘（見 nag）。要比送一次信箱最慢的時間長：連線、等回話各給 15 秒
PATIENCE_S = 3.0   # 檔案正被別的程式開著，最多等幾秒。防毒、備份看一個小檔多半一下就放開；等更久，打 add 的人會以為當掉了
QUEUE_S = 15.0     # 另一個視窗正在改同一個檔，最多排隊幾秒。對方最慢是「讀等滿＋存等滿」兩個 PATIENCE_S，留一倍多
# 沒打勾多久再叫一次（分鐘）。long 另外算（long_gap）。
GAP = {"normal": 30, "urgent": 10, "appliance": 20}
KINDS = ("normal", "urgent", "appliance", "long")
OPEN = ("scheduled", "nagging", "later")
CHOICES = ["在忙，晚點做", "明天做", "出門了", "東西沒了"]   # 🙅 做不到時通知上可以直接點的理由，也可以自己講／打
DEFAULT_CFG = {"url": "", "boss_token": "", "worker_token": "", "drop_token": "", "quiet": ["23:00", "07:00"], "later_min": 30,
               "worker_name": "他"}


def _now() -> dt.datetime:
    return dt.datetime.now().replace(microsecond=0)


# ─────────────── 檔案：讀、存、排隊 ───────────────
# 說明書教人同時開兩個視窗，兩個程式寫的是同一本 tasks.json。會壞在三個地方，這一段就是在擋這三個：
#   一、讀不到，被當成空的。防毒、備份剛好開著那個檔的一瞬間，Windows 會拒絕別人讀。把這一下當成「沒有任務」，
#       接著加一件存回去，原本的任務就全部不見，而且沒有任何錯誤訊息。
#       → 沒有這個檔，才叫空的。有檔卻讀不到：等一下再試，還是不行就停手，一個字都不寫。
#   二、拿著舊的一份去等網路。一圈要跟信箱講好幾次話，慢的時候等十幾秒；等完才把手上那份整本存回去，
#       這段時間另一個視窗加的、收回的就被蓋掉。
#       → 改任務本只有 book() 一條路：排隊、重讀、改、存、放開。等網路的時候手上不留舊的。
#   三、存檔被拒絕。先寫在旁邊、再整個換過去是對的，但正式檔被別的程式開著時，Windows 連換都不准。
#       → 一樣等一下再試；真的存不進去就講出來，不假裝有記。
class FileTrouble(RuntimeError):
    """檔案在那裡，但是現在讀不到、存不進去、或排不到。接到的人不要拿空的代替，停下來照實說。"""


def _again(secs: float, slowest: float = 0.1):
    """「等一下再試」的節奏：for last in _again(3.0): 試一次。從 0.01 秒起跳、越等越久，總共 secs 秒；last=True＝這是最後一次。
    起跳要短：這種被拒絕常常幾毫秒就過了，一開始就等半秒，每存一次檔都會頓一下。"""
    end, nap = time.monotonic() + secs, 0.01
    while time.monotonic() < end:
        yield False
        time.sleep(nap); nap = min(nap * 2, slowest)
    yield True


def _why(e: Exception) -> str:
    if isinstance(e, PermissionError):
        return "正被別的程式開著，或沒有權限"
    return f"內容看不懂：{e}" if isinstance(e, ValueError) else str(e)


def _read_json(path: Path) -> dict | None:
    """讀一個 JSON 檔。None＝真的沒有這個檔（第一次用）。有檔卻讀不到：等一下再試，等滿 PATIENCE_S 丟 FileTrouble。"""
    for last in _again(PATIENCE_S):
        try:
            d = json.loads(path.read_text(encoding="utf-8-sig"))    # -sig：有些編輯器存檔會在最前面多塞一個看不見的 BOM
            if not isinstance(d, dict):
                raise ValueError("整份要是一個 {…}")
            return d
        except FileNotFoundError:
            return None
        except (OSError, ValueError) as e:      # OSError：正被別的程式開著。ValueError：別人寫到一半，或手動改漏了一個逗號
            if last:
                raise FileTrouble(f"{path.name} 讀不到（{_why(e)}）。先不動它，等一下再試一次；一直這樣的話看說明書「卡住了」。檔案在 {path}") from e


def _write_json(path: Path, d: dict) -> None:
    """先寫在旁邊的 .tmp，再整個換過去：別人讀到的不是舊的整份、就是新的整份，不會讀到寫一半的。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp, wrote = path.with_name(path.name + ".tmp"), False
    text = json.dumps(d, ensure_ascii=False, indent=1)
    for last in _again(PATIENCE_S):
        try:
            if not wrote:                       # 只寫一次，後面只重試「換」：每次重寫，防毒又會重新看一遍
                with tmp.open("w", encoding="utf-8") as f:
                    f.write(text); f.flush(); os.fsync(f.fileno())    # 真的落到硬碟才換，不然剛好斷電，換過去的可能是空的
                if not msvcrt and path.exists():
                    shutil.copymode(path, tmp)  # Mac／Linux：你把 config.json 設成只有自己能看（chmod 600）的話，換過去之後還是。
                                                # Windows 不抄：正式檔被設成唯讀時，暫存檔會跟著唯讀、刪不掉，之後改回來也永遠存不進去
                wrote = True
            os.replace(tmp, path)
            return
        except OSError as e:
            if last or not isinstance(e, PermissionError):    # 不是被佔著（例如硬碟滿了），等也沒用
                with contextlib.suppress(OSError):
                    tmp.unlink()                # config.json 的暫存檔裡有鑰匙，不要留在那裡
                raise FileTrouble(f"{path.name} 存不進去（{_why(e)}）。這次沒有存，等一下再試一次；檔案在 {path}") from e


@contextlib.contextmanager
def _one_at_a_time(path: Path, wait_s: float | None = None):
    """同一時間只有一個程式能改 path，其他的排隊。
    鎖的是旁邊的 path.lock，用的是作業系統的鎖：視窗被直接關掉、程式當掉，系統會自己放開。
    （拿「檔案在不在」當鎖的話，當掉一次就留下一把沒有人會去開的鎖。）"""
    wait_s = QUEUE_S if wait_s is None else wait_s
    path.parent.mkdir(parents=True, exist_ok=True)
    for last in _again(wait_s, slowest=0.03):
        fd = None
        try:
            fd = os.open(path.with_name(path.name + ".lock"), os.O_RDWR | os.O_CREAT)
            if msvcrt:
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            else:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            break
        except OSError as e:
            if fd is not None:
                os.close(fd)
            if last:
                raise FileTrouble(f"等了 {wait_s:.0f} 秒還輪不到改 {path.name}，這次沒有改。是不是有另一個視窗停住了？") from e
    try:
        yield
    finally:
        try:
            if msvcrt:
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        finally:
            os.close(fd)


def load() -> dict:
    """看一眼任務本（只看。要改一定走 book()）。沒有這個檔＝還沒派過任何事，才是空的。"""
    d = _read_json(BOOK) or {}
    d.setdefault("tasks", []); d.setdefault("ans_since", 0); d.setdefault("drop_since", 0)
    return d


@contextlib.contextmanager
def book():
    """改任務本的唯一一條路：排隊 → 重讀最新的 → 你改 → 有變才存 → 放開。

        with book() as d:
            d["tasks"].append(...)

    縮排進去的這一段，別的視窗都在等，所以裡面只改資料：不上網、不 print（舊式的 Windows 主控台被滑鼠點到、
    進入選取模式時，print 可能會停在那裡）、也不要再開一個 book()（會等到自己）。中途出錯就什麼都不存。"""
    with _one_at_a_time(BOOK):
        d = load()
        before = copy.deepcopy(d)
        yield d
        if d != before:
            _write_json(BOOK, d)


def _append(path: Path, **kw) -> None:
    """往紀錄檔最後面加一行。也要排隊：兩個程式同時往同一個檔後面加，Windows 上會互相蓋掉（實測兩邊各加 4000 行，三次少了三百多到六百多行）。"""
    line = json.dumps({"t": _now().isoformat(), **kw}, ensure_ascii=False) + "\n"
    with _one_at_a_time(path, 2.0):
        for last in _again(1.0):
            try:
                with path.open("a", encoding="utf-8") as f:
                    f.write(line)
                return
            except PermissionError:
                if last:
                    raise


def log(**kw) -> None:
    try:
        _append(LOG, **kw)
    except Exception:
        pass


def cfg() -> dict:
    """設定。沒有 config.json 才用預設；有檔卻讀不到會丟 FileTrouble，不退回預設：
    預設的安靜時段不是你設的那一段，退回去的那一下，剛好會在你說好不叫的時間叫人。"""
    return {**DEFAULT_CFG, **(_read_json(CONFIG) or {})}


# ─────────────── 小工具 ───────────────
def _in_window(now: dt.datetime, win) -> bool:
    """win＝["23:00","07:00"]；跨午夜也算。"""
    try:
        a, b = (dt.time.fromisoformat(x) for x in win)
    except Exception:
        return False
    t = now.time()
    return (a <= t < b) if a <= b else (t >= a or t < b)


def parse_when(s: str | None, now: dt.datetime) -> dt.datetime:
    """'15:00'（今天，過了就明天）、'2026-12-10 15:00'、'2027-06-30'（那天 23:59）、'+5'（5 分鐘後）、空＝現在。"""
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
    t = dt.datetime.fromisoformat(s)
    # 帶時區的寫法（2026-12-24T09:00+09:00，很多程式預設就這樣寫）→ 換成這台電腦的時間。原樣收下的話，
    # 帶時區的跟沒帶的不能比大小，之後每一圈都會停在這一件，別人投一件進來就能讓全部的家務都沒人叫。
    return t.astimezone().replace(tzinfo=None) if t.tzinfo else t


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
        _append(REPORTS, text=text)
    except Exception:
        pass


def _tell(text: str) -> None:
    """叫 report()。它是給人換掉的，換成會上網的版本就有可能失敗；失敗只記一筆，不能讓整圈停在那裡、後面的家務都沒人叫。"""
    try:
        report(text)
    except Exception as e:
        log(kind="report_failed", text=text, err=str(e)[:200])


# ─────────────── 動作 ───────────────
def _find(d: dict, tid: str) -> dict | None:
    return next((x for x in d["tasks"] if x["id"] == tid), None)


def _put(d: dict, what: str, now: dt.datetime, at: str | None = None, kind: str = "normal", until: str | None = None,
         gap: int | None = None, src: str = "") -> dict:
    """檢查、排好時間、放進任務本 d。只動手上這份，存檔是 book() 的事。"""
    what = (what or "").strip()
    if not what:
        raise ValueError("要派什麼？")
    if kind not in KINDS:
        raise ValueError(f"kind 要是 {'／'.join(KINDS)}")
    if kind == "long" and not until:
        raise ValueError("long 要有 --until（期限），才知道要多常提醒")
    t_at = parse_when(at, now)
    t_until = parse_when(until, now) if until else None
    t = {"id": new_id(now, (x["id"] for x in d["tasks"])), "src": src, "what": what[:200], "kind": kind, "at": t_at.isoformat(),
         "until": t_until.isoformat() if t_until else None, "gap": gap, "status": "scheduled", "n": 0,
         "last": None, "next": t_at.isoformat(), "created": now.isoformat(), "history": []}
    d["tasks"].append(t)
    return t


def _log_add(t: dict) -> None:
    log(kind="add", id=t["id"], what=t["what"], at=t["at"], until=t["until"], k=t["kind"])


def add(what: str, now: dt.datetime, at: str | None = None, kind: str = "normal", until: str | None = None,
        gap: int | None = None, src: str = "") -> dict:
    with book() as d:
        t = _put(d, what, now, at, kind, until, gap, src)
    _log_add(t)
    return t


def plan_line(t: dict, now: dt.datetime, c: dict | None = None) -> str:
    """記下時讀回一句（排得對不對，一看就知道）。"""
    at = dt.datetime.fromisoformat(t["at"])
    when = "現在" if at <= now + dt.timedelta(minutes=1) else (f"{at:%H:%M}" if at.date() == now.date() else f"{at:%m/%d %H:%M}")
    s = f"好，{when}叫{(c or cfg())['worker_name']}：{t['what']}"
    if t["kind"] == "long":
        s += f"。會一直提醒到打勾（期限 {t['until'][:10]}；越接近越常叫）"
    elif t.get("until"):
        s += f"（{dt.datetime.fromisoformat(t['until']):%H:%M} 前沒回就告訴你）"
    return s


def _recall(tid: str) -> str:
    """請手機把這件的通知收掉。回空字串＝送到了；沒送到回原因（那張會留著，他按了也不會怎樣）。"""
    try:
        send_chore({"task": tid, "cancel": True})
        return ""
    except Exception as e:
        return str(e) or type(e).__name__


def cancel(tid: str, now: dt.datetime, why: str = "cancel") -> bool:
    with book() as d:
        t = _find(d, tid)
        if not t or t["status"] not in OPEN:
            return False
        t["status"] = "cancelled"; t["history"].append({"t": now.isoformat(), "what": why})
    err = _recall(tid)
    if err:
        print(f"⚠ 收回時通知手機失敗（那張通知會留著，他按了也不會怎樣）：{err}")
    log(kind="cancel", id=tid, why=why)
    return True


def apply_answer(d: dict, a: dict, now: dt.datetime, c: dict) -> str | None:
    """他按的鈕 → 改任務本 d。要告訴派工的人就回那一句，不用說就回 None。"""
    t = _find(d, a.get("task"))
    if not t:
        return None
    t["history"].append({"t": now.isoformat(), "ans": a.get("ans"), "reason": a.get("reason") or ""})
    if t["status"] not in OPEN:   # 已經打勾／收回了又按一次 → 只記，不再傳話
        return None
    who, ans = c["worker_name"], a.get("ans")
    if ans == "done":
        t["status"] = "done"; t["done"] = now.isoformat()
        return f"✅ {who} {now:%H:%M} 打勾了：{t['what']}"
    if ans == "cant":
        t["status"] = "cant"; t["reason"] = (a.get("reason") or "").strip()
        return f"🙅 {who}說做不到：{t['what']}" + (f"——「{t['reason']}」" if t["reason"] else "（沒說理由）")
    if ans == "later":            # 晚點不吵派工的人
        t["status"] = "later"; t["next"] = (now + dt.timedelta(minutes=int(a.get("later_min") or c["later_min"]))).isoformat()
    return None


def tick(now: dt.datetime | None = None) -> list[str]:
    """跑一圈：收投遞 → 收回答 → 該叫的叫、過期的告訴派工的人。回這一圈做了什麼。
    now 是給測試用的假時間；平常每一步都重看一次現在幾點（光是等網路就可能過了一分鐘）。"""
    clock = (lambda: now) if now else _now
    did: list[str] = []
    try:
        c = cfg()
        take_drops(clock, c, did)
        take_answers(clock, c, did)
        nag(clock, c, did)
    except FileTrouble as e:      # 檔案讀不到、存不進去：這一圈停在這裡，下一圈再來。已經存好的不受影響
        did.append(f"⚠ {e}")
    return did


def take_drops(clock, c: dict, did: list[str]) -> None:
    """① 別人用投遞鑰匙投進來的 → 收進任務本（之後跟自己派的一樣排時間、追叫、睡覺不叫）。"""
    since = load()["drop_since"]
    try:
        drops = get_drops(since).get("drops") or []
    except Exception as e:
        did.append(f"收投遞失敗：{e}")
        return
    for x in drops:
        who, now, i, t, bad = x.get("from") or "別人", clock(), int(x.get("id") or 0), None, None
        with book() as d:
            if i <= d["drop_since"]:
                continue          # 另一個視窗剛剛收走了
            d["drop_since"] = i   # 「收過了」跟「放進任務本」一次存。分兩次的話，中間被關掉，重開又會收一次
            try:
                t = _put(d, x.get("text", ""), now, x.get("at") or None, x.get("kind") or "normal", x.get("until") or None,
                         src=f"投遞：{who}")
            except Exception as e:
                bad = e
        if t:
            _log_add(t); did.append(f"收下投遞 {t['id']}")
            _tell(f"📥 {who}派來一件：{plan_line(t, now, c)}")
        else:
            did.append(f"投遞收不下：{bad}")
            _tell(f"⚠ {who}投來的「{x.get('text', '')}」收不下來：{bad}")


def take_answers(clock, c: dict, did: list[str]) -> None:
    """② 他按了什麼 → 改任務本，該說的跟派工的人說一句。先存好再說：反過來的話，存不進去的那段時間，同一句每一圈都會再說一次。"""
    since = load()["ans_since"]
    try:
        answers = get_answers(since).get("answers") or []
    except Exception as e:
        did.append(f"收回答失敗：{e}")
        return
    for a in answers:
        i, now, msg, bad = int(a.get("id") or 0), clock(), None, ""
        with book() as d:
            if i <= d["ans_since"]:
                continue          # 另一個視窗剛剛收走了
            d["ans_since"] = i
            try:
                msg = apply_answer(d, a, now, c)
            except Exception as e:      # 這一個處理不了就跳過它。停在這裡的話，每一圈都會再碰到同一個，後面的永遠收不到
                bad = f"（⚠ 處理不了，先跳過：{type(e).__name__} {e}）"
        did.append(f"回答 {a.get('task')} {a.get('ans')}{bad}")
        log(kind="answer", id=a.get("task"), ans=a.get("ans"), reason=a.get("reason") or "", min=a.get("later_min"))
        if msg:
            _tell(msg)


def _due(t: dict, now: dt.datetime) -> str:
    """這件現在該做什麼：expire＝期限過了、nag＝該叫了、空字串＝沒事。"""
    if t["status"] not in OPEN:
        return ""
    if t.get("until") and now > dt.datetime.fromisoformat(t["until"]):
        return "expire"
    return "nag" if now >= dt.datetime.fromisoformat(t["next"]) else ""


def nag(clock, c: dict, did: list[str]) -> None:
    """③ 該叫的叫、過期的收掉。有一件處理不了（例如手動改壞了時間）只跳過那一件，不能讓後面的都沒人叫。"""
    for seen in load()["tasks"]:
        try:
            _nag_one(seen, clock(), c, did)
        except FileTrouble:
            raise
        except Exception as e:
            did.append(f"⚠ 「{seen.get('what')}」處理不了，先跳過它：{type(e).__name__} {e}")


def _nag_one(seen: dict, now: dt.datetime, c: dict, did: list[str]) -> None:
    """一件一件來，分三步：先在任務本上佔住 → 放開任務本去送 → 回來記結果。
    佔住＝把 next 往後推 HOLD_MIN 分鐘、存檔。為什麼先佔住才送：
      · 兩個視窗會同時看到同一件該叫了。先佔到的去叫，另一個重讀時 next 已經在後面，就跳過，手機不會連響兩次。
      · 任務本存不進去的話，在叫人之前就停下來了。先送再記的話，記不成，下一圈又當成還沒叫過，手機每 10 秒響一次。
      · 送到一半視窗被關掉也不會漏：時間一到，下一圈會再叫。"""
    tid, todo = seen["id"], _due(seen, now)
    if not todo:
        return
    if todo == "nag" and _in_window(now, c["quiet"]):
        a, b = c["quiet"]
        did.append(f"🌙 安靜時段（{a}–{b}）不叫：{seen['what']}，{b} 再叫（要改：config.json 的 quiet）")
        return
    hold = (now + dt.timedelta(minutes=HOLD_MIN)).isoformat()
    with book() as d:
        t = _find(d, tid)
        if not t or _due(t, now) != todo:
            return                # 另一個視窗剛剛處理掉了
        before = (t["status"], t["next"])
        if todo == "expire":
            t["status"] = "expired"
        else:
            again = (now + dt.timedelta(minutes=gap_min(t, now))).isoformat()    # 叫人之前就算好；算不出來會停在這裡，不會叫了才發現
            t["status"], t["next"] = "nagging", hold
    if todo == "expire":
        log(kind="expired", id=tid); did.append(f"過期 {tid}")
        _tell(f"⌛ 「{t['what']}」{c['worker_name']}沒回，{dt.datetime.fromisoformat(t['until']):%m/%d %H:%M} 已經過了")
        _recall(tid)
        return
    n = t["n"] + 1
    text = f"🧺 {t['what']}" if n == 1 else f"🧺 第 {n} 次：{t['what']}"
    if t["kind"] == "long" and t.get("until"):
        text += f"（{t['until'][5:10].replace('-', '/')} 前）"
    try:
        r = send_chore({"task": tid, "text": text, "n": n, "choices": CHOICES})
    except Exception as e:
        did.append(f"叫 {tid} 失敗：{e}")
        with book() as d:         # 沒送成 → 放開，下一圈再試
            t = _find(d, tid)
            if t and (t["status"], t["next"]) == ("nagging", hold):
                t["status"], t["next"] = before
        return
    did.append(f"叫 {tid} 第 {n} 次")
    log(kind="send", id=tid, n=n, text=text, relay_id=r.get("id"))
    with book() as d:
        t = _find(d, tid)
        if t and (t["status"], t["next"]) == ("nagging", hold):
            t["n"], t["last"], t["next"] = n, now.isoformat(), again
        extra = not t or t["status"] != "nagging"
    if extra:                     # 送的這段時間，他按了鈕、或另一個視窗收回了 → 剛送出去的這張是多的，請手機收掉
        _recall(tid)


def init(url: str, force: bool = False) -> dict:
    """產生三把鑰匙、寫 config.json。已經有了就只改網址（鑰匙不換，免得手機要重設）。
    有 config.json 卻讀不到，會丟 FileTrouble、什麼都不寫：拿一份空的存回去，鑰匙和你改過的設定就全沒了，手機也要重設。"""
    c = cfg()
    if force or not c.get("boss_token"):
        c["boss_token"] = secrets.token_urlsafe(32)
    if force or not c.get("worker_token"):
        c["worker_token"] = secrets.token_urlsafe(32)
    if force or not c.get("drop_token"):
        c["drop_token"] = secrets.token_urlsafe(32)
    if url:
        c["url"] = url.rstrip("/")
    _write_json(CONFIG, c)
    return c


# ─────────────── CLI ───────────────
def main(argv=None):
    for out in (sys.stdout, sys.stderr):      # 失敗的訊息走 stderr。兩個都要轉，不然叫它的程式（例如你的 AI）接到的是亂碼，剛好看不懂「沒有記下來」
        try:
            out.reconfigure(encoding="utf-8")
        except Exception:
            pass
    p = argparse.ArgumentParser(description="🧺 派工 chores dispatcher")
    sub = p.add_subparsers(dest="cmd", required=True)
    i = sub.add_parser("init", help="產生鑰匙、設定信箱網址"); i.add_argument("--url", default="")
    i.add_argument("--new-keys", action="store_true", help="三把鑰匙都換新（手機要重新貼）")
    a = sub.add_parser("add", help="派一件事"); a.add_argument("what"); a.add_argument("--at"); a.add_argument("--until")
    a.add_argument("--kind", default="normal", choices=KINDS); a.add_argument("--gap", type=int, help="幾分鐘再叫一次")
    sub.add_parser("list"); c = sub.add_parser("cancel"); c.add_argument("id")
    sub.add_parser("tick"); sub.add_parser("run"); sub.add_parser("status"); sub.add_parser("env"); sub.add_parser("drop-key")
    o = p.parse_args(argv)
    try:
        _do(o, _now())
    except FileTrouble as e:
        raise SystemExit(f"⚠ {e}")


def _do(o, now: dt.datetime) -> None:
    if o.cmd == "init":
        if "192.168.x.x" in o.url.lower():
            raise SystemExit("⚠ 192.168.x.x 是說明書上的樣子，要換成你電腦自己的 IP（Windows 打 ipconfig，看 IPv4 那一行）。這次沒有存")
        c = init(o.url, o.new_keys)
        print(f"✅ 寫好了：{CONFIG}")
        print(f"信箱網址：{c['url'] or '（還沒設，之後再跑一次 init --url ...）'}")
        print("\n── 手機 App 要貼的兩樣（只給做事的人，不要貼到公開的地方）──")
        print(f"網址：{c['url']}")
        print(f"鑰匙：{c['worker_token']}")
        print("\n想讓家人／別人派工給你：python chores.py drop-key（給他們一把只能投遞的鑰匙）")
    elif o.cmd == "add":
        try:
            c = cfg()             # 設定讀不到就先停。記下來之後才停，人會以為沒記成、再打一次
            t = add(o.what, now, o.at, o.kind, o.until, o.gap)
        except (FileTrouble, ValueError) as e:
            raise SystemExit(f"⚠ 「{o.what}」沒有記下來：{e}")
        print(plan_line(t, now, c), f"［{t['id']}］")
        did = tick()
        if dt.datetime.fromisoformat(t["at"]) <= _now() and not any(t["id"] in x or t["what"] in x or x.startswith("⚠") for x in did):
            did.append("（這件被另一個開著的視窗先拿去叫了）")
        print("\n".join(did) or "（還沒到時間）")
    elif o.cmd == "list":
        for t in load()["tasks"][-30:]:
            print(f"{t['id']}  {t['status']:<9} 第{t['n']}次  {t['what']}  下次 {t['next'][5:16]}"
                  + (f"  理由：{t['reason']}" if t.get("reason") else ""))
    elif o.cmd == "cancel":
        print("收回了" if cancel(o.id, now) else "找不到，或已經結束了")
    elif o.cmd == "tick":
        print("\n".join(tick()) or "（沒事）")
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
