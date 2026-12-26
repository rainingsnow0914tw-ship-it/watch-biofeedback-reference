#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""震動溯源 —— 手錶每震一次，是哪個 app 讓它震的，拿系統自己的紀錄來回答。

為什麼要有這支：
    以前只能用猜的，而且猜錯過很多次。其實手錶的系統自己留著答案：
    `dumpsys vibrator_manager` 記著
    **每一次震動是哪個套件發的、幾點幾分、幾毫秒、什麼用途**。

    第一次拿來查，答案長這樣（時間是編的）：
```
10:00:05  2177ms  com.google.android.apps.wearable.settings   ← 系統的設定程式自己震的
10:01:15  2175ms  com.google.android.apps.wearable.settings
```
    而我們的 app 在整份震動史裡只出現一次：
```
09:30:20    87ms  usage=TOUCH  com.example.watchbridge        ← 按下按鈕時的確認震
```
（同一秒的資料檔裡就有 `tag:"wake"` 那筆，兩邊對得起來。）

## ⚠ 但這支不能取代手腕上那顆「震了」按鈕

`dumpsys` **只留最近一段，過了就沒了**，而且要 adb —— 不是每支錶旁邊都有電腦。

更重要的是：**人感覺到的震動 ≠ 系統記錄的震動。**
兩份記錄分開存、事後對照，才看得出來：
  · 人覺得震了、系統沒記錄 → 可能是錶帶滑動，那不是震動的問題
  · 系統震了、人沒感覺     → **這對警報是致命的**，代表叫不醒人

所以正確的用法是：**兩邊都收，然後對照。** 這支負責「系統那邊」。

用法：
    python 震動溯源.py            # 抓一份存檔，跟「震了」標記對照
    python 震動溯源.py --只看今天"""

from __future__ import annotations

import json
import re
import sys
from datetime import datetime, timedelta
from pathlib import Path

import 裝置
import utf8_output

HERE = Path(__file__).resolve().parent
OUT = HERE.parent / "生理資料" / "震動史"
DATA = HERE.parent / "生理資料" / "手錶橋接"

# 一行長這樣（欄位用 | 分隔）：
#   01-05 09:12:35.891 | effect | finished | duration: 2177ms | start: ... |
#   usage: UNKNOWN | com.google.android.apps.wearable.settings (uid=1000, ...) | ...
LINE = re.compile(
    r"(\d\d-\d\d \d\d:\d\d:\d\d)\.\d+\s*\|.*?duration:\s*(\d+)ms.*?"
    r"usage:\s*(\w+).*?\|\s*([\w.]+)\s*\(uid="
)


def pull_history(serial: str) -> list[dict]:
    """⚠ 指令失敗會丟例外：不能把「讀不到」存成「一次都沒震」。"""
    out = []
    for line in 裝置.sh(serial, "dumpsys vibrator_manager").splitlines():
        m = LINE.search(line)
        if m:
            out.append({"t": m.group(1), "ms": int(m.group(2)),
                        "usage": m.group(3), "pkg": m.group(4)})
    # 同一次震動會在多個分類區塊重複出現，去重
    seen, uniq = set(), []
    for r_ in out:
        k = (r_["t"], r_["ms"], r_["pkg"])
        if k not in seen:
            seen.add(k); uniq.append(r_)
    return sorted(uniq, key=lambda x: x["t"])


def buzz_marks(day: str) -> list[str]:
    """那一天按下「震了」按鈕的時刻。"""
    f = DATA / f"{day}.jsonl"
    if not f.exists():
        return []
    out = []
    for line in f.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            r = json.loads(line)
        except Exception:
            continue
        if r.get("type") == "mark" and r.get("tag") == "buzz":
            out.append(r["t"])
    return out


def 補年份(stamp: str, now: datetime) -> datetime:
    """dumpsys 只寫「月-日 時:分:秒」，年份要自己補：先當今年，算出來跑到未來，就是去年的。

    少了這一步，元旦那天抓到的除夕紀錄會存進「一年後」的檔名，按鈕也對不到它。
    留一天的寬限，是因為錶的時鐘可能比電腦快一點。"""
    t = datetime.strptime(f"{now.year}-{stamp}", "%Y-%m-%d %H:%M:%S")
    return t if t <= now + timedelta(days=1) else t.replace(year=now.year - 1)


def 存檔(hist: list[dict], now: datetime) -> dict[str, int]:
    r"""按**事件自己的日期**分流存檔，並跟檔案裡已有的去重。回「哪一天新增了幾筆」。

    第一版是「全部加進**今天**的檔案」，錯在兩個地方：

    **一、檔名說謊。** `dumpsys` 是**滾動緩衝區**，留的是最近一段（量過一次，橫跨三天）。
    全部塞進今天的檔案，打開「今天的震動史」看到的其實是好幾天前的事。

    **二、沒有去重，同一天跑兩次就翻倍**，震動統計被灌水 ——
    而那份統計，是要拿來對照「叫不叫得醒人」的。

    當時的想法是「只加不蓋，蓋掉等於自己刪證據」。
    **方向對，但只做了一半**：append 是對的（怕漏），
    但必須先跟檔案裡已有的比對過。"""
    out: dict[str, int] = {}
    分流: dict[str, list[dict]] = {}
    for r in hist:
        分流.setdefault(補年份(r["t"], now).strftime("%Y-%m-%d"), []).append(r)

    for day, rows in 分流.items():
        f = OUT / f"{day}.jsonl"
        已有 = set()
        if f.exists():
            for line in f.read_text(encoding="utf-8", errors="replace").splitlines():
                try:
                    o = json.loads(line)
                    已有.add((o["t"], o["ms"], o["pkg"]))
                except Exception:
                    continue
        新的 = [r for r in rows if (r["t"], r["ms"], r["pkg"]) not in 已有]
        if 新的:
            with f.open("a", encoding="utf-8") as fh:
                for r in 新的:
                    fh.write(json.dumps(r, ensure_ascii=False) + "\n")
        out[day] = len(新的)
    return out


def main() -> None:
    try:
        s = 裝置.找("watch")
    except 裝置.裝置不見了 as e:
        sys.exit(str(e))

    hist = pull_history(s)
    OUT.mkdir(parents=True, exist_ok=True)
    now = datetime.now()
    day = now.strftime("%Y-%m-%d")
    存了 = 存檔(hist, now)

    今日 = datetime.now().strftime("%m-%d")
    今天筆數 = sum(1 for r in hist if r["t"].startswith(今日))
    覆蓋 = sorted({r["t"][:5] for r in hist})
    if 覆蓋:
        print(f"dumpsys 現在留著 {len(hist)} 筆，涵蓋 {覆蓋[0]} ~ {覆蓋[-1]}")
    else:
        print("dumpsys 現在一筆震動記錄都沒有")
    for d, n in sorted(存了.items()):
        print(f"  {d}　新增 {n} 筆" if n else f"  {d}　沒有新的（本來就有）")

    # 🔴 這幾行是重點：緩衝區裡的總筆數**不是**「今天震了幾次」。
    #    被騙過一次：報告寫「抓到 54 筆」，而那 54 筆全是前幾天的，今天其實 0 筆。
    if 今天筆數:
        print(f"\n  今天（{今日}）實際震了 **{今天筆數} 次**")
    else:
        print(f"\n  ⚠ 今天（{今日}）**一次都沒震**"
              f"（緩衝區裡最新的是 {覆蓋[-1] if 覆蓋 else '無'}）")
        print("     一整天沒震是有可能的，"
              "但『沒在收』長得一模一樣 —— 兩者要靠別的證據分。")

    only_today = "--只看今天" in sys.argv
    today = datetime.now().strftime("%m-%d")

    print("\n=== 誰在震（按套件統計）===")
    tally: dict[str, list[int]] = {}
    for r in hist:
        if only_today and not r["t"].startswith(today):
            continue
        tally.setdefault(r["pkg"], []).append(r["ms"])
    for pkg, ms in sorted(tally.items(), key=lambda x: -len(x[1])):
        mine = "  ← 我們" if "watchbridge" in pkg else ""
        print(f"  {len(ms):4d} 次  {sum(ms)/len(ms):6.0f}ms 平均  {pkg}{mine}")

    marks = buzz_marks(day)
    print(f"\n=== 按了「震了」{len(marks)} 次，各自附近有什麼 ===")
    if not marks:
        print("  （這一天沒有「震了」標記）")
    for mt in marks:
        t = datetime.fromisoformat(mt)
        print(f"  按的時間 {t:%H:%M:%S}")
        near = [r for r in hist
                if abs((補年份(r["t"], now) - t).total_seconds()) <= 180]
        if not near:
            # ⚠ 這種情況**不要當成人記錯**。可能是錶帶滑動，也可能是
            #   dumpsys 已經把那段輪掉了。兩個原因的處理方式完全不同。
            print("     ⚠ 前後三分鐘系統沒有任何震動記錄 —— "
                  "可能不是震動（錶帶？），也可能是記錄已經被輪掉了")
        for r in near:
            mine = "  ★ 是我們" if "watchbridge" in r["pkg"] else ""
            print(f"     {r['t'][-8:]}  {r['ms']:5d}ms  {r['usage']:12s} {r['pkg']}{mine}")


if __name__ == "__main__":
    utf8_output.on()
    main()
