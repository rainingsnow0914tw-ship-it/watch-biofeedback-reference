"""手機情境的純假資料回歸；不載入本機紀錄。"""
import contextlib
import datetime as dt
import io
import json
import os
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

import 手機情境 as phone


class PhoneContextTests(unittest.TestCase):
    def setUp(self):
        self.data = json.loads((Path(__file__).parent / "fixtures" / "phone-context-synthetic.json").read_text(encoding="utf-8"))
        self.start = dt.datetime(2026, 10, 21, 10)
        self.end = self.start + dt.timedelta(hours=1)
        self.guard = patch.object(phone, "load_range", side_effect=AssertionError("不讀真資料"))
        self.guard.start()
        self.addCleanup(self.guard.stop)

    def rows(self, key="rows"):
        return [dict(r, dt=self.start + dt.timedelta(minutes=r["minute"])) for r in self.data[key]]

    def test_empty_is_unknown(self):
        self.assertEqual(phone.window_stats(self.start, self.end, rows=[]), {"known": False})

    def test_integrates_state_before_start_and_includes_end_event(self):
        st = phone.window_stats(self.start, self.end, rows=self.rows())
        self.assertTrue(st["known"])
        self.assertEqual(st["screen_min"], 30)
        self.assertEqual(st["home_ratio"], 0.5)
        self.assertEqual(st["unlocks"], 2)
        self.assertEqual(st["events"], 4)
        self.assertEqual(st["battery"], 70)
        self.assertTrue(st["home"])

    def test_unknown_opening_starts_at_first_record(self):
        st = phone.window_stats(self.start, self.end, rows=self.rows("late_rows"))
        self.assertEqual(st["screen_min"], 20)
        self.assertEqual(st["home_ratio"], 0.5)

    def test_last_prior_state_carries_through_window(self):
        st = phone.window_stats(self.start, self.end, rows=self.rows()[:1])
        self.assertEqual(st["screen_min"], 60)
        self.assertEqual(st["home_ratio"], 1)
        self.assertEqual(st["unlocks"], 0)

    def test_end_event_does_not_invent_prior_screen_minutes(self):
        st = phone.window_stats(self.start, self.end, rows=self.rows()[-1:])
        self.assertEqual(st["screen_min"], 0)
        self.assertEqual(st["home_ratio"], 0)
        self.assertEqual(st["events"], 1)

    def test_strictly_future_record_is_unknown(self):
        rows = [{"dt": self.end + dt.timedelta(minutes=1), "screen": True, "home": True}]
        self.assertEqual(phone.window_stats(self.start, self.end, rows=rows), {"known": False})

    def test_place_home_elsewhere_and_unknown(self):
        with patch.object(phone, "places", return_value={"家": ["192.168.0."], "另一個地方": ["10.0.0."]}):
            for ip, expected in [("192.168.0.X", "家"), ("10.0.0.X", "另一個地方"), ("8.8.8.8", None), (None, None), ("", None)]:
                with self.subTest(ip=ip):
                    self.assertEqual(phone.place_of(ip), expected)

    def test_format_unknown(self):
        self.assertEqual(phone.fmt_hour({"known": False}), "手機 —")

    def test_format_known(self):
        st = phone.window_stats(self.start, self.end, rows=self.rows())
        self.assertEqual(phone.fmt_hour(st), "進出 亮30分 解鎖 2 🔋70%")


class PlacesFileTest(unittest.TestCase):
    """地點是設定，不是寫在程式裡的：改了檔就要生效，檔壞了退回預設，不能炸。"""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.file = Path(tmp.name) / "places.local.json"
        p = patch.object(phone, "PLACES", self.file)
        p.start()
        self.addCleanup(p.stop)

    def write(self, text, at):
        self.file.write_text(text, encoding="utf-8")
        os.utime(self.file, (at, at))

    def test_default_without_a_file(self):
        self.assertEqual((phone.place_of("192.168.0.X"), phone.place_of("192.168.1.X"), phone.place_of("203.0.113.5")), ("家", "家", None))

    def test_default_home_is_the_same_as_the_phone_apps(self):
        """手機和電腦各有一份預設。不一樣的話，同一個人同一刻，手機說在家、電腦說在別處。"""
        import re
        kt = (Path(phone.__file__).resolve().parent.parent / "watch-app/mobile/src/main/java/com/example/watchbridge/phone/PhoneContext.kt").read_text(encoding="utf-8")
        on_phone = re.search(r'DEFAULT_HOME_PREFIX = "([^"]+)"', kt)[1].split(",")
        self.assertEqual(phone.DEFAULT_PLACES, {"家": on_phone})

    def test_file_is_used_and_reread_after_a_change(self):
        self.write(json.dumps({"圖書館": ["10.0.0."]}), 1_000_000_000)
        self.assertEqual((phone.place_of("10.0.0.X"), phone.place_of("192.168.0.X")), ("圖書館", None))
        self.write(json.dumps({"咖啡店": ["10.0.0."]}), 1_000_000_100)
        self.assertEqual(phone.place_of("10.0.0.X"), "咖啡店")

    def test_notes_and_bare_strings_are_not_places(self):
        """網段忘了加中括號時，一個字一個字比會讓「1」對上所有 1 開頭的位址。"""
        self.write(json.dumps({"_範例": ["10.0.0."], "忘了中括號": "10.0.0.", "圖書館": ["192.168.0."]}), 1_000_000_000)
        self.assertEqual((phone.place_of("10.0.0.X"), phone.place_of("192.168.0.X")), (None, "圖書館"))

    def test_broken_file_falls_back(self):
        for i, text in enumerate(("{寫到一半", "[]", "{}")):
            with self.subTest(text=text), contextlib.redirect_stderr(io.StringIO()):
                self.write(text, 1_000_000_200 + i)
                self.assertEqual(phone.place_of("192.168.0.X"), "家")


    def test_a_moment_it_cannot_be_read_keeps_the_last_answer(self):
        """設定檔正在被別的程式改寫的那一下，不能突然變回預設的地點。"""
        self.write(json.dumps({"圖書館": ["10.0.0."]}), 1_000_000_000)
        self.assertEqual(phone.place_of("10.0.0.X"), "圖書館")
        self.write("{寫到一半", 1_000_000_100)
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual((phone.place_of("10.0.0.X"), phone.place_of("192.168.0.X")), ("圖書館", None))

    def test_every_row_of_a_day_is_judged(self):
        self.write(json.dumps({"圖書館": ["10.0.0."]}), 1_000_000_000)
        with patch.object(phone, "DIR", self.file.parent):
            noon = dt.datetime(2026, 1, 5, 12).timestamp() * 1000
            rows = [{"t": noon + i, "kind": "tick", "home": False, "ip": ip} for i, ip in enumerate(("10.0.0.X", "192.168.0.X", None))]
            (self.file.parent / "2026-01-05.jsonl").write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")
            self.assertEqual([(r["place"], r["home"]) for r in phone.load("2026-01-05")], [("圖書館", True), (None, False), (None, False)])


class OldOrMissingStateTest(unittest.TestCase):
    """沒看到的時間要說沒看到，不能拿舊狀態補滿。"""

    def setUp(self):
        self.start = dt.datetime(2026, 1, 5, 10)
        self.end = self.start + dt.timedelta(hours=1)

    def row(self, minute, **state):
        return {"dt": self.start + dt.timedelta(minutes=minute), "kind": "tick", "home": True, "place": "家", "battery": 70, **state}

    def test_only_the_last_minutes_were_seen(self):
        st = phone.window_stats(self.start, self.end, rows=[self.row(55, screen=True)])
        self.assertEqual((st["screen_min"], st["observed_ratio"]), (5, 0.08))
        self.assertIn("大半沒看到", phone.fmt_hour(st))

    def test_a_state_from_hours_ago_is_not_carried_in(self):
        """五小時前螢幕亮著，之後完全沒有紀錄：不能把這一小時算成亮了 55 分鐘。"""
        st = phone.window_stats(self.start, self.end, rows=[self.row(-300, screen=True), self.row(55, screen=False)])
        self.assertEqual((st["screen_min"], st["observed_ratio"]), (0, 0.08))
        self.assertEqual(phone.window_stats(self.start, self.end, rows=[self.row(-300, screen=True)]), {"known": False})

    def test_a_recent_state_still_carries_in(self):
        st = phone.window_stats(self.start, self.end, rows=[self.row(-90, screen=True)])
        self.assertEqual((st["screen_min"], st["home_ratio"], st["observed_ratio"]), (60, 1, 1))
        self.assertTrue(phone.fmt_hour(st).startswith("在家"))


if __name__ == "__main__":
    unittest.main()
