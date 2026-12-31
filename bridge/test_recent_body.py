"""最近身體是給 AI 讀的：它寫什麼，AI 就信什麼。沒看到的時間不能寫成在睡。資料全部是編的。"""
import datetime as dt
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import 最近身體 as recent

NOW = dt.datetime(2026, 1, 5, 15, 30)


def hour(h, trusted=60, activity=5.0):
    return {"layer": "hour", "t": f"2026-01-05T{h:02d}:00:00", "cover": {"trusted_minutes": trusted},
            "motion": {"p50": activity} if trusted else {}}


class RhythmTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "摘要").mkdir()
        p = patch.object(recent, "SUMMARY", self.root / "摘要")
        p.start()
        self.addCleanup(p.stop)

    def line(self, *rows, now=NOW):
        with patch.object(recent, "load_day", side_effect=lambda d: list(rows) if d == "2026-01-05" else []):
            return recent.rhythm_line(now)

    def test_hours_without_data_are_not_still_asleep(self):
        """夜裡睡到早上，之後出門、資料傳不回來：不能說「到現在都很靜，像在睡」。"""
        text = self.line(*(hour(h) for h in range(1, 8)), hour(8, 0), hour(9, 0), hour(10, 0), now=dt.datetime(2026, 1, 5, 10, 30))
        self.assertNotIn("到現在都很靜", text)
        self.assertIn("08:00 之後幾乎沒有資料", text)

    def test_quiet_until_now_is_still_said(self):
        self.assertIn("起到現在都很靜", self.line(*(hour(h) for h in range(9, 16))))

    def test_mostly_unseen_is_not_rest(self):
        text = self.line(hour(10), *(hour(h, 0) for h in range(11, 16)))
        self.assertIn("這段看不到", text)
        self.assertNotIn("像在睡", text)

    def test_awake_time_is_counted_from_the_last_long_rest(self):
        text = self.line(*(hour(h) for h in range(0, 7)), *(hour(h, activity=300.0) for h in range(7, 16)))
        self.assertIn("之後醒著約 8.5 小時", text)
        self.assertIn("不要只因為時間晚就催睡", text)

    def test_nothing_received_yet_is_not_called_off_the_wrist(self):
        """剛裝好、一筆資料都還沒有的人：不能說他「沒戴／充電」，也不能說「沒有長休息」。"""
        for rows in ((), tuple(hour(h, 0) for h in range(0, 16))):
            with self.subTest(rows=len(rows)):
                text = self.line(*rows)
                self.assertIn("沒有收到資料", text)
                self.assertNotIn("沒戴／充電", text)
                self.assertNotIn("長休息", text)

    def test_a_day_with_no_raw_file_makes_no_summary_file(self):
        """原始檔都沒有的日子，不要順手建一個全是 no_data 的摘要檔。"""
        with patch.object(recent, "ROOT", self.root), patch("subprocess.run") as run:
            self.assertEqual(recent.load_day("2026-01-05"), [])
        run.assert_not_called()
        self.assertEqual(list((self.root / "摘要").iterdir()), [])

    def test_the_same_sleep_from_two_sources_counts_once(self):
        (self.root / "睡眠.json").write_text(json.dumps({"sessions": [
            {"start": "2026-01-05T00:00:00", "end": "2026-01-05T06:00:00", "asleep_seconds": 21600}]}), encoding="utf-8")
        (self.root / "series").mkdir()
        (self.root / "series" / "sleep.jsonl").write_text(json.dumps({"session_end_time": "2026-01-05T06:00:40", "duration_seconds": 21600}), encoding="utf-8")
        ses = recent.samsung_sleep_sessions()
        self.assertEqual(len(ses), 1)
        self.assertEqual(recent.samsung_minutes(dt.datetime(2026, 1, 5, 3), ses), 60)


class PostureWordsTest(unittest.TestCase):
    """姿態那一行是寫給 AI 讀的。只寫「放桌上」沒有主詞，它會講成錶被拿下來、靜靜放在桌上，其實錶還戴在手上。"""

    def test_a_flat_hand_is_said_about_the_hand_not_the_watch(self):
        for tilt in (25, 50, 64):
            with self.subTest(tilt=tilt):
                text = recent.posture_desc(tilt)
                self.assertIn("戴錶的人的手", text)
                self.assertIn("不是錶被拿下來", text)

    def test_face_up_is_a_flat_hand_unless_the_watch_is_off(self):
        text = recent.posture_desc(10)
        self.assertIn("戴錶的人的手", text)
        self.assertIn("沒戴的時候才是錶被放著", text)
        self.assertNotIn("（放著／", text, "「放著」沒有主詞，會被讀成錶放著")

    def test_the_other_angles_and_the_spread_words_stay(self):
        self.assertEqual(recent.posture_desc(None), "")
        self.assertEqual(recent.posture_desc(90), "手垂著或立著")
        self.assertEqual(recent.posture_desc(120), "錶面翻向自己（像躺著舉手機看）")
        self.assertEqual(recent.posture_desc(160), "錶面朝下")
        self.assertTrue(recent.posture_desc(50, 5).endswith("，很穩"))
        self.assertTrue(recent.posture_desc(50, 70).endswith("，姿勢換來換去"))


if __name__ == "__main__":
    unittest.main()
