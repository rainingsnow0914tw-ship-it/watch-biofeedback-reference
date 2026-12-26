"""今日報告的第一行最多人看，不能說謊。資料全部是編的，寫在暫存資料夾。"""
import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import 今日報告 as report
import 摘要層
import 環境
import 身體狀態

DAY = "2026-01-05"


def session(start, end, asleep):
    return {"start": f"2026-01-{start}", "end": f"2026-01-{end}", "asleep_seconds": asleep * 3600}


class TodayReportTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.bio = self.root / "手錶橋接"
        self.bio.mkdir()
        t0 = datetime.fromisoformat(DAY)
        rows = [{"t": (t0 + timedelta(minutes=m)).isoformat(), "type": "hr", "bpm": 72, "status": 1, "on_body": "on"}
                for m in range(24 * 60)]
        (self.bio / f"{DAY}.jsonl").write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")
        for mod, name, value in ((report, "BIO", self.bio), (report, "SUM", self.root / "摘要"), (report, "VOICE", self.root / "語音筆記"),
                                 (report, "BUZZ", self.root / "震動史"), (report, "VERDICT", self.root / "判斷日誌.jsonl"),
                                 (摘要層, "BIO", self.bio), (摘要層, "OUT", self.root / "摘要"),
                                 (環境, "daily_floors", lambda *_, **__: {"line": "樓層：編的"}),
                                 (環境, "pressure_trend", lambda *_, **__: {"line": "氣壓：編的"}),
                                 (身體狀態, "body_battery", lambda *_: {"line": "身體電量：編的"})):
            p = patch.object(mod, name, value)
            p.start()
            self.addCleanup(p.stop)

    def phone_says(self, *sessions, days=2, asked=f"{DAY}T21:00:00"):
        f = self.root / "睡眠.json"
        f.write_text(json.dumps({"ok": True, "days": days, "sessions": sessions}), encoding="utf-8")
        at = datetime.fromisoformat(asked).timestamp()
        os.utime(f, (at, at))

    def text(self):
        return report.report(DAY)

    def test_never_set_up_sleep_is_not_a_read_failure(self):
        """沒開睡眠權限的人，檔案本來就沒有。那不是讀取失敗，也不該印英文的例外名稱。"""
        text = self.text()
        self.assertIn("還沒有三星的睡眠資料", text)
        self.assertNotIn("FileNotFoundError", text)
        self.assertNotIn("讀取失敗", text)
        (self.root / "睡眠.json").write_text("{壞掉的", encoding="utf-8")
        self.assertIn("讀取失敗", self.text(), "檔案在、內容壞了，才是讀取失敗")

    def test_two_nights_are_not_added_together(self):
        self.phone_says(session("04T23:30:00", "05T06:30:00", 6), session("05T23:10:00", "06T07:00:00", 7), asked="2026-01-06T08:00:00")
        text = self.text()
        self.assertIn("三星紀錄實睡 6.0 小時（三星判的，1 段", text)

    def test_two_sleeps_in_a_day_are_written_one_by_one(self):
        """一天睡兩段：不能只印頭尾，看起來像從半夜睡到下午。"""
        self.phone_says(session("05T01:00:00", "05T06:00:00", 5), session("05T14:00:00", "05T16:00:00", 2))
        text = self.text()
        self.assertIn("三星紀錄實睡 7.0 小時（三星判的，2 段", text)
        self.assertIn("睡覺  01:00 → 06:00、14:00 → 16:00", text)

    def test_the_second_source_is_used_when_the_first_is_missing(self):
        f = self.root / "series" / "sleep.jsonl"
        f.parent.mkdir()
        f.write_text(json.dumps({"session_end_time": f"{DAY}T06:30:00", "duration_seconds": 7 * 3600,
                                 "stages": [{"stage": 1, "duration_seconds": 3600}]}), encoding="utf-8")
        text = self.text()
        self.assertIn("三星紀錄實睡 6.0 小時", text)
        self.assertNotIn("不能判斷有沒有睡", text, "上面說睡了六小時，下面不能又說不知道")
        self.assertIn("可能還有沒收到的", text)

    def test_nothing_recorded_is_not_no_sleep(self):
        self.assertIn("有沒有睡不知道", self.text())

    def test_extra_lines_do_not_report_a_made_up_failure(self):
        text = self.text()
        self.assertIn("樓層：編的", text)
        self.assertIn("氣壓：編的", text)
        self.assertNotIn("算不出來", text)


if __name__ == "__main__":
    unittest.main()
