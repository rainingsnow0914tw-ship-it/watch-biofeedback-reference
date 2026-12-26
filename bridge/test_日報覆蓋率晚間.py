"""日報遇到很少的資料，要說「不夠」，不能把空白當成睡著。資料是編的。"""
import tempfile
import json
import os
from datetime import datetime
import unittest
from pathlib import Path
from unittest.mock import patch

import 今日報告
import 摘要層


# 一整天只有兩筆心率，中間隔了十七個小時
ROWS = [{"t": f"2026-01-05T{clock}:00", "type": "hr", "bpm": bpm, "status": 1, "on_body": "on"} for clock, bpm in (("04:20", 58), ("21:40", 59))]
RAW = "".join(json.dumps(r) + "\n" for r in ROWS)


class DailyReportCoverageRegressionTest(unittest.TestCase):
    def test_two_lonely_samples_are_not_an_eighteen_hour_sleep(self):
        """一天只有兩筆心率，中間隔了十幾個小時：只能說資料不足，不能把空白的那一段當成睡著。"""
        with tempfile.TemporaryDirectory() as dirname:
            root = Path(dirname)
            bio = root / "手錶橋接"
            summary = root / "摘要"
            voice = root / "語音筆記"
            buzz = root / "震動史"
            for path in (bio, summary, voice, buzz):
                path.mkdir(parents=True)
            (bio / "2026-01-05.jsonl").write_text(RAW, encoding="utf-8")
            with (
                patch.object(今日報告, "BIO", bio),
                patch.object(今日報告, "SUM", summary),
                patch.object(今日報告, "VOICE", voice),
                patch.object(今日報告, "BUZZ", buzz),
                patch.object(今日報告, "VERDICT", bio / "判斷日誌.jsonl"),
                patch.object(摘要層, "BIO", bio),
                patch.object(摘要層, "OUT", summary),
            ):
                text = 今日報告.report("2026-01-05")
            self.assertTrue(text.splitlines()[0].startswith("資料覆蓋"))
            self.assertIn("資料不足", text)
            self.assertNotIn("18.0 小時", text)
            self.assertNotIn("心率推估連續低心率段", text)


    def test_high_coverage_sleep_fallback_does_not_bridge_separated_low_hours(self):
        # 走另一條路：涵蓋率和小時摘要直接給，才會走到「沒有睡眠紀錄，改用心率推估」那一段，
        # 不會先被上面那條測的「涵蓋率太低」擋下來。兩個低心率的小時離得很遠，不能連成一段。
        anchor = datetime(2026, 1, 6, 12)
        class FrozenDateTime(datetime):
            @classmethod
            def now(cls, tz=None):
                return anchor
        hours = [dict(t=r['t'][:13]+':00:00', hr=dict(p50=r['bpm'], lo=r['bpm']),
                      cover=dict(worn_minutes=45), verdict='ok') for r in ROWS]
        coverage = dict(minutes=1440, valid_minutes=1200, off_minutes=0,
                        unknown_minutes=240, quality='sufficient')
        with tempfile.TemporaryDirectory() as dirname:
            root = Path(dirname)
            bio = root / '手錶橋接'
            bio.mkdir()
            (bio / '2026-01-05.jsonl').write_text(RAW, encoding='utf-8')
            sleep = root / '睡眠.json'
            sleep.write_text(json.dumps(dict(ok=True, days=2, sessions=[])), encoding='utf-8')
            os.utime(sleep, (anchor.timestamp(), anchor.timestamp()))
            with patch.object(今日報告, 'BIO', bio), patch.object(今日報告, 'SUM', root/'摘要'), patch.object(
                今日報告, 'VOICE', root/'語音筆記'
            ), patch.object(今日報告, 'BUZZ', root/'震動史'), patch.object(
                今日報告, 'VERDICT', root/'判斷日誌.jsonl'
            ), patch.object(今日報告, 'datetime', FrozenDateTime), patch.object(
                今日報告, 'classify', return_value=coverage
            ), patch.object(摘要層, 'build', return_value=(hours, None)), patch.object(今日報告, '_hist', return_value=[]):
                text = 今日報告.report('2026-01-05')
        self.assertIn('心率推估連續低心率段 1.0 小時', text)
        self.assertNotIn('18.0 小時', text)
        self.assertIn('尚不能當作實睡', text)


if __name__ == "__main__":
    unittest.main()
