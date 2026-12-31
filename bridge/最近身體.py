#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""最近身體 —— 把摘要層最近幾小時的紀錄用白話印出來，給 AI（或人）拿來核對一句話。

為什麼要有這支：
    verify_claim.py 只認「運動／睡覺／休息」三種說法，而人平常會講的是
    「剛搬完一堆箱子」「下午都在開會」「今天一直打噴嚏」。那些沒有現成的判斷式，
    但**摘要層每小時都有一筆**：戴沒戴、心率上下界、動作量、皮膚溫差。
    把它印出來，讓讀的人對著那句話自己判斷。

三條規矩（跟整個專案一樣）：
    ① trusted_minutes 低的小時，數字不可信 —— 一定印涵蓋率
    ② 沒有那一小時的紀錄 ＝「沒看到」，不是「沒事」
    ③ 只印事實，不下「狀態不錯」這種結論；結論由讀的人下

用法：
    python 最近身體.py                          # 最近 3 小時
    python 最近身體.py --hours 8
    python 最近身體.py --day 2026-01-05         # 某一整天
    python 最近身體.py --day 2026-01-05 --json  # 原始的小時摘要"""
from __future__ import annotations
import argparse, json, datetime as dt
from pathlib import Path

import utf8_output

ROOT = Path(__file__).resolve().parent.parent
SUMMARY = ROOT / "生理資料" / "摘要"

def load_day(day: str):
    f = SUMMARY / f"{day}.jsonl"
    # 摘要要有人跑 摘要層.py 才會更新，原始檔卻一直在長。拿舊的摘要來看，
    #   算完之後才收到的那幾個小時全部是 no_data，明明戴著也會被說成沒戴（真的發生過）。
    # 所以今天的檔超過 15 分鐘沒更新就當場重算（讀本機原始檔，幾秒鐘）。
    import time
    raw = ROOT / "生理資料" / "手錶橋接" / f"{day}.jsonl"
    stale_today = day == dt.datetime.now().strftime("%Y-%m-%d") and f.exists() and time.time() - f.stat().st_mtime > 900
    # 過去的日子也一樣：原始檔比摘要新，就是摘要算完之後又補了東西進來。
    stale_any = f.exists() and raw.exists() and raw.stat().st_mtime > f.stat().st_mtime
    if stale_today or stale_any:
        import subprocess, sys
        subprocess.run([sys.executable, "-X", "utf8", str(Path(__file__).with_name("摘要層.py")), day],
                       capture_output=True, cwd=str(Path(__file__).parent))
    if not f.exists() and not raw.exists():
        # 那天連原始檔都沒有：沒有東西可以算。硬去算，只會多出一個每小時都寫 no_data 的摘要檔，
        #   下面就把「還沒收過資料」讀成「沒戴」。
        return []
    if not f.exists():
        # 那天沒人算過摘要 → 當場算（摘要層.py 讀的是本機原始檔，不碰裝置）
        import subprocess, sys
        subprocess.run([sys.executable, "-X", "utf8", str(Path(__file__).with_name("摘要層.py")), day],
                       capture_output=True, cwd=str(Path(__file__).parent))
    if not f.exists():
        return []
    rows = []
    for line in f.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            r = json.loads(line)
        except json.JSONDecodeError:
            continue
        if r.get("layer") == "hour":
            rows.append(r)
    return rows


def samsung_sleep_sessions():
    """三星健康判的睡眠段，回 [(start, end)]，當地時間。跟身體電量、今日報告讀同一份，而且重疊的已經合併：
    同一覺被算兩次的話，下面一個小時會加出 120 分鐘。"""
    import 身體狀態
    return [(x["start"], x["end"]) for x in 身體狀態.all_sleep(SUMMARY.parent)]


def samsung_minutes(t_hour: dt.datetime, sessions) -> int:
    """這一小時裡三星說在睡的分鐘數。"""
    h0, h1 = t_hour, t_hour + dt.timedelta(hours=1)
    m = 0
    for a, b in sessions:
        lo, hi = max(a, h0), min(b, h1)
        if hi > lo:
            m += int((hi - lo).total_seconds() // 60)
    return m

def phone_col(r):
    """那小時手機在家還是出門、螢幕亮幾分鐘、解鎖幾次、電量。沒有手機的紀錄就印「手機 —」。"""
    try:
        import 手機情境
        t0 = dt.datetime.fromisoformat(r["t"]); t1 = min(t0 + dt.timedelta(hours=1), dt.datetime.now())
        return 手機情境.fmt_hour(手機情境.window_stats(t0, t1))
    except Exception:
        return "手機 —"


def posture_desc(tilt, spread=None) -> str:
    """錶面傾角 → 人話。0＝錶面朝上平放；50 上下＝手平放著；70～110＝手垂著或立著；
    超過 110＝錶面翻向自己（像躺著舉手機）。

    每一句的主詞都要寫出來，而且寫的是戴錶的人的手。這一行是給 AI 讀的：以前寫「像手放桌上」「放著」，
    它轉述的時候把主詞換成錶，講成錶被拿下來、靜靜放在桌上。人明明戴著，同一個錯出現過好幾次。
    傾角只知道錶面朝哪裡，分不出手是放在桌上、扶手、腿上還是被子上，所以也不要只舉「桌上」一個例子。
    錶有沒有戴著是另一件事，看涵蓋那一欄，不看傾角。"""
    if tilt is None:
        return ""
    if tilt < 25: d = "錶面朝上近水平（戴錶的人的手平攤著；沒戴的時候才是錶被放著）"
    elif tilt < 65: d = "戴錶的人的手平放著（扶手、腿上、被子上、鍵盤前都會這樣；說的是手，不是錶被拿下來放著）"
    elif tilt < 110: d = "手垂著或立著"
    elif tilt < 150: d = "錶面翻向自己（像躺著舉手機看）"
    else: d = "錶面朝下"
    if spread is not None and spread >= 60: d += "，姿勢換來換去"
    elif spread is not None and spread < 10: d += "，很穩"
    return d


def posture_line(now: dt.datetime) -> str:
    """最近 15 分鐘的姿態（讀原始 motion 的 tilt）。
    沒有這一行的話，讀這份報告的 AI 會以為手錶量不到姿勢，直接說它不知道。"""
    raw = ROOT / "生理資料" / "手錶橋接"
    pts = []
    for d in {(now - dt.timedelta(minutes=15)).strftime("%Y-%m-%d"), now.strftime("%Y-%m-%d")}:
        f = raw / f"{d}.jsonl"
        if not f.exists():
            continue
        try:
            with f.open("rb") as fh:
                fh.seek(0, 2); size = fh.tell(); fh.seek(max(0, size - 400_000))
                tail = fh.read().decode("utf-8", errors="replace")
        except Exception:
            continue
        for line in tail.splitlines():
            if '"type":"motion"' not in line or '"tilt"' not in line:
                continue
            try:
                r = json.loads(line); t = dt.datetime.fromisoformat(r["t"][:19])
            except Exception:
                continue
            if now - dt.timedelta(minutes=15) <= t <= now and isinstance(r.get("tilt"), (int, float)) and r["tilt"] >= 0:
                pts.append((t, r["tilt"], r.get("activity")))
    if len(pts) < 3:
        return "  姿態：最近 15 分鐘沒有傾角資料（錶還沒送到，或錶上的 app 是舊版）。"
    tilts = sorted(x[1] for x in pts); med = tilts[len(tilts) // 2]; spread = tilts[-1] - tilts[0]
    mots = [x[2] for x in pts if x[2] is not None]; mo = sorted(mots)[len(mots) // 2] if mots else None
    return (f"  姿態（最近 15 分鐘，{len(pts)} 筆）：錶面傾角中位 {med:.0f} 度、最大最小差 {spread:.0f} 度"
            + (f"、動作中位 {mo:.0f}" if mo is not None else "") + f" → {posture_desc(med, spread)}。")


def fmt(r, sessions=None):
    c = r.get("cover", {})
    hr = r.get("hr") or {}
    mo = r.get("motion") or {}
    tp = r.get("temp") or {}
    t = r["t"][11:16]
    trusted = c.get("trusted_minutes", 0)
    worn = c.get("worn_minutes", 0)
    off = c.get("explicit_off_minutes", 0)
    chg = c.get("charging_minutes", 0)
    cover = f"可信{trusted:>2}分 戴{worn:>2} 脫{off:>2} 充{chg:>2}"
    hr_s = f"心率 {hr['lo']:>3}–{hr['p50']:>3}–{hr['hi']:>3}" if hr else "心率  —  —  — "
    mo_s = f"動作 {mo.get('p50', 0):>6.1f}" if mo else "動作     — "
    tp_s = f"溫差 {tp['delta_ref_p50']:>+5.2f}" if tp and tp.get("delta_ref_p50") is not None else "溫差    — "
    ti = mo.get("tilt_p50") if mo else None
    ti_s = f"傾角 {ti:>5.0f}°" if ti is not None else "傾角   — "
    flag = "" if trusted >= 30 else "  ⚠ 可信分鐘太少，數字別當真"

    ss = ""
    if sessions is not None:
        m = samsung_minutes(dt.datetime.fromisoformat(r["t"]), sessions)
        ss = f"  三星:{'睡' + str(m).rjust(2) if m else ' — '}"
        if m >= 30 and r.get("verdict") in ("no_data", "off", "charging"):
            flag += "  ⚠ 三星說在睡、錶說沒戴／沒資料：兩邊不一致，別只信一邊"
    return f"  {t}  {cover}  {hr_s}  {mo_s}  {ti_s}  {tp_s}{ss}  {phone_col(r):<22}→ {r.get('verdict','?')}{flag}"

def rhythm_line(now: dt.datetime) -> str:
    """上一次長休息是什麼時候、醒來多久了。這一行是給 AI 看的：**不要照鐘點催人睡覺。**

    輪班、跨時區、作息不固定的人，深夜可能才剛起床：鐘點不能代表他醒了多久。
    從過去 36 小時裡找最後一段「3 小時以上沒戴、充電、或很靜」，當作上一次長休息；三星睡眠有紀錄就並排。"""
    rows = [r for d in sorted({(now - dt.timedelta(hours=h)).strftime("%Y-%m-%d") for h in (0, 12, 24, 36)})
            for r in load_day(d) if dt.datetime.fromisoformat(r["t"]) <= now and dt.datetime.fromisoformat(r["t"]) >= now - dt.timedelta(hours=36)]
    def restish(r):
        c = r.get("cover", {}); mo = (r.get("motion") or {}).get("p50")
        return c.get("trusted_minutes", 0) < 10 or (mo is not None and mo < 25)
    blocks, cur = [], None
    for r in rows:
        t = dt.datetime.fromisoformat(r["t"])
        if restish(r):
            if cur and t == cur[1]:            # 只接真正相鄰的小時
                cur[1] = min(t + dt.timedelta(hours=1), now)   # 終點不能超過現在
            else:
                if cur: blocks.append(cur)
                cur = [t, min(t + dt.timedelta(hours=1), now)]
        else:
            if cur: blocks.append(cur); cur = None   # 中間有活動的小時就斷開
    if cur: blocks.append(cur)
    long = [b for b in blocks if (b[1] - b[0]) >= dt.timedelta(hours=3)]
    parts = []
    if not any(r.get("cover", {}).get("trusted_minutes", 0) > 0 for r in rows):
        # 一筆可信的資料都沒有（剛裝好、收集器還沒跑過）。這不是「沒戴／充電」，也不是「沒有長休息」，是還沒有東西可以看。
        parts.append("錶看：過去 36 小時沒有收到資料（還沒開始收，或資料還沒傳回電腦；不代表沒戴）")
    elif long:
        a, b = long[-1]
        inblk = [r for r in rows if a <= dt.datetime.fromisoformat(r["t"]) < b]
        unseen = lambda r: r.get("cover", {}).get("trusted_minutes", 0) < 10
        n_off = sum(1 for r in inblk if unseen(r))
        awake_h = max(0.0, (now - b).total_seconds() / 3600)
        if n_off >= len(inblk) * 0.6:
            # 沒戴、沒資料**不是休息的證據**，只能說這段看不到、之後有資料多久
            parts.append(f"錶看：{a:%m-%d %H:%M}～{b:%H:%M} 沒戴／充電（這段看不到，不能算睡了多久），之後有資料約 {awake_h:.1f} 小時")
        elif awake_h < 0.2 and unseen(inblk[-1]):
            # 沒資料的小時也會被算成「很靜」。人出門了、錶的資料傳不回來，
            #   不能寫成「到現在都很靜」，讀的人會以為他還在睡。只說到最後有資料的那個小時。
            end = dt.datetime.fromisoformat([r for r in inblk if not unseen(r)][-1]["t"]) + dt.timedelta(hours=1)
            parts.append(f"錶看：{a:%m-%d %H:%M}～{end:%H:%M} 很靜（像在睡／休息）；{end:%H:%M} 之後幾乎沒有資料，看不到（不代表還在睡，也可能是出門了）")
        elif awake_h < 0.2:
            parts.append(f"錶看：{a:%m-%d %H:%M} 起到現在都很靜（像在睡／休息）")
        else:
            parts.append(f"錶看：最後一段長休息 {a:%m-%d %H:%M}～{b:%H:%M}（戴著但很靜，像在睡），之後醒著約 {awake_h:.1f} 小時")
    else:
        parts.append("錶看：過去 36 小時沒有 ≥3 小時的長休息段")
    ss = [x for x in samsung_sleep_sessions() if x[1] >= now - dt.timedelta(hours=36)]
    if ss:
        a, b = ss[-1]
        parts.append(f"三星：最近一段睡眠 {a:%m-%d %H:%M}～{b:%H:%M}")
    else:
        parts.append("三星：36 小時內沒有睡眠紀錄（可能還沒同步）")
    return "  作息：" + "；".join(parts) + "。醒來不到 8 小時的話，不要只因為時間晚就催睡。"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--hours", type=float, default=3.0)
    ap.add_argument("--day")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    now = dt.datetime.now()
    if a.day:
        rows = load_day(a.day); title = f"{a.day} 整天"
        if a.day == now.strftime("%Y-%m-%d"):
            rows = [r for r in rows if dt.datetime.fromisoformat(r["t"]) <= now]
    else:
        since = now - dt.timedelta(hours=a.hours)
        days = sorted({since.strftime("%Y-%m-%d"), now.strftime("%Y-%m-%d")})
        rows = [r for d in days for r in load_day(d)
                if since.replace(minute=0, second=0, microsecond=0) <= dt.datetime.fromisoformat(r["t"]) <= now]
        title = f"最近 {a.hours:g} 小時（到 {now:%H:%M}）"
    print(f"═══ 最近身體：{title} ═══")
    try:
        print(rhythm_line(now))
    except Exception as e:
        print(f"  作息：算不出來（{e}）")
    try:
        print(posture_line(now))
    except Exception as e:
        print(f"  姿態：算不出來（{e}）")
    if not rows:
        print("  ⚠ 這段時間摘要層沒有任何紀錄 —— 是「沒看到」，不是「沒事」。")
        print("    先跑 python 每天對一下.py 或看 生理資料/puller.log。")
        return
    if a.json:
        for r in rows: print(json.dumps(r, ensure_ascii=False))
        return
    sessions = samsung_sleep_sessions()
    print("  時刻   涵蓋（分鐘）                 心率 低–中–高      動作中位   傾角      皮膚溫差   三星睡眠  手機（在家／螢幕／電量）  判定")
    for r in rows: print(fmt(r, sessions))
    # 連續兩小時以上 no_data，多半是管路的問題（手機沒拉到、摘要算早了），不是人沒戴。
    run = max_run = 0
    for r in rows:
        run = run + 1 if r.get("verdict") == "no_data" else 0
        max_run = max(max_run, run)
    if max_run >= 2:
        print(f"  ⚠ 有連續 {max_run} 小時 no_data：**沒收到 ≠ 沒戴**。先看管路（python 四條管路.py），不要直接說「應該沒戴」。")
    n_ok = sum(1 for r in rows if r.get("cover", {}).get("trusted_minutes", 0) >= 30)
    print(f"\n  {len(rows)} 個小時有紀錄，其中 {n_ok} 個可信（≥30 分鐘）。no_data = 那小時完全沒收到東西（沒戴、沒連、或還沒拉）。")
    print("  傾角＝錶面相對水平：~50 手在桌上／鍵盤前、70～110 垂著或立著、>110 錶面朝下或翻向自己——要配動作看：動作 <60 很靜才像躺著舉手機；動作 >200 是走路手垂著甩，不是舉手機（只看傾角會認錯：有一次在室內走來走去，被說成舉了 15 分鐘手機）。一小時的傾角是中位數，不能說成「這 15 分鐘都怎樣」。")
    print("  手機欄：在家＝手機連著家裡 Wi-Fi；亮＝螢幕亮的分鐘；錶很靜＋手機亮＝在滑手機，不是睡著也不是放鬆。")
    print("  心率單位 bpm；動作是每分鐘活動量中位（<30 很靜、>200 在動）；溫差 = 皮膚 − 錶身（負很多 = 多半沒戴）。")

if __name__ == "__main__":
    utf8_output.on()
    main()
