#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""
⌚ 錶上阿寶的腦（電腦這一端）—— 他對錶講一句 → 這支叫你自己的 Claude（claude -p）去查／去想 → 一兩句回答唸回錶上。

為什麼：想查一件小事（天氣、營業時間）的時候，人常常不在電腦前，手上也不一定有手機。錶在手上，講一句就好；查和想都在電腦上，錶不用很聰明。
規矩（寫在程式裡）：
    · 錶上回答最多兩句；太複雜的只回「這個要回電腦看」，完整內容寫進 data/brain_log.md。
    · 預設只開「搜尋網路、讀網頁、讀檔案」（config.json 的 brain_tools）。要讓它在電腦上做事，自己改，自己承擔。
    · 一天最多 brain_daily_cap 句（預設 50），防止誤觸一直打 Claude。
    · 安靜時段（config.json 的 quiet）只震不唸。
    · 他講的話、回答，只存在這台電腦的 data/。

用法（在 dispatcher/ 旁邊）：
    python watch_brain.py            # 一直跑：等他從錶上講話
    python watch_brain.py --ask "明天會下雨嗎"   # 不用錶，直接在電腦上試一句（不會送到錶）

需要：Claude Code 已經裝好、登入（在終端機打 claude 能用）。這支用的是 `claude -p`，吃你自己的帳號。
English: watch → phone → mailbox /talk/say → this script → `claude -p` → /talk/out → watch speaks 1–2 sentences.
"""
from __future__ import annotations
import argparse, datetime as dt, json, shutil, subprocess, sys, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import chores as C   # 共用 config.json、信箱、安靜時段

BRAIN_DEFAULTS = {
    "brain_cmd": "claude",                     # 找不到就寫完整路徑
    "brain_tools": "WebSearch,WebFetch,Read",  # 只查不動。要更多自己加（例如 "Bash(git status *)"）
    "brain_model": "",                         # 空＝Claude Code 預設；想省可以填 haiku
    "brain_daily_cap": 50,
    "brain_timeout_s": 150,
}
DETAIL_MARK = "---詳細---"
MAX_WATCH_CHARS = 120

SYSTEM = """你是他手錶上的阿寶（Claude）。他從手錶用語音問你一句話。這句話是語音辨識出來的，可能有同音字認錯：照上下文判斷原意再回答，回答時直接用對的字。
用繁體中文口語回答，最多兩句、80 字以內——這段會在手錶上被唸出來，所以不要用表格、清單、網址、程式碼、表情符號。
需要最新資訊（天氣、新聞、營業時間、價格）就用網路搜尋，回答要講結論。
如果這件事太複雜（要寫程式、要長篇說明、要他看畫面做決定、要在電腦上動手），就只回一句「這個要回電腦看」再加半句說你記下了什麼，
然後另起一行寫「---詳細---」，後面放完整內容（他回電腦會看）。
現在是 {now}。"""


def bcfg() -> dict:
    return {**BRAIN_DEFAULTS, **C.cfg()}


def _today_count() -> int:
    log = C.DIR / "brain_log.jsonl"
    if not log.exists():
        return 0
    today = dt.date.today().isoformat()
    return sum(1 for line in log.read_text(encoding="utf-8").splitlines() if line.startswith('{"t": "' + today))


def _log(**kw) -> None:
    C.DIR.mkdir(parents=True, exist_ok=True)
    with (C.DIR / "brain_log.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps({"t": C._now().isoformat(), **kw}, ensure_ascii=False) + "\n")


def _detail(question: str, detail: str) -> None:
    C.DIR.mkdir(parents=True, exist_ok=True)
    with (C.DIR / "brain_log.md").open("a", encoding="utf-8") as f:
        f.write(f"\n## {C._now():%Y-%m-%d %H:%M}　{question}\n\n{detail.strip()}\n")


def split_answer(raw: str) -> tuple[str, str]:
    """（給錶的短句, 留在電腦的詳細）。短句太長就切到前兩句並註明。"""
    raw = (raw or "").strip()
    short, _, detail = raw.partition(DETAIL_MARK)
    short = " ".join(short.split())
    if len(short) > MAX_WATCH_CHARS:
        cut, n = "", 0
        for ch in short:
            cut += ch
            if ch in "。！？!?":
                n += 1
                if n == 2:
                    break
        short = (cut if len(cut) <= MAX_WATCH_CHARS else short[:MAX_WATCH_CHARS - 1] + "…")
        detail = (detail + "\n\n" + raw).strip()
        short += "（完整的在電腦上）"
    return short or "我沒想出來，回電腦看看", detail.strip()


def think(question: str, now: dt.datetime | None = None) -> dict:
    """叫 claude -p。回 {ok, text, detail, ms, err}。測試時可以換掉 run_claude。"""
    now = now or C._now()
    t0 = time.time()
    try:
        raw = run_claude(question, SYSTEM.format(now=f"{now:%Y-%m-%d %H:%M}"))
    except FileNotFoundError:
        return {"ok": False, "text": "電腦上找不到 Claude Code，回電腦看看", "err": "找不到 claude 指令", "ms": 0}
    except subprocess.TimeoutExpired:
        return {"ok": False, "text": "我想太久了，這個回電腦問我吧", "err": "逾時", "ms": int((time.time() - t0) * 1000)}
    except Exception as e:
        return {"ok": False, "text": "我這邊出錯了，回電腦看看", "err": str(e)[:200], "ms": int((time.time() - t0) * 1000)}
    short, detail = split_answer(raw)
    return {"ok": True, "text": short, "detail": detail, "ms": int((time.time() - t0) * 1000)}


def run_claude(question: str, system: str) -> str:
    c = bcfg()
    exe = shutil.which(c["brain_cmd"]) or c["brain_cmd"]
    cmd = [exe, "-p", question, "--output-format", "json", "--append-system-prompt", system,
           "--allowedTools", c["brain_tools"]]
    if c.get("brain_model"):
        cmd += ["--model", c["brain_model"]]
    work = C.DIR / "brain_workspace"            # 讓 claude -p 在一個空資料夾裡跑，不碰你的專案
    work.mkdir(parents=True, exist_ok=True)
    r = subprocess.run(cmd, cwd=work, capture_output=True, timeout=int(c["brain_timeout_s"]),
                       encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL)
    if r.returncode != 0:
        raise RuntimeError((r.stderr or r.stdout or f"claude 結束碼 {r.returncode}").strip()[:300])
    try:
        return json.loads(r.stdout).get("result") or ""
    except json.JSONDecodeError:
        return r.stdout


def handle(item: dict, now: dt.datetime | None = None, send: bool = True) -> dict:
    """處理他講的一句：限額 → 想 → 回錶。"""
    now = now or C._now()
    q = (item.get("text") or "").strip()
    c = bcfg()
    if _today_count() >= int(c["brain_daily_cap"]):
        res = {"ok": False, "text": f"今天已經問了 {c['brain_daily_cap']} 次，到上限了。回電腦問我吧", "err": "到上限", "ms": 0}
    else:
        res = think(q, now)
    if res.get("detail"):
        _detail(q, res["detail"])
    speak = not C._in_window(now, c["quiet"])
    if send:
        try:
            C._req("/talk/out", {"kind": "reply", "text": res["text"], "to": str(item.get("id", "")), "speak": speak})
        except Exception as e:
            res["send_err"] = str(e)[:200]
    _log(q=q, a=res["text"], ok=res["ok"], ms=res["ms"], err=res.get("err", ""), detail=bool(res.get("detail")))
    return res


def loop() -> None:
    print("⌚ 錶上阿寶的腦開著（Ctrl+C 停）。從錶上講話試試看。")
    since = 0
    try:   # 開機前講的舊話不要一次全回
        since = max([0] + [int(x["id"]) for x in C._req("/talk/heard?since=0", timeout=20).get("heard") or []])
    except Exception as e:
        print(f"⚠ 連不上信箱：{e}")
    while True:
        try:
            r = C._req(f"/talk/heard?since={since}&wait=20", timeout=40)
            for item in r.get("heard") or []:
                since = max(since, int(item["id"]))
                print(f"[{C._now():%H:%M:%S}] 他說：{item.get('text')}")
                res = handle(item)
                print(f"           回：{res['text']}" + (f"（{res['err']}）" if res.get("err") else "") + f"  {res['ms']} ms")
        except KeyboardInterrupt:
            raise
        except Exception as e:
            print(f"[{C._now():%H:%M:%S}] ⚠ {e}（30 秒後再試）")
            time.sleep(30)


def main(argv=None):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    p = argparse.ArgumentParser(description="⌚ 錶上阿寶的腦")
    p.add_argument("--ask", help="不用錶，直接試一句")
    o = p.parse_args(argv)
    if o.ask:
        res = handle({"text": o.ask, "id": 0}, send=False)
        print(res["text"] + (f"\n（{res['err']}）" if res.get("err") else "") + f"\n{res['ms']} ms")
        return
    loop()


if __name__ == "__main__":
    main()
