import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import atomic_swap
import 摘要層


class SummaryRoundingTest(unittest.TestCase):
    def test_decimal_ties_use_shared_half_even_rule(self):
        """剛好在一半的數字，手機（Kotlin）和電腦（Python）要進到同一邊，不然同一份資料兩邊的摘要會差 0.1。
        數字是挑過的：12.35 會抓到「直接用 round()」，12.25、300.45、0.125 會抓到「乘開再加 0.5」，20.05 兩種都抓得到。"""
        self.assertEqual(摘要層.round_summary(12.25, 1), 12.2)
        self.assertEqual(摘要層.round_summary(12.35, 1), 12.4)
        self.assertEqual(摘要層.round_summary(20.05, 1), 20.0)
        self.assertEqual(摘要層.round_summary(300.45, 1), 300.4)
        self.assertEqual(摘要層.round_summary(0.125, 2), 0.12)

    def test_hourly_motion_uses_decimal_contract(self):
        row = {"t": "2026-01-05T09:00:00", "type": "motion", "on_body": "on",
               "activity": 300.45, "trust": True, "charging": False}
        hour = 摘要層.hour_summary("2026-01-05", 9, [row])
        self.assertEqual(hour["motion"], {"p50": 300.4, "hi": 300.4})


class SummaryFileTest(unittest.TestCase):
    def test_rebuilding_never_ruins_the_one_already_there(self):
        """今天這份一天會重算很多次，日報和身體電量隨時會來讀。換檔被擋住的時候，原來那一份要好好的，也不留下暫存檔。"""
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "摘要"
            out.mkdir()
            old = out / "2026-01-05.jsonl"
            old.write_text("原來的那一份\n", encoding="utf-8")
            with patch.object(摘要層, "OUT", out), patch.object(摘要層, "BIO", Path(tmp)), patch.object(sys, "argv", ["摘要層.py", "2026-01-05"]), \
                    patch.object(atomic_swap.time, "sleep"), contextlib.redirect_stdout(io.StringIO()):
                with patch.object(atomic_swap.os, "replace", side_effect=PermissionError("別的程式開著")), self.assertRaises(OSError):
                    摘要層.main()
                self.assertEqual([(p.name, p.read_text(encoding="utf-8")) for p in out.iterdir()], [("2026-01-05.jsonl", "原來的那一份\n")])
                摘要層.main()
            self.assertEqual(len(old.read_text(encoding="utf-8").splitlines()), 25, "24 個小時，加一筆整天的")


if __name__ == "__main__":
    unittest.main()
