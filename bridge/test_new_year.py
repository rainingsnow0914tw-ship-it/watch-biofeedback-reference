"""跨年：假裝現在是 2027 年元旦，每一支要讀日期檔的程式都還找得到資料。

以前檔名樣式寫死 2026，元旦一過就讀不到新檔，而且不會報錯，只會說沒有資料。
全部在暫存資料夾裡跑，資料是編的。"""
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import watch_stream
import 今天的故事
import 今日報告
import 摘要層
import 校準進度
import 每天對一下
import 聽懂她說什麼
import 覆蓋率
import 那句話前後發生什麼
import 震動溯源

DAY = "2027-01-01"
NOON = datetime(2027, 1, 1, 12, 0)


def clock(when: datetime):
    """把某一支程式眼裡的「現在」撥到 when。"""
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(when.year, when.month, when.day, when.hour, when.minute, tzinfo=tz)
    return Clock


def full_day(day=DAY):
    """整天每分鐘都戴著的編造紀錄，中午按了一次「運動」。"""
    rows = [{"t": f"{day}T{m // 60:02d}:{m % 60:02d}:00", "type": "motion", "on_body": "on", "trust": True, "activity": 5}
            for m in range(1440)]
    return rows + [{"t": f"{day}T12:00:01", "type": "mark", "tag": "exercise"}]


def write(path: Path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")


class NewYearTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.bio, self.voice, self.out = self.root / "手錶橋接", self.root / "語音筆記", self.root / "摘要"
        self.bio.mkdir(); self.voice.mkdir()

    def run_main(self, module, *argv):
        out = io.StringIO()
        with patch.object(sys, "argv", ["x", *argv]), redirect_stdout(out):
            module.main()
        return out.getvalue()

    def test_day_files_take_any_year_and_skip_other_names(self):
        for name in ("2026-12-31", "2027-01-01", "2031-06-01", "2027-01-01_第二支錶", "判斷日誌", "2027-13-01", "20270102"):
            write(self.bio / f"{name}.jsonl", [{}])
        self.assertEqual([p.stem for p in 覆蓋率.day_files(self.bio)], ["2026-12-31", "2027-01-01", "2031-06-01"])

    def test_dates_on_the_command_line(self):
        self.assertEqual(覆蓋率.day_args(["--前", "120", "2027-01-01", "2031-06-01"]), ["2027-01-01", "2031-06-01"])
        with self.assertRaises(SystemExit) as stop:
            覆蓋率.day_args(["2027-1-1"])
        self.assertIn("2027-1-1", str(stop.exception))

    def test_summary_rebuilds_every_day(self):
        write(self.bio / f"{DAY}.jsonl", full_day())
        with patch.object(摘要層, "BIO", self.bio), patch.object(摘要層, "OUT", self.out):
            self.run_main(摘要層, "--全部")
        self.assertTrue((self.out / f"{DAY}.jsonl").exists(), "2027 年的檔沒有被算進去")

    def test_calibration_counts_buttons_and_voice(self):
        write(self.bio / f"{DAY}.jsonl", full_day())
        write(self.voice / f"{DAY}.jsonl", [{"t": f"{DAY}T15:00:00", "text": "（編的）剛散步回來"}])
        with patch.object(覆蓋率, "datetime", clock(datetime(2027, 1, 2, 12, 0))), \
                patch.object(校準進度, "BIO", self.bio), patch.object(校準進度, "VOICE", self.voice), \
                patch.object(聽懂她說什麼, "抽標籤", return_value=(["exercise"], [])):
            records, days, total = 校準進度.load_all()
            text = self.run_main(校準進度)
        self.assertEqual((days, total), ({DAY}, 1))
        self.assertEqual([r["tag"] for r in records if r["type"] == "mark"], ["exercise"])
        self.assertIn("1 個", text)
        self.assertIn("🎤1", text, "2027 年的語音沒有被算進去")

    def test_recent_voice_is_found(self):
        write(self.voice / f"{DAY}.jsonl", [{"t": f"{DAY}T15:00:00", "text": "（編的）剛散步回來"}])
        self.assertEqual([d for d, _ in 每天對一下.recent_voice(self.voice)], [DAY])

    def test_recent_voice_does_not_change_which_day_the_report_is_about(self):
        """最近撈到的錄音可能是昨天錄的；印完它們之後，後面「今天的經過」還是要講今天。"""
        write(self.voice / "2026-12-31.jsonl", [{"t": "2026-12-31T15:00:00", "text": "（編的）去散步"}])
        told = []
        with patch.object(每天對一下, "VOICE", self.voice), patch.object(每天對一下, "BIO", self.bio), \
                patch.object(每天對一下, "run", return_value=0), \
                patch.object(每天對一下.裝置, "run_sh", return_value=SimpleNamespace(stdout="找不到 phone", stderr="")), \
                patch.object(今日報告, "report", return_value=""), \
                patch.object(今天的故事, "故事", side_effect=lambda d: told.append(d) or ""):
            text = self.run_main(每天對一下, DAY)
        self.assertIn("2026-12-31 15:00:00", text)
        self.assertEqual(told, [DAY])

    def test_reports_accept_a_2031_date(self):
        for module, name in ((今日報告, "report"), (今天的故事, "故事")):
            asked = []
            with self.subTest(module=module.__name__), patch.object(module, name, side_effect=lambda d: asked.append(d) or ""):
                self.run_main(module, "2031-06-01")
            self.assertEqual(asked, ["2031-06-01"])

    def test_context_report_filters_by_a_2027_date(self):
        for day in ("2026-12-31", DAY):
            write(self.voice / f"{day}.jsonl", [{"t": f"{day}T15:00:00", "text": f"（編的）{day}"}])
        with patch.object(那句話前後發生什麼, "VOICE", self.voice), patch.object(那句話前後發生什麼, "BIO", self.bio):
            text = self.run_main(那句話前後發生什麼, DAY)
        self.assertIn(DAY, text)
        self.assertNotIn("2026-12-31", text)

    def test_buzz_history_on_new_years_day(self):
        """系統的震動史只寫月和日。元旦抓到的除夕那幾筆要存回 2026 年。"""
        rows = [{"t": "12-31 23:59:50", "ms": 80, "usage": "TOUCH", "pkg": "a.b"},
                {"t": "01-01 00:00:10", "ms": 80, "usage": "TOUCH", "pkg": "a.b"}]
        self.out.mkdir()
        with patch.object(震動溯源, "OUT", self.out):
            saved = 震動溯源.存檔(rows, NOON)
        self.assertEqual(saved, {"2026-12-31": 1, "2027-01-01": 1})
        self.assertEqual(sorted(p.name for p in self.out.iterdir()), ["2026-12-31.jsonl", "2027-01-01.jsonl"])
        self.assertEqual(震動溯源.補年份("01-01 12:00:30", NOON).year, 2027, "錶的鐘快了半分鐘，不能被當成去年")

    def test_logcat_lines_on_new_years_day(self):
        with patch.object(watch_stream, "datetime", clock(NOON)):
            self.assertEqual(watch_stream.line_time("12-31 23:59:58.123  100  100 I WatchBridge: x"), "2026-12-31T23:59:58.123")
            self.assertEqual(watch_stream.line_time("01-01 00:00:02.007  100  100 I WatchBridge: x"), "2027-01-01T00:00:02.007")


if __name__ == "__main__":
    unittest.main()
