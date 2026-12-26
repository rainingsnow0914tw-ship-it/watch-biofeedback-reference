# -*- coding: utf-8 -*-
"""時間要換成「這台電腦的時區」，不能寫死某一個時區的時差。

寫死的時差在那一個時區怎麼跑都對，要換到別的時區才測得出來。這裡真的換到別的時區去跑：
環境變數 TZ 只在程式啟動時有效，所以每個時區各開一個新的程序。紐約那組順便看夏令時間。
資料全部是編的，放在暫存資料夾。跑：python -X utf8 test_local_timezone.py"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent

CHILD = r'''
import importlib, json, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1]); d = Path(sys.argv[2])
judge = importlib.import_module("睡眠偵測校準"); skin = importlib.import_module("睡眠體溫對照"); export = importlib.import_module("merge_samsung_export")
clock = lambda t: t.strftime("%m-%d %H:%M")
stage = lambda a, b: sorted(m for _, m in judge._睡著分鐘(judge._時間(a), judge._時間(b)))
skin.DATA = d
rows, *_ = skin.build(None)
night = stage("2026-11-01T05:30:00Z", "2026-11-01T06:30:00Z")     # 紐約這一晚兩點撥回一點
out = {
    "judge": [clock(judge._時間("2026-01-15T12:00:00Z")), clock(judge._時間("2026-07-15T12:00:00Z"))],
    "skin": [clock(skin._z("2026-01-15T12:00:00Z")), clock(skin._z("2026-07-15T12:00:00Z"))],
    "same_moment": skin._local("2026-07-15T08:00:00.000") == skin._z(sys.argv[3]),
    "back_night": [night[0], night[-1], len(night)],
    "rows": [[r["睡"], r["起"], r["皮膚_整晚中位"], r["睡前24h電腦分鐘"]] for r in rows],
    "heart": export.extract_heart_rate(d / "export"), "steps": export.extract_steps_daily(d / "export"),
}
sys.stdout.buffer.write(json.dumps(out, ensure_ascii=False).encode("utf-8"))
'''


def jsonl(path: Path, rows) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")


class LocalTimezoneTest(unittest.TestCase):
    def run_in(self, tz: str, utc_of_8am: str, night: list[str], days: list[str]) -> dict:
        """在 tz 這個時區裡跑。night 是一段睡眠的（UTC 開始, UTC 結束），days 是錶當地跨到的兩個日期。"""
        with tempfile.TemporaryDirectory() as t:
            d = Path(t)
            jsonl(d / "series" / "sleep.jsonl", [{"session_end_time": night[1], "stages": [
                {"stage": "4", "start_time": night[0], "end_time": night[1]}]}])
            # 錶寫的是當地的牆上時間：前一天 23:00 到當天 07:00，每五分鐘一筆，編的溫度
            clock = [(days[0], h, m) for h in (23,) for m in range(0, 60, 5)] + [(days[1], h, m) for h in range(7) for m in range(0, 60, 5)]
            for day in days:
                jsonl(d / "手錶橋接" / f"{day}.jsonl", [{"t": f"{x}T{h:02d}:{m:02d}:00.000", "type": "skin_temp", "skin": 33.5}
                                                       for x, h, m in clock if x == day])
            jsonl(d / "電腦活動" / f"{days[0]}.jsonl", [{"t": f"{days[0]}T22:{m:02d}:00", "active": True} for m in range(10)])
            (d / "export").mkdir()
            (d / "export" / "com.samsung.shealth.tracker.heart_rate.1.csv").write_text(
                "meta\ncom.samsung.health.heart_rate.start_time,com.samsung.health.heart_rate.heart_rate\n2026-01-05 23:30:00.000,100\n", encoding="utf-8")
            (d / "export" / "com.samsung.shealth.step_daily_trend.1.csv").write_text(
                "meta\nday_time,count\n2026-01-05 00:00:00.000,1234\n", encoding="utf-8")
            r = subprocess.run([sys.executable, "-X", "utf8", "-B", "-c", CHILD, str(HERE), str(d), utc_of_8am],
                               capture_output=True, timeout=60, env={**os.environ, "TZ": tz})
        self.assertEqual(r.returncode, 0, r.stderr.decode("utf-8", "replace"))
        return json.loads(r.stdout.decode("utf-8"))

    def check(self, got, winter, summer):
        self.assertEqual(got["judge"], [winter, summer])
        self.assertEqual(got["skin"], [winter, summer])
        self.assertTrue(got["same_moment"])
        # 三星匯出檔裡的時間本來就是 UTC，在哪裡跑都一樣；步數講的是哪一天，也不能跟著時區跑掉
        self.assertEqual(got["heart"], [{"bpm": 100, "time": "2026-01-05T23:30:00Z"}])
        self.assertEqual([(s["day"], s["count"]) for s in got["steps"]], [("2026-01-05", 1234)])

    def test_new_york_winter_and_summer(self):
        got = self.run_in("EST5EDT", "2026-07-15T12:00:00Z", ["2026-07-15T03:00:00Z", "2026-07-15T11:00:00Z"], ["2026-07-14", "2026-07-15"])
        self.check(got, "01-15 07:00", "07-15 08:00")
        # 睡 23:00、起 07:00，那一晚的皮膚溫度和睡前的電腦活動都要對得上，不能變成「沒有資料」
        self.assertEqual(got["rows"], [["07-14 23:00", "07-15 07:00", 33.5, 10]])
        # 撥回一小時的那一晚：01:30 睡到「第二次的 01:30」，經過的是 01:00～01:59，不會跑到兩點以後
        self.assertEqual(got["back_night"], ["01:00", "01:59", 60])

    def test_utc(self):
        got = self.run_in("UTC0", "2026-07-15T08:00:00Z", ["2026-07-14T23:00:00Z", "2026-07-15T07:00:00Z"], ["2026-07-14", "2026-07-15"])
        self.check(got, "01-15 12:00", "07-15 12:00")
        self.assertEqual(got["rows"], [["07-14 23:00", "07-15 07:00", 33.5, 10]])

    def test_tokyo(self):
        got = self.run_in("JST-9", "2026-07-14T23:00:00Z", ["2026-07-14T14:00:00Z", "2026-07-14T22:00:00Z"], ["2026-07-14", "2026-07-15"])
        self.check(got, "01-15 21:00", "07-15 21:00")
        self.assertEqual(got["rows"], [["07-14 23:00", "07-15 07:00", 33.5, 10]])


if __name__ == "__main__":
    unittest.main(verbosity=1)
