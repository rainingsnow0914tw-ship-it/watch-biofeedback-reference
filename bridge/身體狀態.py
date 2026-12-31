#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""身體狀態 —— ① 用 HRV 看現在累不累　② 醒來時的「身體電量」一行。

**不是醫療判斷**：只拿戴錶的人跟他自己的平常比高低，不講診斷、不講正常值。資料不夠就說看不到，不准猜。

夜裡是哪一段時間，照這個順序找：
  ① 三星健康記到的睡眠。兩個來源合起來看：生理資料/睡眠.json（手機 App 的 /sleep，由 手機資料接回來.py 存下來）
     和 生理資料/series/sleep.jsonl（hc_puller.py 從 Health Connect 拉的）。
  ② 那天沒有睡眠紀錄，就用 config/brain.local.json「作息」裡的「平常幾點睡」「平常幾點起」。
  ③ 兩樣都沒有 → 直接說還不知道，那一晚的 HRV 和靜息心率不算。
     程式裡不放一個預設時段頂著：拿錯的時段一樣算得出有模有樣的數字，沒有人看得出它是錯的。

HRV 的基準只拿**同一支錶**的窗口：換一支錶，同一個人的 HRV 會整個換一個水準（原因見 ibi_windows.py 檔頭）。
兩支混在一起當基準，換錶之後每天都會被判成很累。用 Window.raw 分。

基準也只拿**同一段**的窗口：同一支錶，系統更新之後心跳間隔也可能換一把尺（ibi_windows.py 檔頭 🟢）。
量的方法變了，同一個人的數字會整個高一截或低一截。拿換尺以前的基準去比換尺以後的數字，
會連續好幾天說成「不錯」，身體電量的 HRV 項也跟著加滿，而且沒有任何錯誤訊息。
  · 切點是設定值（config/brain.local.json 的「心跳間隔」→「換尺的時刻」），預設是空的，要自己填。
  · baseline() 只收跟「要比的那一刻」同一段的窗。新的一段還不夠（30 窗、2 天）就不判，照實說還在重新認識。
  · 最近幾小時、或一個晚上剛好跨過切點：只看後半段，前半段是另一把尺量的。
  · 刻度太粗的窗（ibi_windows.COARSE_STEP，預設 32）不收。窗其實有、只是都太粗的時候，說「現在算不準」，
    並講明是錶這邊的事：這種時候叫人把錶戴好、把手放著別動，都沒有用。
  · 切點讀不到（設定檔正被別的程式開著、或寫壞了）→ 也不判。讀不到不等於沒有切點。

用法：
  python 身體狀態.py tired                 # 現在累不累
  python 身體狀態.py battery 2026-01-05    # 那天醒來時的身體電量"""
from __future__ import annotations
import datetime as dt, json, statistics, sys
from pathlib import Path

import utf8_output

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
WATCH = ROOT / "生理資料" / "手錶橋接"
sys.path.insert(0, str(HERE))

BASE_DAYS = 14
BASE_MIN_WIN = 30        # 基準至少 30 個可信窗
BASE_MIN_DAYS = 2        # 而且至少來自 2 天
NOW_HOURS = 6            # 「現在」看最近 6 小時的可信窗
NOW_MIN_WIN = 3
TIRED_RATIO = 0.80       # 比基準低 20% 以上＝累
GOOD_RATIO = 1.10        # 比基準高 10% 以上＝不錯

_CACHE: dict = {}


def _day(day: str) -> tuple[list[dict], list[dict]]:
    """那天錶檔切出來的窗，分兩堆：（可信的, 夠靜夠乾淨、只因為刻度太粗沒收的）。
    依檔案大小＋修改時間＋「從哪一刻起用刻度擋」快取（一天約 0.3 秒）。
    切點也放進快取的鑰匙：切點常常是事後才填的，填了之後同一個檔要重算，不能拿填之前的答案。"""
    f = WATCH / f"{day}.jsonl"
    if not f.exists():
        return [], []
    from ibi_windows import windows_from_file, coarse_from_ms, TRUST_MIN
    from hrv import analyse
    since = coarse_from_ms()          # 切點讀不到會丟 EraCutsUnreadable：往上丟，不能當成那天沒有窗、更不能把空的記進快取
    st = f.stat()
    k = (day, st.st_size, st.st_mtime, since)
    if k in _CACHE:
        return _CACHE[k]
    good, rough = [], []
    try:
        for w in windows_from_file(f, trusted_only=False, coarse_from_ms=since):
            r = analyse(w)
            if not r:
                continue
            t = dt.datetime.fromtimestamp(w.start_ms / 1000)
            if r.trusted:
                good.append({"t": t, "rmssd": r.rmssd_ms, "raw": bool(getattr(w, "raw", False)), "conf": r.confidence, "step": w.step})
            elif w.coarse and w.confidence >= TRUST_MIN:
                rough.append({"t": t, "step": w.step})
    except Exception:
        good, rough = [], []
    _CACHE[k] = good, rough
    return good, rough


def day_windows(day: str) -> list[dict]:
    """那天錶檔裡可信的 HRV 窗 → [{t, rmssd, raw, conf, step}]。"""
    return _day(day)[0]


def day_coarse(day: str) -> list[dict]:
    """那天夠靜、夠乾淨，只因為刻度太粗而沒收的窗 → [{t, step}]。
    另外留著，tired() 才分得出「沒量到」和「量到了、可是錶給的刻度太粗」。"""
    return _day(day)[1]


def _windows(since: dt.datetime, until: dt.datetime, of=None) -> list[dict]:
    out = []
    d = since.date()
    while d <= until.date():
        out += [w for w in (of or day_windows)(d.isoformat()) if since <= w["t"] < until]
        d += dt.timedelta(days=1)
    return out


def coarse_windows(since: dt.datetime, until: dt.datetime) -> list[dict]:
    """這段時間裡只因為刻度太粗而沒收的窗。"""
    return _windows(since, until, day_coarse)


def _same_era(ws: list[dict]) -> list[dict]:
    """只留跟最後一個窗同一段的。跨過切點的前半段丟掉：那是另一把尺量的，放在一起取中位沒有意義。"""
    if not ws:
        return ws
    from ibi_windows import era_cuts, era_of
    cuts = era_cuts()
    last = era_of(ws[-1]["t"], cuts)
    return [w for w in ws if era_of(w["t"], cuts) == last]


def baseline(now: dt.datetime, raw: bool | None = None, days: int = BASE_DAYS, ref: dt.datetime | None = None) -> dict:
    """個人基準：今天以前 days 天、同一支錶（raw）、同一段的可信窗中位數。不夠就 ok=False，並講清楚還差多少。

    ref＝要拿去比的那個量測是什麼時候的（沒給就當 now）。基準只收跟 ref 同一段的窗（ibi_windows.era_span）：
    換尺以後量的，不跟換尺以前的基準比；回頭算換尺以前的某一天，也只拿換尺以前的。
    切點落在回看的這 days 天裡、所以窗不夠 → ok=False、重新認識=True，理由會說不是資料少，是尺換了。"""
    from ibi_windows import era_span
    since = dt.datetime.combine(now.date() - dt.timedelta(days=days), dt.time())
    until = dt.datetime.combine(now.date(), dt.time())
    e0, e1 = era_span(ref or now)
    fresh = e0 is not None and e0 > since        # 這一段是最近才開始的：切點就在回看的這幾天裡
    ws = _windows(max(since, e0) if e0 else since, min(until, e1) if e1 else until)
    if raw is not None:
        ws = [w for w in ws if w["raw"] == raw]
    by_day = {}
    for w in ws:
        by_day.setdefault(w["t"].date(), []).append(w["rmssd"])
    n, nd = len(ws), len(by_day)
    if n < BASE_MIN_WIN or nd < BASE_MIN_DAYS:
        if fresh:
            # 這一句會交給 AI 去講，所以不帶日期：它只需要知道「現在不能比」，不需要知道是哪一天換的
            return {"ok": False, "n": n, "days": nd, "重新認識": True,
                    "why": f"錶的心跳間隔換過一把尺，之後量的不能跟以前的比，還在重新認識你的平常"
                           f"（新的基準目前 {n} 個可信靜止窗、{nd} 天；要 ≥{BASE_MIN_WIN} 窗、≥{BASE_MIN_DAYS} 天）"}
        return {"ok": False, "n": n, "days": nd, "why": f"基準還在累積（這支錶近 {days} 天只有 {n} 個可信靜止窗、{nd} 天；要 ≥{BASE_MIN_WIN} 窗、≥{BASE_MIN_DAYS} 天）"}
    top = max(len(v) for v in by_day.values())
    return {"ok": True, "median": statistics.median(w["rmssd"] for w in ws), "n": n, "days": nd,
            "lopsided": top > 0.8 * n}   # 一天佔八成以上 → 基準偏，可信度降一級


def tired(now: dt.datetime | None = None, hours: int = NOW_HOURS) -> dict:
    """現在累不累：最近 hours 小時的可信窗中位 ÷ 基準 → 累／普通／不錯＋可信度。看不到就 level=None。"""
    from ibi_windows import EraCutsUnreadable
    now = now or dt.datetime.now()
    try:
        return _tired(now, hours)
    except EraCutsUnreadable as e:
        return {"level": None, "line": f"HRV 先不判斷：{e}。設定檔修好之前不比，免得把兩把尺量的數字混在一起"}


def _tired(now: dt.datetime, hours: int) -> dict:
    since = now - dt.timedelta(hours=hours)
    # 可信的和「只是刻度太粗」的先放在一起看最後一個落在哪一段，再只留那一段的：這幾小時剛好跨過切點時，只看後半
    seen = _same_era(sorted(_windows(since, now) + coarse_windows(since, now), key=lambda w: w["t"]))
    recent = [w for w in seen if "rmssd" in w]
    if len(recent) < NOW_MIN_WIN:
        rough = [w for w in seen if "rmssd" not in w]
        # 窗其實夠，只是刻度太粗沒收。跟「沒量到」分開講：叫人把錶戴好、手放著別動，這時候都沒有用
        if rough and len(recent) + len(rough) >= NOW_MIN_WIN:
            return {"level": None, "coarse": True,
                    "line": f"HRV 現在算不準：錶交過來的心跳間隔刻度變粗了（{max(w['step'] for w in rough)} 毫秒一格，"
                            f"最近 {hours} 小時有 {len(rough)} 個窗因此不採用）。這是錶這邊的事，我們看到的是錶重開機之後刻度會變回細的；"
                            f"不是沒戴好、也不是手沒靜下來。先不判斷累不累"}
        return {"level": None, "line": f"HRV 看不到：最近 {hours} 小時只有 {len(recent)} 個可信的靜止窗（要 ≥{NOW_MIN_WIN}；錶要戴著、手靜下來 5 分鐘才量得到）"}
    raw = recent[-1]["raw"]
    base = baseline(now, raw, ref=recent[-1]["t"])
    cur = statistics.median(w["rmssd"] for w in recent)
    if not base["ok"]:
        return {"level": None, "rmssd": round(cur, 1), **({"重新認識": True} if base.get("重新認識") else {}),
                "line": f"HRV {cur:.1f} ms，但{base['why']}，先不判斷累不累"}
    ratio = cur / base["median"]
    level = "累" if ratio < TIRED_RATIO else "不錯" if ratio > GOOD_RATIO else "普通"
    conf = "高" if len(recent) >= 6 and base["days"] >= 4 else "中" if len(recent) >= NOW_MIN_WIN else "低"
    if base["lopsided"] and conf != "低":
        conf = {"高": "中", "中": "低"}[conf]
    pct = round((ratio - 1) * 100)
    return {"level": level, "conf": conf, "rmssd": round(cur, 1), "base": round(base["median"], 1), "pct": pct, "n": len(recent),
            "line": f"HRV {cur:.1f} ms，比平常（{base['median']:.1f}）{'高' if pct >= 0 else '低'} {abs(pct)}% → {level}"
                    f"（可信度 {conf}，{len(recent)} 個靜止窗；這是跟自己比，不是醫療判斷）"}


# ─────────────────────────── 身體電量 ───────────────────────────
SNAPSHOT = ROOT / "生理資料" / "睡眠.json"
SERIES = ROOT / "生理資料" / "series" / "sleep.jsonl"
_SLEEP: dict = {}


def _local(stamp: str) -> dt.datetime:
    """時間字串 → 這台電腦的當地時間（不帶時區）。舊版手機 App 會在尾巴多黏一段 [時區名]，先切掉。"""
    t = dt.datetime.fromisoformat(str(stamp).split("[")[0].replace("Z", "+00:00"))
    return t.astimezone().replace(tzinfo=None) if t.tzinfo else t


def _from_snapshot(file: Path) -> list[dict]:
    out = []
    for s in json.loads(file.read_text(encoding="utf-8")).get("sessions") or []:
        try:
            out.append({"start": _local(s["start"]), "end": _local(s["end"]), "asleep_seconds": int(s["asleep_seconds"])})
        except (KeyError, TypeError, ValueError):
            continue
    return out


def _from_series(file: Path) -> list[dict]:
    from hc_quality import AWAKE_STAGES
    out = []
    for line in file.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            r = json.loads(line)
            end, total = _local(r["session_end_time"]), int(r["duration_seconds"])
            awake = sum(int(s.get("duration_seconds") or 0) for s in r.get("stages") or []
                        if int(s.get("stage") or 0) in AWAKE_STAGES)
            out.append({"start": end - dt.timedelta(seconds=total), "end": end, "asleep_seconds": max(total - awake, 0)})
        except (AttributeError, KeyError, TypeError, ValueError):
            continue
    return out


def _count_once(ses: list[dict]) -> list[dict]:
    """同一覺常常有兩筆：兩個來源各給一次，或手機補送時結束差了幾十秒。
    重疊的只留比較長的那一筆，不然睡眠時數會加兩次，睡七小時變成十四小時。"""
    out: list[dict] = []
    for x in sorted((x for x in ses if x["end"] > x["start"]), key=lambda x: (x["start"], x["end"])):
        if out and x["start"] < out[-1]["end"]:
            if x["end"] - x["start"] > out[-1]["end"] - out[-1]["start"]:
                out[-1] = x
        else:
            out.append(x)
    return out


def all_sleep(folder: Path | None = None) -> list[dict]:
    """手機端給過的每一段睡眠 → [{start, end, asleep_seconds}]，照時間排好。哪個來源讀不到就跳過哪個。
    folder：生理資料放在別的資料夾時才要給。"""
    files = (folder / "睡眠.json", folder / "series" / "sleep.jsonl") if folder else (SNAPSHOT, SERIES)
    key = tuple((f, f.stat().st_size, f.stat().st_mtime) if f.exists() else (f,) for f in files)
    if _SLEEP.get("key") != key:
        found: list[dict] = []
        for read, file in zip((_from_snapshot, _from_series), files):
            try:
                found += read(file)
            except (OSError, ValueError, AttributeError):
                continue
        _SLEEP.update(key=key, value=_count_once(found))
    return _SLEEP["value"]


def sleep_sessions(day: str, folder: Path | None = None) -> list[dict]:
    """在那天醒來的每一段睡眠。用「哪天醒來」分，不用鐘點切：不是每個人都在早上起床。"""
    return [x for x in all_sleep(folder) if x["end"].date().isoformat() == day]


def usual_night() -> tuple[dt.time, dt.time] | None:
    """設定檔「作息」裡的（平常幾點睡, 平常幾點起）。沒填、只填一格、寫的不是 23:00 這種格式，都當成還不知道。"""
    from watch_brain import load_settings
    rest = load_settings()["作息"]
    try:
        bed, up = (dt.datetime.strptime(str(rest.get(k) or ""), "%H:%M").time() for k in ("平常幾點睡", "平常幾點起"))
    except (AttributeError, ValueError):
        return None
    return (bed, up) if bed != up else None


def night_spans(day: str, ses: list[dict], usual: tuple[dt.time, dt.time] | None) -> list[tuple[dt.datetime, dt.datetime]]:
    """那一晚要看哪幾段時間。有睡眠紀錄就一段一段照紀錄，兩段中間醒著的時間不算進來；
    沒有紀錄才用設定的平常時段（usual）；連設定都沒有就回空的，由呼叫端說還不知道，不能在這裡補一個。"""
    if ses:
        return [(x["start"], x["end"]) for x in ses]
    if not usual:
        return []
    bed, up = (dt.datetime.combine(dt.date.fromisoformat(day), t) for t in usual)
    return [(bed if bed < up else bed - dt.timedelta(days=1), up)]


def _hr_minutes(since: dt.datetime, until: dt.datetime) -> list[float]:
    """錶的每分鐘心率（hr／hr_ibi status=1）。"""
    per = {}
    d = since.date()
    while d <= until.date():
        f = WATCH / f"{d.isoformat()}.jsonl"
        if f.exists():
            with f.open(encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    if '"hr' not in line:
                        continue
                    try:
                        r = json.loads(line)
                        t = dt.datetime.fromisoformat(str(r["t"])[:19])
                    except Exception:
                        continue
                    if not (since <= t < until):
                        continue
                    v = r.get("bpm") if r.get("type") == "hr" else (r.get("hr") if r.get("type") == "hr_ibi" and r.get("status") == 1 else None)
                    if v:
                        per.setdefault(t.replace(second=0, microsecond=0), []).append(v)
        d += dt.timedelta(days=1)
    return [statistics.median(per[k]) for k in sorted(per)]


def resting_hr(since: dt.datetime, until: dt.datetime) -> float | None:
    """夜裡的靜息心率＝連續 10 分鐘心率中位數裡最低的那段（至少要 30 分鐘心率資料）。"""
    m = _hr_minutes(since, until)
    if len(m) < 30:
        return None
    return min(statistics.median(m[i:i + 10]) for i in range(0, len(m) - 9))


def night_rhr(spans: list[tuple[dt.datetime, dt.datetime]]) -> float | None:
    """那一晚每一段各算一次靜息心率，取最低的。每一段都不夠 30 分鐘資料就是沒量到。"""
    got = [v for a, b in spans if (v := resting_hr(a, b))]
    return min(got) if got else None


def _clamp(x: float) -> float:
    return max(-1.0, min(1.0, x))


def body_battery(day: str) -> dict:
    """那天醒來時的身體電量 0～100，只跟自己比：
         電量 = 50 + 20×睡眠分 + 20×HRV分 + 10×靜息心率分（四捨五入、夾在 0～100）
         睡眠分   = clamp((睡著小時 − 7) ÷ 2)                     7 小時＝0，9 小時＝+1，5 小時＝−1
         HRV分    = clamp((夜裡 HRV ÷ 基準 − 1) ÷ 0.25)           比平常高 25%＝+1
         靜息心率分 = clamp((前幾晚靜息心率中位 − 今晚) ÷ 5)       比平常低 5 下＝+1（越低越有休息到）
       三項至少要看得到兩項才給數字，看不到的那項算 0，並在理由裡講明少了哪一項。
       只靠一項也算得出分數，看起來一樣完整，卻沒有第二個證據可以對照。
       HRV 的基準只拿跟這一晚同一段的（見檔頭）。心跳間隔剛換過尺、新的基準還沒成形的那幾晚，
       HRV 項算 0、不算「看得到」，理由寫還在重新認識。"""
    ses, usual = sleep_sessions(day), usual_night()
    spans = night_spans(day, ses, usual)
    parts, why, seen = {}, [], 0
    if ses:
        hrs = sum(x["asleep_seconds"] for x in ses) / 3600
        parts["睡眠"] = _clamp((hrs - 7) / 2); seen += 1
        why.append(f"三星記到睡 {hrs:.1f} 小時")
    else:
        parts["睡眠"] = 0.0
        why.append("三星沒記到昨晚的睡眠" + (f"，夜裡照你填的 {usual[0]:%H:%M}～{usual[1]:%H:%M} 看" if usual else ""))
    if not spans:
        why.append("還不知道你平常幾點睡，夜裡的 HRV 和靜息心率先不算（可以填在 config/brain.local.json 的「作息」）")
        return {"ok": False, "day": day, "parts": {**parts, "HRV": 0.0, "靜息心率": 0.0}, "why": why,
                "line": "🔋 身體電量：看不到（" + "、".join(why) + "）"}
    from ibi_windows import EraCutsUnreadable
    try:
        nw = _same_era([w for a, b in spans for w in _windows(a, b)])      # 這一晚剛好跨過切點 → 只看後半
        rough = [w for a, b in spans for w in coarse_windows(a, b)] if len(nw) < NOW_MIN_WIN else []
        base = baseline(dt.datetime.fromisoformat(day), nw[-1]["raw"], ref=nw[-1]["t"]) if len(nw) >= NOW_MIN_WIN else None
    except EraCutsUnreadable:
        nw, rough, base = [], [], {"ok": False, "讀不到": True}
    if base and base["ok"]:
        cur = statistics.median(w["rmssd"] for w in nw)
        r = cur / base["median"]
        parts["HRV"] = _clamp((r - 1) / 0.25); seen += 1
        why.append(f"夜裡 HRV 比平常{'高' if r >= 1 else '低'} {abs(round((r - 1) * 100))}%")
    elif base and base.get("重新認識"):
        # 不加分也不扣分，而且不算「看得到」的一項：拿換尺以前的基準比，這一項會被加滿
        parts["HRV"] = 0.0; why.append("HRV 還在重新認識（錶的心跳間隔換過一把尺，先不跟以前比）")
    elif base and base.get("讀不到"):
        parts["HRV"] = 0.0; why.append("HRV 先不比（設定檔裡「換尺的時刻」讀不到）")
    elif base:
        parts["HRV"] = 0.0; why.append("HRV 基準還在累積")
    elif rough and len(nw) + len(rough) >= NOW_MIN_WIN:
        parts["HRV"] = 0.0; why.append("夜裡 HRV 算不準（錶給的心跳間隔刻度太粗，不採用）")
    else:
        parts["HRV"] = 0.0; why.append("夜裡 HRV 沒量到")
    rhr = night_rhr(spans)
    prev = []
    for i in range(1, 8):
        d = (dt.date.fromisoformat(day) - dt.timedelta(days=i)).isoformat()
        v = night_rhr(night_spans(d, sleep_sessions(d), usual))
        if v:
            prev.append(v)
    if rhr and len(prev) >= 2:
        base_rhr = statistics.median(prev)
        parts["靜息心率"] = _clamp((base_rhr - rhr) / 5); seen += 1
        diff = round(rhr - base_rhr)
        why.append(f"靜息心率 {rhr:.0f}（平常 {base_rhr:.0f}，{'高' if diff > 0 else '低'} {abs(diff)}）" if diff else f"靜息心率 {rhr:.0f}，跟平常一樣")
    else:
        parts["靜息心率"] = 0.0; why.append("靜息心率沒量到" if not rhr else "靜息心率還沒有前幾晚可比")
    if seen < 2:
        return {"ok": False, "day": day, "parts": parts, "why": why,
                "line": "🔋 身體電量：看不到（" + "、".join(why) + "）"}
    score = round(max(0, min(100, 50 + 20 * parts["睡眠"] + 20 * parts["HRV"] + 10 * parts["靜息心率"])))
    word = "滿滿" if score >= 75 else "還可以" if score >= 50 else "有點低" if score >= 30 else "很低"
    return {"ok": True, "day": day, "score": score, "parts": {k: round(v, 2) for k, v in parts.items()}, "why": why,
            "line": f"🔋 身體電量 {score}（{word}）：" + "、".join(why)}


if __name__ == "__main__":
    utf8_output.on()
    a = sys.argv[1:] or ["tired"]
    if a[0] == "tired":
        print(tired()["line"])
    elif a[0] == "battery":
        d = a[1] if len(a) > 1 else dt.date.today().isoformat()
        print(json.dumps(body_battery(d), ensure_ascii=False, default=str))
