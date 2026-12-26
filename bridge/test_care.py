"""關心模式測試 —— 挑句子的規則，和「手機一連上就自動收到訊息」。

為什麼「一連上就收到」要測：
    這是整條鏈裡使用者唯一會親眼看到的部分。
    如果開了網頁卻什麼都沒發生，前面所有東西通不通都沒意義。

挑句子是隨機的，所以測試固定亂數、每個時段都抽很多輪。以前只抽「現在這個時段」，
同一份程式在半夜跑是綠的、白天跑是紅的，看起來像測試不穩，其實是真的會連著講兩次。

需要 websockets。跑：python -X utf8 test_care.py"""
import asyncio
import contextlib
import io
import json
import random
import unittest

import websockets

from care import LINES, CareGiver, greet_on_connect, period
from notify_bridge import NotifyBridge

HOURS = {"清晨": 6, "早上": 9, "中午": 12, "下午": 15, "傍晚": 18, "晚上": 21, "深夜": 2}


class PickTest(unittest.TestCase):
    def setUp(self):
        state = random.getstate()
        self.addCleanup(random.setstate, state)

    def test_every_hour_has_a_period_with_lines(self):
        for hour in range(24):
            with self.subTest(hour=hour):
                self.assertTrue(LINES[period(hour)])
        self.assertEqual({period(h) for h in HOURS.values()}, set(LINES))

    def test_midnight_is_still_late_night(self):
        """深夜跨過午夜，兩頭都要算對。"""
        self.assertEqual([period(h) for h in (22, 23, 0, 4, 5)], ["晚上", "深夜", "深夜", "深夜", "清晨"])

    def test_never_the_same_line_twice_in_a_row(self):
        for name, hour in HOURS.items():
            bad = []
            for seed in range(50):
                random.seed(seed)
                giver = CareGiver()
                said = [giver.pick(hour)[1] for _ in range(20)]
                if any(a == b for a, b in zip(said, said[1:])):
                    bad.append(seed)
            with self.subTest(period=name):
                self.assertEqual(bad, [], "這幾個亂數種子會連著講同一句")

    def test_goes_through_all_lines_before_starting_over(self):
        for name, hour in HOURS.items():
            random.seed(0)
            giver = CareGiver()
            with self.subTest(period=name):
                self.assertEqual({giver.pick(hour)[1] for _ in LINES[name]}, set(LINES[name]))

    def test_moving_into_the_next_period(self):
        """時段換了，前一段講過的不影響這一段。"""
        random.seed(0)
        giver = CareGiver()
        for hour in range(24):
            name, line = giver.pick(hour)
            self.assertIn(line, LINES[name])


class GreetTest(unittest.IsolatedAsyncioTestCase):
    async def test_a_phone_gets_a_line_as_soon_as_it_connects(self):
        """跑的是真的那一段問候，只把「多久看一次」調短。"""
        with contextlib.redirect_stdout(io.StringIO()):
            bridge = NotifyBridge(port=0, host="127.0.0.1")      # 埠由系統挑，不跟這台電腦上的別的服務搶
            await bridge.start()
            greeting = asyncio.create_task(greet_on_connect(bridge, CareGiver(), check_every=0.05, settle=0.05))
            try:
                async with websockets.connect(f"ws://127.0.0.1:{bridge.port}") as ws:
                    got = json.loads(await asyncio.wait_for(ws.recv(), timeout=5))
            finally:
                greeting.cancel()
                await bridge.stop()
        head, line = got["text"].split("。", 1)
        self.assertEqual(head, "連上了")
        self.assertIn(line, [x for lines in LINES.values() for x in lines])
        self.assertEqual(got["pattern"], [150, 80, 150])


if __name__ == "__main__":
    unittest.main()
