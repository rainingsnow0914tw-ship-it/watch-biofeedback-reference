#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
🧺 兩個視窗同時開的測試：每一條都真的另外開 python 程序（跟你多開一個終端機視窗一樣），不在同一個程式裡假裝。

測的是「任務本會不會不見」：
  ① 讀不到的那一下（別的程式正開著、寫到一半、被手動改壞）不能當成空的
  ② 一個視窗在等網路，另一個視窗加了、收回了 → 不能互相蓋掉，也不能叫兩次、收兩次、回報兩次
  ③ 存檔被別的程式擋著 → 等一下再試；真的存不進去就照實說，而且不能人都叫了才發現記不下來

只在暫存資料夾寫東西（dispatcher/ 複製一份過去跑），不碰你真的任務本，也不連外面的網路。
需要 flask（信箱那一端用的是真的 server/main.py）。標「只有 Windows」的在別的系統會跳過：那幾種擋法是 Windows 才有的。
跑法：python test_two_windows.py   →  最後一行「N 過、0 沒過」才算過。
"""
import json, logging, os, shutil, stat, subprocess, sys, tempfile, threading, time, urllib.request
from pathlib import Path
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "server"))
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

ok = fail = skipped = 0
def check(name, cond, extra=""):
    global ok, fail
    if cond: ok += 1; print("PASS", name, flush=True)
    else: fail += 1; print("FAIL", name, extra, flush=True)

def section(fn):
    """一段一段跑；哪一段自己炸了就算沒過，後面的照跑。"""
    try:
        fn()
    except Exception as e:
        check(f"{fn.__name__} 跑到一半出錯", False, f"{type(e).__name__}: {e}")
    return fn

def windows_only(fn):
    global skipped
    if os.name == "nt":
        return section(fn)
    skipped += 1; print("SKIP", fn.__name__, "（只有 Windows）")
    return fn


# ─────────────── 信箱：真的那一支，加一個「這個請求先卡住」的開關 ───────────────
import main as server
from werkzeug.serving import make_server
logging.getLogger("werkzeug").setLevel(logging.ERROR)
KEYS = {"boss_token": "test-boss-0123456789", "worker_token": "test-worker-0123456789", "drop_token": "test-drop-0123456789"}
server.TOKENS.update(boss=KEYS["boss_token"], worker=KEYS["worker_token"], drop=KEYS["drop_token"])
STUCK = {}

class hold_next:
    """下一個打到 path 的請求先卡住（只卡一個），等我們放行。用來讓「另一個視窗正在等網路」這件事真的發生，而且時間點每次都一樣。"""
    def __init__(self, path):
        self.arrived, self.release = threading.Event(), threading.Event(); STUCK[path] = self
    def wait(self):
        if not self.arrived.wait(20): raise TimeoutError("沒有人打到這個路徑")

@server.app.before_request
def _maybe_stuck():
    g = STUCK.pop(server.request.path, None)
    if g:
        g.arrived.set(); g.release.wait(30)

srv = make_server("127.0.0.1", 0, server.app, threaded=True)
URL = f"http://127.0.0.1:{srv.server_port}"
threading.Thread(target=srv.serve_forever, daemon=True).start()

def post(path, key, body):
    r = urllib.request.Request(URL + path, data=json.dumps(body).encode(), method="POST",
                               headers={"Authorization": f"Bearer {KEYS[key]}", "Content-Type": "application/json"})
    with urllib.request.urlopen(r, timeout=10) as resp:
        return json.loads(resp.read())

def mailbox(tid=None):
    """手機信箱裡的東西（tid＝只看這一件的）。"""
    return [x for x in list(server._q["chores"]) if tid is None or x["task"] == tid]


# ─────────────── 別的視窗、別的程式 ───────────────
WINDOW = r"""
import json, sys
sys.path.insert(0, sys.argv[1])
import chores as C
for k, v in json.loads(sys.argv[2]).items(): setattr(C, k, v)
print("ready", flush=True); sys.stdin.readline()
exec(sys.argv[4]) if sys.argv[3] == "py" else C.main(sys.argv[3:])
"""

class Window:
    """另一個終端機視窗。先把 chores.py 載好、等我們說「走」才開始，這樣不用猜一個程式開起來要幾秒。"""
    def __init__(self, home, argv, consts):
        self.p = subprocess.Popen([sys.executable, "-X", "utf8", "-c", WINDOW, str(home.disp), json.dumps(consts), *argv],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, encoding="utf-8", errors="replace")
        self.p.stdout.readline()
    def go(self):
        self.p.stdin.write("\n"); self.p.stdin.flush(); return self
    def done(self, timeout=90):
        self.out = self.p.communicate(timeout=timeout)[0]; self.code = self.p.returncode; return self
    def kill(self):
        self.p.kill(); self.out = self.p.communicate()[0]; return self

HOLDER = r"""
import os, sys, threading, time
kind, path = sys.argv[1], sys.argv[2]
def nobody():                   # 誰都不准開（Windows 的獨佔開檔）
    import ctypes; from ctypes import wintypes
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateFileW.restype = wintypes.HANDLE; k.CloseHandle.argtypes = [wintypes.HANDLE]
    h = k.CreateFileW(path, 0x80000000, 0, None, 3, 0, None)
    return (lambda: k.CloseHandle(h)) if h != wintypes.HANDLE(-1).value else None
if kind == "nobody":
    let_go = None
    while not let_go: let_go = nobody()
elif kind == "reading":         # 只是開著讀。Windows 上光這樣，別人就不能把這個檔換掉
    f = open(path, "rb"); let_go = f.close
elif kind == "half":            # 正在寫，才寫了一半
    whole = open(path, "rb").read()
    with open(path, "wb") as f: f.write(whole[:len(whole) // 2])
    def let_go():
        with open(path, "wb") as f: f.write(whole)
elif kind == "flicker":         # 一直開開關關，像備份或搜尋索引在掃
    threading.Thread(target=lambda: (sys.stdin.readline(), os._exit(0)), daemon=True).start()
    print("held", flush=True)
    while True:
        shut = nobody(); time.sleep(0.012)
        if shut: shut()
        time.sleep(0.025)
print("held", flush=True); sys.stdin.readline(); let_go()
"""

class Holder:
    """扮演「別的程式」（防毒、備份、編輯器），用 kind 的方式佔著 path，release() 才放開。"""
    def __init__(self, kind, path):
        self.p = subprocess.Popen([sys.executable, "-X", "utf8", "-c", HOLDER, kind, str(path)],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, encoding="utf-8")
        if self.p.stdout.readline().strip() != "held": raise RuntimeError("佔不住檔案")
    def release(self):
        self.p.communicate("\n", timeout=20)


ROOT = Path(tempfile.mkdtemp(prefix="chores_two_"))

class Home:
    """一個全新的家：自己的一份 dispatcher/（不帶你的 config.json 和 data/）、空的任務本、空的信箱。"""
    def __init__(self, **cfg):
        STUCK.clear()
        for q in server._q.values(): q.clear()
        self.disp = Path(tempfile.mkdtemp(dir=ROOT)) / "dispatcher"
        shutil.copytree(HERE / "dispatcher", self.disp, ignore=shutil.ignore_patterns("data", "config.json*", "__pycache__"))
        self.config, self.book = self.disp / "config.json", self.disp / "data" / "tasks.json"
        self.config.write_text(json.dumps({**KEYS, "url": URL, "quiet": ["00:00", "00:00"], "worker_name": "小明", **cfg}, ensure_ascii=False), encoding="utf-8")
    def window(self, *argv, **consts):
        return Window(self, argv, consts)
    def run(self, *argv, **consts):
        return self.window(*argv, **consts).go().done()
    def fill(self, *names, at="+600"):
        """先記幾件進去（at="+600"＝十小時後，不會馬上叫；at=None＝現在就該叫）。回編號。"""
        w = self.run("py", f"for w in {list(names)!r}: print(C.add(w, C._now(), at={at!r})['id'])")
        return w.out.split()
    def tasks(self):
        return json.loads(self.book.read_text(encoding="utf-8"))["tasks"]
    def task(self, tid):
        return next(t for t in self.tasks() if t["id"] == tid)
    def names(self):
        return [t["what"] for t in self.tasks()]
    def reports(self):
        p = self.disp / "data" / "reports.jsonl"
        return [json.loads(x)["text"] for x in p.read_text(encoding="utf-8").splitlines()] if p.exists() else []

def wait_for(cond, secs):
    end = time.time() + secs
    while time.time() < end:
        if cond(): return True
        time.sleep(0.05)
    return False


# ─────────────── ① 讀不到，不等於沒有 ───────────────
@section
def half_written():
    h = Home(); h.fill("喝水", "倒垃圾", "曬衣服")
    w = h.window("add", "新的", "--at", "+600"); k = Holder("half", h.book)
    w.go(); time.sleep(0.6); k.release(); w.done()
    check("別的程式把任務本寫到一半，這時加一件 → 等它寫完，舊的三件都在、新的也記下了",
          h.names() == ["喝水", "倒垃圾", "曬衣服", "新的"], (h.names(), w.out))

@section
def broken_for_good():
    h = Home(); h.fill("喝水", "倒垃圾", at=None)
    bad = h.book.read_text(encoding="utf-8").replace('"tasks": [', '"tasks": [,', 1)      # 手動改檔，多打了一個逗號
    h.book.write_text(bad, encoding="utf-8")
    same = lambda: h.book.read_text(encoding="utf-8") == bad
    w = h.run("add", "新的", PATIENCE_S=0.3)
    check("任務本被改壞了，這時加一件 → 檔案一個字都沒被動到", same())
    check("…照實說沒有記下來，結束碼不是 0（叫它的程式也看得出來沒成功）", w.code != 0 and "沒有記下來" in w.out and "讀不到" in w.out and "好，" not in w.out, w.out)
    w = h.run("tick", PATIENCE_S=0.3)
    check("任務本讀不到的那一圈 → 不叫人、不存檔", same() and not mailbox() and "讀不到" in w.out, w.out)

@section
def readable_by_other_programs():
    h = Home(); h.fill("喝水"); h.book.write_text("{", encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONUTF8", "PYTHONIOENCODING")}
    r = subprocess.run([sys.executable, "chores.py", "add", "新的"], cwd=h.disp, env=env, capture_output=True, stdin=subprocess.DEVNULL)      # 照說明書那樣打，不加任何參數
    out = (r.stdout + r.stderr).decode("utf-8", errors="replace")
    check("失敗的那句話被別的程式（例如你的 AI）接走時，讀得懂，不是亂碼", r.returncode != 0 and "⚠ 「新的」沒有記下來" in out, out)

@section
def run_keeps_going():
    h = Home(); h.fill("喝水", at=None)
    good = h.book.read_text(encoding="utf-8"); bad = good[:len(good) // 2]
    h.book.write_text(bad, encoding="utf-8")
    w = h.window("run", RUN_EVERY_S=0.2, PATIENCE_S=0.2).go(); time.sleep(1.5)
    held = w.p.poll() is None and h.book.read_text(encoding="utf-8") == bad and not mailbox()
    h.book.write_text(good, encoding="utf-8")
    came = wait_for(mailbox, 10); w.kill()
    check("run 開著時任務本壞掉 → 不會自己關掉、不會把它洗掉；檔案好了就接著叫", held and came, w.out[-400:])

@windows_only
def nobody_can_open():
    h = Home(); h.fill("喝水", "倒垃圾")
    w = h.window("add", "新的", "--at", "+600"); k = Holder("nobody", h.book)
    w.go(); time.sleep(0.6); k.release(); w.done()
    check("任務本被別的程式獨佔著，這時加一件 → 等它放開，三件都在", h.names() == ["喝水", "倒垃圾", "新的"], (h.names(), w.out))

@windows_only
def opened_again_and_again():
    h = Home(); h.fill("喝水", "倒垃圾")
    k = Holder("flicker", h.book)
    w = h.run("py", "for i in range(25): C.add(f'第{i}件', C._now(), at='+600')")
    k.release()
    check("別的程式一直開開關關任務本（像備份在掃），連加 25 件 → 一件都不少",
          h.names() == ["喝水", "倒垃圾"] + [f"第{i}件" for i in range(25)], (len(h.names()), w.out[-300:]))


# ─────────────── ② 兩個視窗 ───────────────
@section
def add_while_waiting():
    h = Home(); h.fill("舊的")
    g = hold_next("/chores/answers"); a = h.window("tick").go(); g.wait()       # 視窗一：正在等網路
    h.run("add", "等網路時加的", "--at", "+600")                                  # 視窗二：這時加一件
    g.release.set(); a.done()
    check("一個視窗在等網路，另一個視窗加一件 → 沒有被蓋掉", h.names() == ["舊的", "等網路時加的"], h.names())

@section
def cancel_while_sending():
    h = Home(); tid = h.fill("不用做了", at=None)[0]
    g = hold_next("/chores"); a = h.window("tick").go(); g.wait()               # 視窗一：正在送給手機
    w = h.run("cancel", tid)                                                    # 視窗二：這時收回
    g.release.set(); a.done()
    check("正在送的時候，另一個視窗收回 → 任務本上還是「收回」", "收回了" in w.out and h.task(tid)["status"] == "cancelled", (w.out, h.task(tid)))
    check("…手機最後收到的是「把那張收掉」", mailbox(tid) and mailbox(tid)[-1]["cancel"] is True, mailbox(tid))

@section
def done_while_sending():
    h = Home(); tid = h.fill("喝水", at=None)[0]; h.run("tick")
    d = json.loads(h.book.read_text(encoding="utf-8")); d["tasks"][0]["next"] = d["tasks"][0]["created"]       # 又到該叫的時間了
    h.book.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    g = hold_next("/chores"); a = h.window("tick").go(); g.wait()               # 視窗一：正在送第二次提醒
    post("/chores/answer", "worker_token", {"task": tid, "ans": "done", "t_phone": 1}); h.run("tick")   # 他按了 ✅，視窗二收到
    g.release.set(); a.done(); h.run("tick")
    check("正在送第二次提醒，他剛好按了 ✅ → 還是「好了」，不會變回沒做", h.task(tid)["status"] == "done", h.task(tid))
    check("…只告訴派工的人一次", len(h.reports()) == 1 and "打勾了" in h.reports()[0], h.reports())
    check("…多送出去的那張提醒會收掉", mailbox(tid)[-1]["cancel"] is True, mailbox(tid)[-1])

@section
def same_drop():
    h = Home(); post("/chores/drop", "drop_token", {"text": "買貓砂", "at": "+600", "from": "家人"})
    g = hold_next("/chores/drops"); a = h.window("tick").go(); g.wait()
    h.run("tick"); g.release.set(); a.done()
    check("兩個視窗同時看到同一件投遞 → 只收一次", h.names() == ["買貓砂"] and len(h.reports()) == 1, (h.names(), h.reports()))

@section
def same_answer_same_nag():
    h = Home(); done = h.fill("喝水", at=None)[0]; h.run("tick")                  # 已經叫過、他剛按了 ✅ 的一件
    post("/chores/answer", "worker_token", {"task": done, "ans": "done", "t_phone": 1})
    due = h.fill("倒垃圾", at=None)[0]                                            # 還沒叫、現在該叫的一件
    g = hold_next("/chores/answers"); a = h.window("tick").go(); g.wait()
    h.run("tick"); g.release.set(); a.done()
    check("兩個視窗同時收到同一個回答 → 只告訴派工的人一次", len(h.reports()) == 1, h.reports())
    check("兩個視窗同時看到同一件該叫了 → 手機只響一次", len(mailbox(due)) == 1 and h.task(due)["n"] == 1, mailbox(due))

@section
def the_other_window_called():
    h = Home()
    g = hold_next("/chores/drops"); b = h.window("add", "喝水").go(); g.wait()    # 視窗二：記下了，正要自己叫
    h.run("tick"); g.release.set(); b.done()                                    # 視窗一（run）先叫走了
    check("剛加的那件被另一個視窗先叫了 → 照實說，不會說「還沒到時間」", len(mailbox()) == 1 and "另一個" in b.out and "還沒到時間" not in b.out, b.out)

@section
def hammering():
    h = Home(); N = 25
    adders = [h.window("py", f"for i in range({N}): C.add('{who}' + str(i), C._now())") for who in ("甲", "乙")]
    ticker = h.window("py", "import threading; stop = threading.Event(); "
                            "threading.Thread(target=lambda: (sys.stdin.readline(), stop.set()), daemon=True).start()\nwhile not stop.is_set(): C.tick()")
    for w in (*adders, ticker): w.go()
    for w in adders: w.done()
    ticker.go().done(); h.run("tick")
    names = h.names(); calls = [x["task"] for x in mailbox()]
    check(f"兩個視窗同時各加 {N} 件、第三個同時在叫人 → {2 * N} 件一件不少",
          sorted(names) == sorted(f"{who}{i}" for who in ("甲", "乙") for i in range(N)), (len(names), adders[0].out[-300:], adders[1].out[-300:]))
    check("…編號都不一樣，而且每一件剛好叫一次", len({t["id"] for t in h.tasks()}) == 2 * N == len(calls) == len(set(calls)), (len(names), len(calls), len(set(calls))))
    check("…沒有留下暫存檔", not list(h.book.parent.glob("*.tmp")), list(h.book.parent.glob("*.tmp")))

@section
def logs_keep_every_line():
    h = Home(); N = 400
    ws = [h.window("py", f"for i in range({N}): C.log(kind='test', who='{who}', i=i)") for who in ("a", "b")]
    for w in ws: w.go()
    for w in ws: w.done()
    lines = (h.disp / "data" / "log.jsonl").read_text(encoding="utf-8", errors="replace").splitlines()
    good = 0
    for x in lines:
        try: good += json.loads(x)["kind"] == "test"
        except Exception: pass
    check("兩個視窗同時寫紀錄檔 → 一行都不少、沒有黏在一起的", good == len(lines) == 2 * N, (good, len(lines)))

@section
def killed_window():
    h = Home(); h.fill("喝水")
    w = h.window("py", "ctx = C.book(); ctx.__enter__(); print('locked', flush=True); C.time.sleep(60)").go()
    got = w.p.stdout.readline().strip()
    r = h.run("add", "等不到的", "--at", "+600", QUEUE_S=0.5)
    check("另一個視窗停在改任務本的那一步 → 排不到就照實說沒有記下來，不會硬擠進去", r.code != 0 and "沒有記下來" in r.out and "輪不到" in r.out, r.out)
    w.kill()
    t0 = time.time(); r = h.run("add", "新的", "--at", "+600")
    check("一個視窗正在改任務本時被直接關掉 → 不會留下打不開的鎖，下一個馬上能用",
          got == "locked" and time.time() - t0 < 5 and h.names() == ["喝水", "新的"], (got, r.out))


# ─────────────── ③ 存檔被擋著 ───────────────
@windows_only
def book_held_open():
    h = Home(); h.fill("喝水")
    w = h.window("add", "新的", "--at", "+600"); k = Holder("reading", h.book)
    w.go(); time.sleep(0.6); k.release(); w.done()
    check("存檔時任務本剛好被別的程式開著 → 等它放開再存，有記下來", w.code == 0 and h.names() == ["喝水", "新的"], (h.names(), w.out))

@windows_only
def cannot_save():
    h = Home(); tid = h.fill("喝水", at=None)[0]
    k = Holder("reading", h.book)
    r = h.run("add", "新的", PATIENCE_S=0.4)
    check("一直存不進去 → 加的時候照實說沒有記下來，結束碼不是 0", r.code != 0 and "沒有記下來" in r.out and "存不進去" in r.out and "好，" not in r.out, r.out)
    r = h.run("tick", PATIENCE_S=0.4); r2 = h.run("tick", PATIENCE_S=0.4)
    check("記不下來就先不叫人（不然每一圈都當成還沒叫過，手機一直響）", not mailbox() and "存不進去" in r.out, (mailbox(), r.out))
    k.release(); h.run("tick")
    check("…放開之後，下一圈就叫，只叫一次", len(mailbox(tid)) == 1 and h.task(tid)["n"] == 1 and h.names() == ["喝水"], (mailbox(tid), h.tasks()))
    post("/chores/answer", "worker_token", {"task": tid, "ans": "done", "t_phone": 1})
    k = Holder("reading", h.book); h.run("tick", PATIENCE_S=0.4); h.run("tick", PATIENCE_S=0.4); early = h.reports()
    k.release(); h.run("tick")
    check("他按了 ✅ 但這時存不進去 → 先不說；存好了才跟派工的人說，只說一次", early == [] and len(h.reports()) == 1 and h.task(tid)["status"] == "done", (early, h.reports()))


@windows_only
def read_only():
    h = Home(); h.fill("喝水")
    os.chmod(h.book, stat.S_IREAD); r = h.run("add", "新的", "--at", "+600", PATIENCE_S=0.3)
    os.chmod(h.book, stat.S_IWRITE); r2 = h.run("add", "新的", "--at", "+600", PATIENCE_S=0.3)
    check("任務本被設成唯讀 → 講出來；改回來馬上能用（不會留下一個也是唯讀、擋住以後每一次的暫存檔）",
          r.code != 0 and "沒有記下來" in r.out and r2.code == 0 and h.names() == ["喝水", "新的"], (r.out, r2.out))


# ─────────────── 設定檔也一樣：讀不到不能變回預設，更不能把空的寫回去 ───────────────
@section
def config_half_written():
    h = Home(quiet=["22:00", "08:00"]); new = "http://127.0.0.1:9"
    w = h.window("init", "--url", new); k = Holder("half", h.config)
    w.go(); time.sleep(0.6); k.release(); w.done()
    c = json.loads(h.config.read_text(encoding="utf-8"))
    check("設定檔寫到一半時改網址 → 網址改好了，三把鑰匙、安靜時段、稱呼都還在", c["url"] == new and {k: c[k] for k in KEYS} == KEYS
          and c["quiet"] == ["22:00", "08:00"] and c["worker_name"] == "小明", c)

@windows_only
def config_held_open():
    h = Home(); before = h.config.read_text(encoding="utf-8")
    k = Holder("reading", h.config); r = h.run("init", "--new-keys", PATIENCE_S=0.3); k.release()
    left = [p.name for p in h.disp.iterdir() if p.name.startswith("config.json")]
    check("設定檔存不進去 → 原本的鑰匙沒動，也不會留下一個裝著新鑰匙的暫存檔", r.code != 0 and h.config.read_text(encoding="utf-8") == before and left == ["config.json"], (r.out, left))

@section
def config_broken():
    h = Home(); h.fill("喝水", at=None)
    bad = h.config.read_text(encoding="utf-8").replace(",", "", 1); h.config.write_text(bad, encoding="utf-8")      # 手動改設定，漏了一個逗號
    r = h.run("init", "--url", URL, PATIENCE_S=0.3)
    check("設定檔被改壞了，這時跑 init → 不會換掉鑰匙、檔案一個字都沒動，也講出是哪裡看不懂",
          r.code != 0 and h.config.read_text(encoding="utf-8") == bad and "讀不到" in r.out and "line 1" in r.out, r.out)
    before = h.book.read_text(encoding="utf-8"); r = h.run("add", "新的", PATIENCE_S=0.3)
    check("…加一件會先停下來，不會記了才說失敗（人會以為沒記成、再打一次）", r.code != 0 and "沒有記下來" in r.out and h.book.read_text(encoding="utf-8") == before, r.out)

@section
def config_with_bom():
    h = Home(); h.fill("喝水", at=None)
    h.config.write_text(h.config.read_text(encoding="utf-8"), encoding="utf-8-sig")      # 有些編輯器存檔會在最前面多塞一個看不見的記號
    r = h.run("tick")
    check("設定檔被編輯器加了 BOM → 照樣讀得懂", len(mailbox()) == 1, r.out)

@section
def placeholder_url():
    h = Home(); before = h.config.read_text(encoding="utf-8")
    r = h.run("init", "--url", "http://192.168.x.x:8080")
    check("說明書上的 192.168.x.x 忘了換就貼上 → 馬上講，不存進去", r.code != 0 and "ipconfig" in r.out and h.config.read_text(encoding="utf-8") == before, r.out)


srv.shutdown()
shutil.rmtree(ROOT, ignore_errors=True)
print(f"\n{ok} 過、{fail} 沒過" + (f"（{skipped} 段只有 Windows 才有，跳過）" if skipped else ""))
sys.exit(1 if fail else 0)
