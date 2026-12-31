"""身體狀態的算式和「夜裡是哪一段」：HRV 窗、心率、睡眠全部是編的整數，不是誰量到的；不讀真紀錄、不寫專案資料夾。

跑法：python -X utf8 test_身體狀態.py"""
import datetime as dt
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ibi_windows
import watch_brain
import 身體狀態 as b

ibi_windows.IBI_ERA_CUTS = ()      # 這一支測的是沒換過尺的情況，不去讀這台電腦自己的設定檔；換過尺的在 test_ibi_eras.py

ok = fail = 0


def check(name, cond, info=""):
    global ok, fail
    ok += bool(cond); fail += not cond
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"  {info}"))


NOW = dt.datetime(2026, 1, 8, 20, 0)
DAYS = {}   # day → [窗]


def win(day, hh, mm, v, raw=True):
    DAYS.setdefault(day, []).append({"t": dt.datetime.fromisoformat(f"{day}T{hh:02d}:{mm:02d}"), "rmssd": v, "raw": raw, "conf": 0.9})


REAL_SLEEP, REAL_USUAL = b.sleep_sessions, b.usual_night      # 後半段要測真的讀檔，先留著
b.day_windows = lambda day: DAYS.get(day, [])


def reset():
    DAYS.clear()


def base_days(n_days=4, per=10, v=30.0, raw=True):
    for i in range(1, n_days + 1):
        d = (NOW.date() - dt.timedelta(days=i)).isoformat()
        for k in range(per):
            win(d, 10, k * 5 % 60, v + (k % 3) - 1, raw)


# ── 基準 ──
reset(); base_days(1, 40)
r = b.baseline(NOW, True)
check("只有 1 天 → 基準還在累積（要 ≥2 天）", not r["ok"] and "累積" in r["why"], r)
reset(); base_days(2, 10)
r = b.baseline(NOW, True)
check("2 天但只有 20 窗 → 不夠（要 ≥30）", not r["ok"], r)
reset(); base_days(4, 10)
check("4 天 40 窗 → 基準 OK、中位 ≈30", b.baseline(NOW, True)["ok"] and abs(b.baseline(NOW, True)["median"] - 30) < 1.1)
reset(); base_days(4, 10, v=60.0, raw=False); base_days(1, 5, v=30.0, raw=True)
r = b.baseline(NOW, True)
check("★ 舊錶（60 ms）不混進新錶的基準", not r["ok"] or r["median"] < 40, r)

# ── 累不累 ──
reset(); base_days(4, 10)
for m in range(0, 30, 5):
    win(NOW.date().isoformat(), 18, m, 21.0)
r = b.tired(NOW)
check("★ 比基準低 30% → 累（可信度高：6 窗、4 天）", r["level"] == "累" and r["conf"] == "高" and "低 30%" in r["line"], r)
check("  說法標明「跟自己比，不是醫療判斷」", "跟自己比，不是醫療判斷" in r["line"], r["line"])
reset(); base_days(4, 10)
for m in range(0, 15, 5):
    win(NOW.date().isoformat(), 18, m, 30.75)
r = b.tired(NOW)
check("跟基準差不多 → 普通（3 窗 → 可信度中）", r["level"] == "普通" and r["conf"] == "中", r)
reset(); base_days(4, 10)
for m in range(0, 15, 5):
    win(NOW.date().isoformat(), 18, m, 37.5)
check("比基準高 25% → 不錯", b.tired(NOW)["level"] == "不錯")
reset(); base_days(4, 10)
win(NOW.date().isoformat(), 18, 0, 15.0)
r = b.tired(NOW)
check("★ 最近只有 1 個窗 → 看不到（不准猜）", r["level"] is None and "看不到" in r["line"], r)
reset(); base_days(1, 40)
for m in range(0, 15, 5):
    win(NOW.date().isoformat(), 18, m, 21.0)
r = b.tired(NOW)
check("基準不夠 → 有數字但不判累不累", r["level"] is None and "先不判斷" in r["line"], r)
reset(); base_days(4, 10)
DAYS[(NOW.date() - dt.timedelta(days=1)).isoformat()] *= 20   # 一天佔八成以上
for m in range(0, 30, 5):
    win(NOW.date().isoformat(), 18, m, 21.0)
check("基準偏在某一天 → 可信度降一級", b.tired(NOW)["conf"] == "中")

# ── 身體電量公式 ──
SES, RHR = {}, {}
b.sleep_sessions = lambda day: SES.get(day, [])
b.usual_night = lambda: None
b.resting_hr = lambda a, c: RHR.get(a.date().isoformat())


def sess(day, hours, at=1):
    """day 的 at 點睡下去、睡 hours 小時。"""
    d0 = dt.datetime.fromisoformat(day) + dt.timedelta(hours=at)
    SES.setdefault(day, []).append({"start": d0, "end": d0 + dt.timedelta(hours=hours), "asleep_seconds": int(hours * 3600)})


def before(day, i):
    return (dt.date.fromisoformat(day) - dt.timedelta(days=i)).isoformat()


D = "2026-01-08"
reset(); base_days(4, 10)
for k in range(6):
    win(D, 3, k * 5, 30.0)     # 夜裡 HRV＝基準
sess(D, 7)
RHR.update({D: 70})
for i in range(1, 4):
    sess(before(D, i), 7); RHR[before(D, i)] = 70
r = b.body_battery(D)
check("★ 睡 7 小時、HRV＝平常、靜息心率＝平常 → 50", r["ok"] and r["score"] == 50, r)
SES.pop(D); sess(D, 9); RHR[D] = 65
DAYS[D] = []
for k in range(6):
    win(D, 3, k * 5, 37.5)     # 高 25%
r = b.body_battery(D)
check("★ 睡 9 小時、HRV 高 25%、靜息心率低 5 → 100", r["ok"] and r["score"] == 100, r)
SES.pop(D); sess(D, 5); RHR[D] = 75
DAYS[D] = []
for k in range(6):
    win(D, 3, k * 5, 22.5)     # 低 25%
r = b.body_battery(D)
check("睡 5 小時、HRV 低 25%、靜息心率高 5 → 0", r["ok"] and r["score"] == 0, r)
check("  理由句講出每一項", all(w in r["line"] for w in ("睡 5.0 小時", "HRV 比平常低 25%", "靜息心率 75")), r["line"])
SES.pop(D); DAYS[D] = []; RHR.pop(D)
r = b.body_battery(D)
check("★ 三項都看不到 → 不給數字、說看不到", not r["ok"] and "看不到" in r["line"] and "score" not in r, r)
sess(D, 6)
r = b.body_battery(D)
check("只看得到睡眠一項 → 還是不給數字（要 ≥2 項）", not r["ok"], r)
RHR[D] = 68
r = b.body_battery(D)
check("睡眠＋靜息心率兩項 → 給數字，HRV 那項說沒量到", r["ok"] and "夜裡 HRV 沒量到" in r["line"], r)
check("分數夾在 0～100", 0 <= r["score"] <= 100, r)

# ── 夜裡是哪一段：不准自己編一個時段 ──
SES.clear(); reset(); base_days(4, 10)
RHR.update({D: 65, **{before(D, i): 70 for i in range(8)}})
for hh in range(24):
    win(D, hh, 0, 39.0)        # 整天每個小時都有資料：只要程式偷塞一個時段，就一定算得出分數
r = b.body_battery(D)
check("★ 沒有睡眠紀錄、也沒填平常幾點睡 → 不給數字、明講還不知道", not r["ok"] and "還不知道你平常幾點睡" in r["line"] and "score" not in r, r)
check("  夜裡那兩項都是 0，沒有偷偷算", r["parts"]["HRV"] == 0 and r["parts"]["靜息心率"] == 0, r)

T = dt.time
check("設定 23:00～07:00 → 從前一天晚上算起", b.night_spans(D, [], (T(23), T(7))) == [(dt.datetime(2026, 1, 7, 23), dt.datetime(2026, 1, 8, 7))])
check("設定 00:30～08:00 → 同一天", b.night_spans(D, [], (T(0, 30), T(8))) == [(dt.datetime(2026, 1, 8, 0, 30), dt.datetime(2026, 1, 8, 8))])
b.usual_night = lambda: (T(23), T(7))
r = b.body_battery(D)
check("★ 填了平常時段 → 用它找夜裡的資料，而且講明是照設定看的", r["ok"] and "夜裡照你填的 23:00～07:00 看" in r["line"], r)
sess(D, 8)
r = b.body_battery(D)
check("有睡眠紀錄就照紀錄，不看設定", "照你填的" not in r["line"] and "睡 8.0 小時" in r["line"], r["line"])

SES.clear(); DAYS.pop(D); b.usual_night = lambda: None
sess(D, 6); sess(D, 1, at=14)                 # 夜裡睡 6 小時，下午又補眠 1 小時
for k in range(6):
    win(D, 3, k * 5, 30.0); win(D, 10, k * 5, 135.0)      # 早上醒著時的 HRV 高得離譜
r = b.body_battery(D)
check("★ 睡兩段：中間醒著那幾小時的資料不算夜裡的", r["parts"]["HRV"] == 0 and "睡 7.0 小時" in r["line"], r)

# ── 設定檔怎麼讀 ──
b.usual_night = REAL_USUAL
OLD_CONFIG = watch_brain.CONFIG_DIR
with tempfile.TemporaryDirectory() as tmp:
    watch_brain.CONFIG_DIR = Path(tmp)
    check("沒有設定檔 → 還不知道", b.usual_night() is None)
    for bed, up, want in (("23:30", "07:00", (T(23, 30), T(7))), ("23:30", "", None), ("晚上十一點", "07:00", None),
                          ("23:30", "23:30", None), (None, None, None), (25, 7, None)):
        (Path(tmp) / "brain.local.json").write_text(json.dumps({"作息": {"平常幾點睡": bed, "平常幾點起": up}}), encoding="utf-8")
        check(f"設定寫 {bed!r}～{up!r} → {'照用' if want else '還不知道'}", b.usual_night() == want, b.usual_night())
watch_brain.CONFIG_DIR = OLD_CONFIG

# ── 真的從手機端給的兩份檔讀睡眠 ──
b.sleep_sessions = REAL_SLEEP
OLD_FILES = b.SNAPSHOT, b.SERIES


def local(day, hh, mm=0, ss=0):
    return (dt.datetime.fromisoformat(day) + dt.timedelta(hours=hh, minutes=mm, seconds=ss)).astimezone()


def snap(*sessions):
    b.SNAPSHOT.write_text(json.dumps({"ok": True, "sessions": [
        {"start": a.isoformat() + tail, "end": z.isoformat() + tail, "asleep_seconds": s} for a, z, s, tail in sessions]}), encoding="utf-8")


def series(*sessions):
    utc = lambda t: t.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    b.SERIES.write_text("\n".join(json.dumps({"session_end_time": utc(z), "duration_seconds": int((z - a).total_seconds()),
                                              "stages": [{"stage": "1", "duration_seconds": awake}, {"stage": "4", "duration_seconds": 60}]})
                                  for a, z, awake in sessions) + "\n這一行寫壞了\n", encoding="utf-8")


with tempfile.TemporaryDirectory() as tmp:
    b.SNAPSHOT, b.SERIES = Path(tmp) / "睡眠.json", Path(tmp) / "sleep.jsonl"
    check("兩份檔都沒有 → 空的，不炸", b.sleep_sessions(D) == [])
    a, z = local(before(D, 1), 23, 30), local(D, 7)
    snap((a, z, 7 * 3600, ""))
    got = b.sleep_sessions(D)
    check("★ 讀得到手機 App 存下來的睡眠", [x["asleep_seconds"] for x in got] == [7 * 3600], got)
    check("  跨午夜的一覺算在醒來那天", b.sleep_sessions(before(D, 1)) == [] and got[0]["start"] == dt.datetime(2026, 1, 7, 23, 30), got)
    series((a, local(D, 7, 0, 40), 1800))
    got = b.sleep_sessions(D)
    check("★ 同一覺兩個來源各給一次、結束差 40 秒 → 只算一次", len(got) == 1 and got[0]["asleep_seconds"] == 7 * 3600 + 40, got)
    snap((a, z, 7 * 3600, "[UTC]"))
    check("舊版手機 App 尾巴多黏的 [時區名] 也讀得懂", len(b._from_snapshot(b.SNAPSHOT)) == 1, b._from_snapshot(b.SNAPSHOT))
    b.SNAPSHOT.write_text("{寫到一半", encoding="utf-8")
    got = b.sleep_sessions(D)
    check("一份壞掉 → 另一份照用", len(got) == 1 and got[0]["asleep_seconds"] == 7 * 3600 + 40, got)
    series((a, z, 0), (local(D, 13), local(D, 14), 0))
    check("沒重疊的兩段（一覺＋補眠）都留著", len(b.sleep_sessions(D)) == 2, b.sleep_sessions(D))
b.SNAPSHOT, b.SERIES = OLD_FILES

print(f"\n{ok} PASS / {fail} FAIL")
sys.exit(1 if fail else 0)
