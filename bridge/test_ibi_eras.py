# -*- coding: utf-8 -*-
"""心跳間隔「換過一把尺」之後，HRV 只能跟同一段的自己比；刻度太粗的窗不採用。

這裡的日期、時刻、HRV、心率全部是編的，不是誰量到的。切點也是編的：真的切點每支錶不一樣，要自己填在設定檔。
離線：合成紀錄寫進暫存資料夾，走 ibi_windows → hrv → 身體狀態 正式那條路。不讀真紀錄、不寫專案資料夾。
跑：python -X utf8 test_ibi_eras.py"""
import datetime as dt
import json
import random
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ibi_windows as iw
import 身體狀態 as b

D = dt.datetime.fromisoformat
T0 = int(D("2026-01-05T09:00:00").timestamp() * 1000)      # 合成資料從這一刻開始（這台電腦的時間）
BEFORE_DATA = "2026-01-05T08:00:00"                         # 切點在資料之前 → 這批資料全部是「換尺以後」
AFTER_DATA = "2026-02-01T00:00:00"                          # 切點在資料之後 → 這批資料全部是「換尺以前」


def beats(n, mean_ms=800, spread=18.0, seed=1):
    """一串編出來的心跳間隔（毫秒），在 mean_ms 上下小幅晃動。"""
    rnd = random.Random(seed)
    x = [float(mean_ms)]
    for _ in range(n - 1):
        x.append(x[-1] + rnd.gauss(0, spread) + (mean_ms - x[-1]) * 0.05)
    return x


def records(ms, k=1.0, grid=1, still=1.0, t0=T0):
    """包成新格式的 15 秒一包。k＝單位比值（1.31 是換尺以前、1.0 是以後）；grid＝刻度，錶給的數字只落在它的倍數上。"""
    recs, t, i = [], t0, 0
    while i < len(ms):
        start, raw, acc = t, [], 0.0
        while i < len(ms) and acc < 15000:
            raw.append(max(grid, round(ms[i] * k / grid) * grid)); acc += ms[i]; i += 1
        secs = int(acc // 1000) + 1
        hr = round(60000 / (acc / len(raw)))
        recs.append({"t": "x", "type": "hr_ibi", "on_body": "on", "status": 1, "hr": hr, "hrs": [hr] * secs,
                     "sensor_t": start, "seg": [[start + s * 1000, 0] for s in range(secs)],
                     "ibi_raw": raw, "ibi_st": [0] * len(raw), "ibi": raw})
        t = start + secs * 1000
    return recs + [{"type": "motion", "sensor_t": t0 + m, "still_ratio": still} for m in range(0, t - t0, 60_000)]


def day_file(folder: Path, rows) -> Path:
    p = folder / "2026-01-05.jsonl"
    p.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
    return p


def cuts(*when):
    """這一條測試裡，切點就是這幾個（不去讀設定檔）。"""
    return patch.object(iw, "IBI_ERA_CUTS", tuple(when), create=True)


class WhichEraTest(unittest.TestCase):
    def test_no_cut_means_one_era(self):
        with cuts():
            self.assertEqual(iw.era_of(D("2026-01-05T09:00")), 0)
            self.assertEqual(iw.era_span(D("2026-01-05T09:00")), (None, None))

    def test_each_cut_starts_a_new_era(self):
        with cuts("2026-03-02T05:00:00", "2026-01-05T04:30:00"):        # 故意倒著寫：順序由程式排
            self.assertEqual([iw.era_of(D(t)) for t in ("2026-01-05T04:29:59", "2026-01-05T04:30:00", "2026-03-02T05:00:00")], [0, 1, 2])
            self.assertEqual(iw.era_span(D("2026-01-01T00:00")), (None, D("2026-01-05T04:30:00")))
            self.assertEqual(iw.era_span(D("2026-02-01T00:00")), (D("2026-01-05T04:30:00"), D("2026-03-02T05:00:00")))
            self.assertEqual(iw.era_span(D("2026-04-01T00:00")), (D("2026-03-02T05:00:00"), None))


class CutsComeFromTheSettingsFileTest(unittest.TestCase):
    """切點是設定值，預設是空的。讀不到設定檔的那一下不能當成「沒有切點」：那等於安靜地把兩把尺混在一起比。"""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.file = Path(tmp.name) / "brain.local.json"
        for p in (patch.object(iw, "SETTINGS_FILE", self.file, create=True), patch.object(iw, "IBI_ERA_CUTS", None, create=True)):
            p.start(); self.addCleanup(p.stop)

    def write(self, when):
        self.file.write_text(json.dumps({"心跳間隔": {"_說明": "這一格不讀", "換尺的時刻": when}}, ensure_ascii=False), encoding="utf-8")

    def test_no_settings_file_means_no_cuts(self):
        self.assertEqual(iw.era_cuts(), ())

    def test_the_shipped_example_has_no_cuts(self):
        example = json.loads((Path(iw.__file__).resolve().parent.parent / "config" / "brain.example.json").read_text(encoding="utf-8"))
        self.assertEqual(example["心跳間隔"]["換尺的時刻"], [], "範例裡不能放任何人的真切點")

    def test_cuts_are_read_and_sorted(self):
        self.write(["2026-03-02T05:00", "2026-01-05T04:30:00", "2026-01-20"])
        self.assertEqual(iw.era_cuts(), (D("2026-01-05T04:30:00"), D("2026-01-20T00:00:00"), D("2026-03-02T05:00:00")))

    def test_a_cut_with_a_time_zone_becomes_this_computers_time(self):
        self.write(["2026-01-05T04:30:00+00:00"])
        self.assertEqual(iw.era_cuts(), (D("2026-01-05T04:30:00+00:00").astimezone().replace(tzinfo=None),))

    def test_a_cut_nobody_can_read_is_an_error_not_an_empty_list(self):
        for bad in (["一月五號凌晨"], "2026-01-05T04:30", [20260105]):
            with self.subTest(bad=bad):
                self.write(bad)
                with self.assertRaises(iw.EraCutsUnreadable) as e:
                    iw.era_cuts()
                self.assertIn("2026-01-05T04:30", str(e.exception), "要告訴人正確的寫法")

    def test_an_unreadable_file_is_an_error_not_an_empty_list(self):
        self.file.write_text("{寫到一半", encoding="utf-8")
        with self.assertRaises(iw.EraCutsUnreadable):
            iw.era_cuts()

    def test_once_read_a_later_failure_keeps_the_last_good_cuts(self):
        self.write(["2026-01-05T04:30:00"])
        self.assertEqual(iw.era_cuts(), (D("2026-01-05T04:30:00"),))
        self.file.write_text("{" + "x" * 300, encoding="utf-8")        # 壞掉的檔，而且大小跟原本不一樣：一定會重讀
        self.assertEqual(iw.era_cuts(), (D("2026-01-05T04:30:00"),), "別的程式正在存檔的那一下，照上次讀到的")


class GridStepTest(unittest.TestCase):
    def test_step_is_found_even_with_a_stray_beat(self):
        """最大公因數的寫法，一拍例外就會被打回 1。這裡容許一成以內的例外。"""
        on_grid = [800 + 16 * i for i in range(-5, 6)]
        self.assertEqual(iw.grid_step(on_grid), 16)
        self.assertEqual(iw.grid_step(on_grid + [801]), 16)

    def test_fine_data_is_step_one(self):
        self.assertEqual(iw.grid_step([801, 803, 810, 812, 799, 805, 806, 811]), 1)

    def test_too_few_beats_is_unknown(self):
        self.assertEqual(iw.grid_step([800, 816, 832]), 0)


class CoarseWindowsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.ms = beats(1700)           # 約 22 分鐘 → 4 個 5 分鐘窗

    def windows(self, **kw):
        return iw.windows_from_file(day_file(self.dir, records(self.ms, **kw)), trusted_only=False)

    def test_every_window_carries_its_step(self):
        with cuts(BEFORE_DATA):
            ws = self.windows(grid=4)
        self.assertTrue(ws)
        self.assertEqual({w.step for w in ws}, {4})
        self.assertTrue(all(w.trusted and not w.coarse for w in ws))

    def test_step_16_is_still_used(self):
        """門檻是 32。16 那一級只把數字墊高幾個百分點，擋掉的話新基準會長不出來（理由在 COARSE_STEP 的說明）。"""
        with cuts(BEFORE_DATA):
            ws = self.windows(grid=16)
        self.assertTrue(ws and all(w.step == 16 and w.trusted for w in ws), [(w.step, w.trusted) for w in ws])

    def test_step_32_after_the_cut_is_not_used(self):
        with cuts(BEFORE_DATA):
            ws = self.windows(grid=32)
            self.assertEqual(iw.windows_from_file(day_file(self.dir, records(self.ms, grid=32))), [], "預設只回可信的")
        self.assertTrue(ws)
        self.assertTrue(all(w.step == 32 and w.coarse and not w.trusted for w in ws), [(w.step, w.coarse, w.trusted) for w in ws])
        self.assertTrue(all(w.confidence >= iw.TRUST_MIN for w in ws), "夠靜、夠乾淨，只是刻度太粗：兩件事要分得開")

    def test_windows_before_the_first_cut_are_left_alone(self):
        """換尺以前的資料是另一套單位，舊基準本來就建在粗細混著的窗上。回頭套門檻，以前算過的每一個數字都會變。"""
        with cuts(AFTER_DATA):
            ws = self.windows(grid=32, k=1.31)
        self.assertTrue(ws and all(w.step == 32 and w.trusted and not w.coarse for w in ws), [(w.step, w.trusted) for w in ws])

    def test_with_no_cut_configured_nothing_changes(self):
        with cuts():
            ws = self.windows(grid=32)
        self.assertTrue(ws and all(w.step == 32 and w.trusted and not w.coarse for w in ws), [(w.step, w.trusted) for w in ws])

    def test_old_format_has_no_step(self):
        rows, t = [], T0
        for i in range(0, len(self.ms), 20):
            chunk = [round(x) for x in self.ms[i:i + 20]]
            rows.append({"type": "hr_ibi", "on_body": "on", "status": 1, "hr": 75, "sensor_t": t, "ibi": chunk})
            t += sum(chunk)
        with cuts(BEFORE_DATA):
            ws = iw.windows_from_file(day_file(self.dir, rows), trusted_only=False)
        self.assertTrue(ws and all(w.step == 0 and not w.coarse and w.trusted for w in ws))


# ── 身體狀態：基準只跟同一段比 ─────────────────────────────────────
NOW = D("2026-01-08T20:00:00")


class Days:
    """一天一天的假 HRV 窗，換掉 身體狀態.day_windows。"""

    def __init__(self):
        self.good, self.rough = {}, {}

    def win(self, day, hh, mm, v):
        self.good.setdefault(day, []).append({"t": D(f"{day}T{hh:02d}:{mm:02d}"), "rmssd": v, "raw": True, "conf": 0.9, "step": 4})

    def many(self, days, v, per=10, hh=10):
        for day in days:
            for k in range(per):
                self.win(day, hh, k * 5, v + (k % 3) - 1)

    def coarse(self, day, hh, mm, step=32):
        self.rough.setdefault(day, []).append({"t": D(f"{day}T{hh:02d}:{mm:02d}"), "step": step})


class BaselineEraTest(unittest.TestCase):
    def setUp(self):
        self.d = Days()
        for p in (patch.object(b, "day_windows", lambda day: self.d.good.get(day, [])),
                  patch.object(b, "day_coarse", lambda day: self.d.rough.get(day, []), create=True)):
            p.start(); self.addCleanup(p.stop)

    OLD = ("2026-01-04", "2026-01-05", "2026-01-06", "2026-01-07")

    def test_right_after_the_cut_it_does_not_judge(self):
        """還沒修的時候：拿換尺以前的基準（20）去比換尺以後的數字（30），會說「高 50% → 不錯」。那是尺換了，不是人變好。"""
        self.d.many(self.OLD, 20.0)
        for m in range(0, 30, 5):
            self.d.win("2026-01-08", 18, m, 30.0)
        with cuts("2026-01-08T04:30:00"):
            r = b.tired(NOW)
        self.assertIsNone(r["level"], r)
        self.assertTrue(r.get("重新認識"), r)
        self.assertIn("重新認識", r["line"])
        self.assertIn("30.0", r["line"], "量到的數字照給")
        self.assertIn("0 個可信靜止窗", r["line"], "講得出新的基準累積到哪")
        self.assertNotIn("不錯", r["line"])
        self.assertNotIn("2026", r["line"], "給 AI 讀的句子不帶日期")

    def test_without_the_cut_the_same_data_is_called_good(self):
        """對照組：同一批資料，沒填切點就照舊混著比。這條在，才知道上一條是切點在起作用。"""
        self.d.many(self.OLD, 20.0)
        for m in range(0, 30, 5):
            self.d.win("2026-01-08", 18, m, 30.0)
        with cuts():
            r = b.tired(NOW)
        self.assertEqual((r["level"], r["pct"]), ("不錯", 50), r)

    def test_once_the_new_era_has_enough_it_compares_with_the_new_era_only(self):
        self.d.many(self.OLD, 20.0)
        self.d.many(("2026-01-08", "2026-01-09", "2026-01-10", "2026-01-11"), 30.0)
        for m in range(0, 30, 5):
            self.d.win("2026-01-12", 18, m, 30.75)
        with cuts("2026-01-08T04:30:00"):
            r = b.tired(D("2026-01-12T20:00:00"))
        self.assertEqual(r["level"], "普通", r)
        self.assertEqual(r["base"], 30.0, "基準只有換尺以後那四天，沒有混進以前的 20")

    def test_a_day_before_the_cut_is_still_compared_with_its_own_era(self):
        """回頭算換尺以前的某一天：基準也只拿換尺以前的。"""
        self.d.many(self.OLD, 20.0)
        self.d.many(("2026-01-09", "2026-01-10"), 30.0)
        with cuts("2026-01-08T04:30:00"):
            base = b.baseline(D("2026-01-12T00:00:00"), True, ref=D("2026-01-07T23:00:00"))
        self.assertTrue(base["ok"], base)
        self.assertEqual(base["median"], 20.0)

    def test_recent_hours_across_the_cut_use_the_later_half_only(self):
        self.d.many(self.OLD, 20.0)
        for m in range(0, 15, 5):
            self.d.win("2026-01-08", 15, m, 20.0)      # 換尺以前
            self.d.win("2026-01-08", 18, m, 30.0)      # 換尺以後
        with cuts("2026-01-08T16:00:00"):
            r = b.tired(NOW)
        self.assertIsNone(r["level"], r)
        self.assertEqual(r["rmssd"], 30.0, "兩把尺量的不能放在一起取中位")

    def test_coarse_windows_are_reported_as_the_watch_not_the_wearer(self):
        self.d.many(self.OLD, 20.0)
        self.d.win("2026-01-08", 18, 0, 30.0)
        for m in (5, 10, 15):
            self.d.coarse("2026-01-08", 18, m)
        with cuts("2026-01-08T04:30:00"):
            r = b.tired(NOW)
        self.assertIsNone(r["level"], r)
        self.assertTrue(r.get("coarse"), r)
        self.assertIn("算不準", r["line"])
        self.assertIn("32 毫秒", r["line"])
        self.assertIn("3 個窗", r["line"])
        self.assertNotIn("錶要戴著", r["line"], "窗其實有，不要叫人把錶戴好")

    def test_truly_nothing_is_still_said_as_nothing(self):
        with cuts("2026-01-08T04:30:00"):
            r = b.tired(NOW)
        self.assertIn("看不到", r["line"])
        self.assertFalse(r.get("coarse"))

    def test_battery_does_not_add_points_for_a_new_ruler(self):
        """還沒修的時候：換尺後第一晚的 HRV 項被加滿（+20 分）。"""
        day = "2026-01-08"
        self.d.many(self.OLD, 20.0)
        for k in range(6):
            self.d.win(day, 3, k * 5, 30.0)
        night = {"start": D(f"{day}T01:00"), "end": D(f"{day}T08:00"), "asleep_seconds": 7 * 3600}
        with cuts("2026-01-08T01:30:00"), patch.object(b, "sleep_sessions", lambda d: [dict(night)] if d == day else []), \
                patch.object(b, "usual_night", lambda: (dt.time(1), dt.time(8))), patch.object(b, "resting_hr", lambda a, c: 60):
            r = b.body_battery(day)
        self.assertEqual(r["parts"]["HRV"], 0, r)
        self.assertEqual(r["score"], 50, r)
        self.assertIn("HRV 還在重新認識", r["line"])
        self.assertNotIn("HRV 比平常高", r["line"])

    def test_battery_says_coarse_instead_of_not_measured(self):
        day = "2026-01-08"
        self.d.many(self.OLD, 20.0)
        for k in range(6):
            self.d.coarse(day, 3, k * 5)
        night = {"start": D(f"{day}T01:00"), "end": D(f"{day}T08:00"), "asleep_seconds": 7 * 3600}
        with cuts("2026-01-07T23:00:00"), patch.object(b, "sleep_sessions", lambda d: [dict(night)] if d == day else []), \
                patch.object(b, "usual_night", lambda: (dt.time(1), dt.time(8))), patch.object(b, "resting_hr", lambda a, c: 60):
            r = b.body_battery(day)
        self.assertEqual(r["parts"]["HRV"], 0, r)
        self.assertIn("夜裡 HRV 算不準", r["line"])
        self.assertNotIn("沒量到", r["line"])

    def test_unreadable_settings_means_no_judgement(self):
        self.d.many(self.OLD, 20.0)
        for m in range(0, 30, 5):
            self.d.win("2026-01-08", 18, m, 30.0)
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "brain.local.json"
            bad.write_text("{寫到一半", encoding="utf-8")
            with patch.object(iw, "SETTINGS_FILE", bad, create=True), patch.object(iw, "IBI_ERA_CUTS", None, create=True):
                r = b.tired(NOW)
        self.assertIsNone(r["level"], r)
        self.assertIn("讀不到", r["line"])


class RealPathTest(unittest.TestCase):
    """不換掉任何函式：合成的原始檔 → 切窗 → 算 → 身體狀態 說的話。"""

    def test_coarse_file_ends_as_cannot_tell_right_now(self):
        with tempfile.TemporaryDirectory() as tmp:
            day_file(Path(tmp), records(beats(1700), grid=32))
            with patch.object(b, "WATCH", Path(tmp)), patch.dict(b._CACHE, clear=True), cuts(BEFORE_DATA):
                self.assertEqual(b.day_windows("2026-01-05"), [])
                rough = b.day_coarse("2026-01-05")
                r = b.tired(D("2026-01-05T09:40:00"))
        self.assertGreaterEqual(len(rough), 3, rough)
        self.assertTrue(all(w["step"] == 32 for w in rough))
        self.assertTrue(r.get("coarse"), r)

    def test_changing_the_cut_is_seen_without_restarting(self):
        """切點是後來才填的：同一個檔，填之前算過一次，填了之後要重算，不能拿快取裡的舊答案。"""
        with tempfile.TemporaryDirectory() as tmp:
            day_file(Path(tmp), records(beats(1700), grid=32))
            with patch.object(b, "WATCH", Path(tmp)), patch.dict(b._CACHE, clear=True):
                with cuts():
                    self.assertGreaterEqual(len(b.day_windows("2026-01-05")), 3)
                with cuts(BEFORE_DATA):
                    self.assertEqual(b.day_windows("2026-01-05"), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
