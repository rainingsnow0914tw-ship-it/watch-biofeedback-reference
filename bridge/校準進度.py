#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""校準進度 —— 標記過的東西，還差多少才夠用。

為什麼要有這支：
    標記要累積一陣子才派得上用場，過程中卻看不出差別，做的人很容易半路放棄。
    所以這支把進度畫出來，並且回答兩件事：每一種標到多少才夠，**哪幾種現在就不用再標**。

## 這支在算什麼

每一種標記，需要累積夠多**乾淨的樣本**，才看得出「這個人的 X 長什麼樣」。
夠了之後，那一項就**不必再標**了。

```
還在收集   → 請繼續標
夠了       → **可以不用標了**
永遠要標   → 資料上永遠分不出來的那幾種
```

## ⚠ 兩個誠實的地方

**一、樣本數不是全部，離散程度才是。**
七個「起床」樣本，動作量從 10 散到 400（數字是編的）的話，七個等於零 ——
所以這裡同時看 n 跟四分位距，兩個都要過。

**二、有些東西永遠需要人講，不會畢業。**
```
脫錶            感測器永遠分不出「脫下來」跟「戴著沒動」（實測有 76.6% 分不清）
不舒服          這是警報要對照的**唯一**主觀真相，沒有替代品
任何覺得怪的事   按鈕上沒有的格子，本來就只有本人知道
```
**把這幾項標成「永久」不是偷懶，是誠實。**

用法：
    python 校準進度.py"""

from __future__ import annotations

import json
import statistics
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from 覆蓋率 import classify, day_files
import utf8_output

HERE = Path(__file__).resolve().parent
BIO = HERE.parent / "生理資料" / "手錶橋接"
VOICE = HERE.parent / "生理資料" / "語音筆記"

# 每一種要幾個樣本才算學得起來。
# 依據：Fitbit 靜息心率用 30 天基線、Samsung 活力分數建議 7 天。
# 這裡的單位是「事件次數」不是天數 —— 走路一天可能發生四次，生理期一個月才一次。
TARGET = {
    # 沒有「起床」「睡覺」：三星自己判得出來，見下面的 三星接手
    "exercise": 20, "buzz": 20,
    "medicine": 10, "period": 6,

    # ⚠ 下面兩個改過。第一版的目標數字是沒查就寫的，真的去看資料才發現：
    #
    # ① 上廁所：**白天標了沒有用。** 白天上廁所就是走一分鐘，跟任何一次短走路在資料上一模一樣。
    #    半夜的才有用：半夜起身，光看數據不知道原因（上廁所？惡夢？翻身？），
    #    而夜裡起來幾次，本來就是看睡眠品質會問的事。
    #    → 所以目標按「一晚一次」抓，而且只算 22:00~08:00 的。
    "toilet": 10,

    # ② 吃飯：**順口提到就好，不要變成每天的功課。**
    #    人清醒時的心率本來就會上下晃，而進食造成的心率上升文獻上是 5~15 bpm，
    #    餐後的變化被平常的起伏蓋過去，要看得出來需要非常多樣本。
    #    ⚠ 但有一種情況很值錢：**吃完之後不舒服**。那時候的「剛吃過」是關鍵脈絡。
    "meal": 6,
}

# 只在這個時段內才算數的標籤。
# 半夜的看得出意義，白天的分不出來 —— 分不出來就別浪費人的力氣。
ONLY_AT_NIGHT = {"toilet": (22, 8)}

# 🤖 已經不用按、改由三星判讀自動補上的。
#
# 「睡著的那一刻」跟「剛醒的那一刻」，是一個人最不可能去按按鈕的兩個時刻。
# 需要人在那時候動手的設計，本身就不成立；戴錶的人年紀大、或不習慣操作手錶的時候更是。
#
# 而三星健康自己就在判，還分得出深眠／REM。由我們自己的手機 app 讀回來
# （`/sleep`，見 HealthConnect.kt），不再經過第三方。
三星接手 = {
    "sleep": "三星判得出入睡時刻，還分得出深眠／REM",
    "wake":  "睡眠段的結束就是起床時刻",
}

# 永遠需要人講的，不設目標。
FOREVER = {
    "off_wrist": "感測器永遠分不出「脫下來」跟「戴著沒動」",
    "unwell": "警報要對照的唯一主觀真相，沒有替代品",
}
NAME = {"meal": "吃飯", "toilet": "上廁所", "unwell": "不舒服", "buzz": "震了", "wake": "起床", "sleep": "睡覺",
        "exercise": "運動", "medicine": "吃藥", "period": "生理期",
        "off_wrist": "脫錶", "other": "其他"}

# 離散程度的門檻：四分位距 / 中位數。超過這個代表樣本還太亂，
# 不管收了幾個都還學不起來。
MAX_SPREAD = 0.8


def T(r: dict) -> datetime:
    return datetime.fromisoformat(r["t"])


def load_all() -> tuple[list[dict], set[str], int]:
    """Only samples from fully observed, quality-gated days can advance calibration.

    Keep this separate from recording: a human mark on an ineligible day still
    exists in the raw file, but its surrounding sensor context cannot train a
    dependable motion profile.
    """
    out: list[dict] = []
    valid_days: set[str] = set()
    total_days = 0
    for f in day_files(BIO):
        day = f.stem
        total_days += 1
        day_rows: list[dict] = []
        with open(f, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if not line.startswith("{"):
                    continue
                try:
                    row = json.loads(line)
                    if isinstance(row, dict):
                        day_rows.append(row)
                except Exception:
                    continue
        if classify(day_rows, day)["quality"] != "sufficient":
            continue
        valid_days.add(day)
        out.extend(r for r in day_rows if r.get("type") in ("motion", "mark"))
    out.sort(key=lambda r: r["t"])
    return out, valid_days, total_days


def bar(n: int, target: int, w: int = 18) -> str:
    fill = min(w, round(w * n / target)) if target else w
    return "█" * fill + "░" * (w - fill)


def main() -> None:
    utf8_output.on()
    recs, valid_days, total_days = load_all()
    marks = [r for r in recs if r.get("type") == "mark"]
    mo = [r for r in recs if r.get("type") == "motion" and r.get("trust") is True]

    # **語音也要算進來。**
    #   語音只有內容、沒有標籤：不補這一層，用講的記一百次，進度條也不會動一格。
    #   標籤由 聽懂她說什麼.py 給，而且只有真的讀過整句的才算數。
    #
    #   ⚠ 從一句話裡讀出來的標籤可能讀錯，跟親手按的不一樣，
    #     所以分開數、輸出用 🎤 標出來。混在一起就再也分不開了。
    import 聽懂她說什麼
    events: list[tuple[datetime, str, str]] = [
        (T(m), (m.get("tag") or m.get("label") or "?"), "button") for m in marks
    ]
    voice_n = 0
    for f in day_files(VOICE):
        with open(f, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if not line.strip():
                    continue
                try:
                    v = json.loads(line)
                except Exception:
                    continue
                if str(v.get("t", ""))[:10] not in valid_days:
                    continue
                for tg in 聽懂她說什麼.抽標籤(v.get("text", ""), v.get("t"))[0]:
                    events.append((datetime.fromisoformat(v["t"]), tg, "voice"))
                    voice_n += 1

    prof: dict[str, list[float]] = defaultdict(list)
    src: dict[str, int] = defaultdict(int)
    skipped_daytime = 0
    for t, tag, how in events:
        # 白天的上廁所不算（原因見 TARGET）
        if tag in ONLY_AT_NIGHT:
            lo, hi = ONLY_AT_NIGHT[tag]
            if not (t.hour >= lo or t.hour < hi):
                skipped_daytime += 1
                continue
        a = [r["activity"] for r in mo if 0 <= (T(r) - t).total_seconds() <= 900]
        if a:
            prof[tag].append(statistics.median(a))
            if how == "voice":
                src[tag] += 1

    print("═══ 校準進度：還要多少樣本，才認得出「你的 X」═══\n")
    print(f"  有效日 {len(valid_days)}/{total_days}（只採完整日且有效資料 ≥70%；今天未完不計）\n")
    if voice_n:
        print(f"  （其中 {voice_n} 個是**從語音聽出來的**，用 🎤 標出來 —— "
              "不是親手按的。標錯的話，去改 人工標記.json。）\n")
    done, doing = [], []
    for tag, target in TARGET.items():
        v = sorted(prof.get(tag, []))
        n = len(v)
        spread = None
        if n >= 4:
            q1, q3 = v[n // 4], v[3 * n // 4]
            med = v[n // 2]
            spread = (q3 - q1) / med if med else 99
        ok = n >= target and spread is not None and spread <= MAX_SPREAD
        (done if ok else doing).append((tag, n, target, spread, v))

    if doing:
        print("  還在收集（請繼續標）")
        for tag, n, target, spread, v in sorted(doing, key=lambda x: -x[1] / x[2]):
            s = f"  {NAME.get(tag, tag):5s} {bar(n, target)} {n:3d}/{target}"
            if src.get(tag):
                s += f"　🎤{src[tag]}"
            if spread is not None and spread > MAX_SPREAD:
                s += f"　⚠ 但目前還很散（動作量 {v[0]:.0f}~{v[-1]:.0f}）"
            elif n == 0:
                s += "　（一次都還沒有）"
            print(s)
    if done:
        print("\n  ★ 夠了，可以不用再標")
        for tag, n, target, spread, v in done:
            print(f"  {NAME.get(tag, tag):5s} {bar(n, target)} {n:3d}/{target}"
                  + (f"　🎤{src[tag]}" if src.get(tag) else "")
                  + f"　動作量中位 {v[len(v)//2]:.0f}")

    print("\n  ⊙ 這幾項**永遠**要你講（不會畢業）")
    for tag, why in FOREVER.items():
        n = len(prof.get(tag, []))
        print(f"  {NAME.get(tag, tag):5s} 有效日可用 {n:3d} 次（其他日原始標記保留）　—— {why}")

    print(f"{chr(10)}  🤖 這幾種**已經不用按了**（三星自己判得出來）")
    for tag, why in 三星接手.items():
        n = len(prof.get(tag, []))
        print(f"  {NAME.get(tag, tag):5s} 有效日可用 {n:3d} 次（不代表歷史總次數）　—— {why}")
    print("     （睡著跟剛醒，是最按不到按鈕的兩個時刻，本來就不該靠人按。）")
    print("\n  ⊘ 這幾種**不用記**（記了也學不到東西）")
    print("    白天上廁所　—— 走一分鐘，跟任何短走路一模一樣，一天還好幾次")
    print("    戴上手錶　　—— 脈搏回來就知道了")
    print("    充電　　　　—— 電路上的物理事實，100% 分得出來")
    if skipped_daytime:
        print(f"    （已經略過 {skipped_daytime} 個白天的上廁所記錄）")

    # 進度總結
    tn = sum(min(len(prof.get(t, [])), g) for t, g in TARGET.items())
    tg = sum(TARGET.values())
    print(f"\n  總進度 {tn}/{tg}　{bar(tn, tg, 30)}　{tn/tg:.0%}")
    print(f"  手錶資料 30 天基線：{len(valid_days)}/30 個有效日　"
          "（這是資料品質進度，尚未重建 HC 各型別基線）")
    days = len({m["t"][:10] for m in marks})
    if days and tn:
        rate = tn / days
        left = (tg - tn) / rate if rate else 0
        print(f"  照目前速度（{days} 天 {tn} 個有效樣本，每天 {rate:.1f} 個），"
              f"**還要約 {left:.0f} 天**")
        print("  ⚠ 這是照『目前』的速度算的，多標一點，它自己會往下掉。")


if __name__ == "__main__":
    main()
