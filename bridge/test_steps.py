# -*- coding: utf-8 -*-
"""三星步數的兩種紀錄要分開：累計不能一直加，明細不能再加進累計，沒有資料不能說成零步。
步數和日期全部是編的，寫在暫存資料夾。跑：python -X utf8 test_steps.py"""
import json
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import steps
import verify_claim
import 環境
import 睡眠體溫對照

DAY = date(2026, 1, 5)


def at(clock: str, day: date = DAY) -> datetime:
    return datetime.fromisoformat(f"{day}T{clock}")


def utc(local: datetime) -> str:
    """當地時間 → 手機送來的那種 UTC 字串。這樣寫，在哪個時區跑都一樣。"""
    return local.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def total(count: int, arrived: str, day: date = DAY) -> dict:
    """今天累計：開始寫當地午夜，結束寫午夜過五分（假的），arrived 是真的送到電腦的時間。"""
    return {"start_time": utc(at("00:00", day)), "end_time": utc(at("00:05", day)), "count": count, "_ingested_at": utc(at(arrived, day))}


def detail(start: str, count: int, day: date = DAY) -> dict:
    begin = at(start, day)
    return {"start_time": utc(begin), "end_time": utc(begin + timedelta(minutes=5)), "count": count, "_ingested_at": utc(begin + timedelta(minutes=12))}


class StepsCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data = Path(tmp.name)
        self.file = self.data / "series" / "steps.jsonl"
        self.file.parent.mkdir()

    def write(self, *rows):
        self.file.write_text("".join((r if isinstance(r, str) else json.dumps(r)) + "\n" for r in rows), encoding="utf-8")

    def ordinary_day(self):
        """早上累計只有 40 步（還沒有明細大），一路長到 3000；中間夾了兩筆明細。"""
        self.write(total(40, "07:10"), detail("09:30", 300), total(1000, "12:00"), detail("15:00", 120), total(3000, "22:30"))


class DayTotalTest(StepsCase):
    def test_the_biggest_total_of_that_day(self):
        self.ordinary_day()
        got = steps.day_total(DAY, self.file)
        self.assertNotEqual(got, 40 + 300 + 1000 + 120 + 3000, "全部加起來是重複算")
        self.assertNotEqual(got, 40, "只拿第一筆會少算")
        self.assertEqual(got, 3000)

    def test_order_in_the_file_does_not_matter(self):
        self.write(total(3000, "22:30"), total(40, "07:10"), total(1000, "12:00"))
        self.assertEqual(steps.day_total(DAY, self.file), 3000)
        self.assertEqual(steps.between(at("11:00"), at("23:00"), self.file), 960 + 2000)

    def test_a_broken_line_does_not_spoil_the_rest(self):
        self.write("{寫到一半", total(1000, "12:00"), "[]", {"count": 5}, {**total(1, "13:00"), "count": None}, total(3000, "22:30"))
        self.assertEqual(steps.day_total(DAY, self.file), 3000)

    def test_a_file_that_grew_is_read_again(self):
        self.write(total(1000, "12:00"))
        self.assertEqual(steps.day_total(DAY, self.file), 1000)
        self.write(total(1000, "12:00"), total(3000, "22:30"))
        self.assertEqual(steps.day_total(DAY, self.file), 3000)


class BetweenTest(StepsCase):
    def test_how_much_the_total_grew(self):
        self.ordinary_day()
        self.assertEqual(steps.between(at("11:00"), at("23:00"), self.file), 960 + 2000, "明細已經在累計裡，不再加")
        self.assertEqual(steps.between(at("00:00"), at("23:59"), self.file), 3000, "整天問，要跟那天的總數一樣")

    def test_two_halves_make_a_whole(self):
        self.ordinary_day()
        halves = steps.between(at("00:00"), at("12:00"), self.file) + steps.between(at("12:00"), at("23:59"), self.file)
        self.assertEqual(halves, 3000)

    def test_across_midnight(self):
        """午夜一過，累計從零重新開始：不能當成倒著走。"""
        tomorrow = DAY + timedelta(days=1)
        self.write(total(1000, "12:00"), total(3000, "22:30"), total(50, "08:00", tomorrow), total(700, "13:00", tomorrow))
        self.assertEqual(steps.between(at("20:00"), at("20:00", tomorrow), self.file), 2000 + 700)

    def test_a_total_corrected_downwards(self):
        self.write(total(1000, "10:00"), total(900, "11:00"), total(1200, "12:00"))
        self.assertEqual(steps.between(at("10:30"), at("12:30"), self.file), 200)

    def test_with_or_without_a_time_zone(self):
        self.ordinary_day()
        a, b = at("11:00"), at("23:00")
        self.assertEqual(steps.between(a.astimezone(timezone.utc), b.astimezone(timezone.utc), self.file), steps.between(a, b, self.file))


class WalkedTest(StepsCase):
    def test_uses_the_details_only(self):
        self.ordinary_day()
        self.assertEqual(steps.walked(at("09:30"), at("09:35"), self.file), 300)
        self.assertEqual(steps.walked(at("09:34"), at("09:38"), self.file), 60, "只重疊一分鐘，就只算五分之一")

    def test_a_small_total_is_not_taken_for_a_detail(self):
        """累計的時間寫著 00:00 到 00:05。早上它還很小，用數字大小分不出來，半夜就會多出幾十步。"""
        self.write(total(40, "07:10"))
        self.assertIsNone(steps.walked(at("00:00"), at("00:05"), self.file))

    def test_a_total_from_another_time_zone_is_not_five_minutes_of_walking(self):
        row = {**detail("03:00", 0), "count": 6400}
        self.write(row)
        self.assertIsNone(steps.walked(at("03:00"), at("03:05"), self.file))


class NoDataIsNotZeroTest(StepsCase):
    def test_nothing_there(self):
        self.ordinary_day()
        self.assertIsNone(steps.day_total(DAY + timedelta(days=3), self.file))
        self.assertIsNone(steps.between(at("13:00"), at("17:00"), self.file))
        self.assertIsNone(steps.walked(at("18:00"), at("18:04"), self.file))

    def test_no_file(self):
        self.assertIsNone(steps.day_total(DAY, self.file))
        self.assertIsNone(steps.between(at("00:00"), at("23:00"), self.file))
        self.assertIsNone(steps.walked(at("09:00"), at("09:04"), self.file))


class EveryoneAsksHereTest(StepsCase):
    """用到步數的那幾支，拿到的要是這裡算的，不是各自加各自的。"""

    def setUp(self):
        super().setUp()
        self.swap(steps, "FILE", self.file)

    def swap(self, obj, name, value):
        self.addCleanup(setattr, obj, name, getattr(obj, name))
        setattr(obj, name, value)

    def test_stairs_or_elevator(self):
        """同樣上一層樓：有明細說走了很多步是樓梯；沒有明細就說不知道，不能因為「沒看到步數」就說是電梯。"""
        self.ordinary_day()

        def up_one_floor(clock):
            rows = [{"dt": at(clock) + timedelta(minutes=m), "hpa": h, "hpa_n": 60} for m, h in ((0, 1000.0), (4, 999.6))]
            return 環境.daily_floors(str(DAY), rows=rows)
        self.assertEqual(up_one_floor("09:30")["樓梯"], 1)
        self.assertEqual(up_one_floor("18:00")["不知道"], 1)

    def test_steps_before_bed(self):
        """睡前 24 小時的步數。資料夾是它自己的 DATA，所以連那裡一起換。"""
        self.ordinary_day()
        bed = at("23:00").astimezone()
        stage = [{"start_time": utc(bed), "end_time": utc(bed + timedelta(hours=7)), "stage": "4"}]
        (self.data / "series" / "sleep.jsonl").write_text(json.dumps({"session_end_time": utc(bed + timedelta(hours=7)), "stages": stage}) + "\n", encoding="utf-8")
        self.swap(睡眠體溫對照, "DATA", self.data)
        rows, _, _ = 睡眠體溫對照.build(None)
        self.assertEqual([r["睡前24h步數"] for r in rows], [3000])

    def test_checking_a_claim(self):
        """「我運動了」的證據裡附的步數。這支看的是「從現在往回幾小時」，所以時間從現在算。"""
        now = datetime.now()
        start = datetime.combine(now.date(), datetime.min.time())
        rows = [{"start_time": utc(start), "end_time": utc(start + timedelta(minutes=5)), "count": n, "_ingested_at": utc(now - timedelta(minutes=m))}
                for n, m in ((800, 40), (2000, 20))]
        self.write(*rows)
        self.assertIn("2000", verify_claim.steps_line(2))
        self.write()
        self.assertIn("沒有資料", verify_claim.steps_line(2))


if __name__ == "__main__":
    unittest.main()
