"""通知橋端到端測試 —— 起 server、假裝成手機連上、驗證訊息真的送達。

跟「HTTP 回 200」的差別：
    網頁載得出來，只證明伺服器活著。
    這裡證明的是「推出去的訊息，另一端真的收到了，而且內容正確」——
    那才是這個橋唯一的用途。

埠由系統挑一個現在沒人用的，而且只開在 127.0.0.1：
    寫死一個號碼的話，那個號碼在別人的電腦上可能正被別的服務用著。
    好一點是綁不上、看到紅字；差一點是兩邊的訊息混在一起，還以為測過了。

還沒驗的：真的手機瀏覽器會不會震、會不會響，要拿手機開了才知道。
需要 websockets。跑：python -X utf8 test_notify.py"""
import asyncio
import contextlib
import io
import json
import unittest
import urllib.request

import websockets

from notify_bridge import NotifyBridge


class NotifyBridgeTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        quiet = contextlib.redirect_stdout(io.StringIO())      # 「手機已連線」那幾行跟測試結果混在一起會很難讀
        quiet.__enter__()
        self.addCleanup(quiet.__exit__, None, None, None)
        self.bridge = NotifyBridge(port=0, host="127.0.0.1")
        self.url = await self.bridge.start()
        self.addAsyncCleanup(self.bridge.stop)

    async def phone(self):
        """假裝成一支手機連進來，等伺服器也看到它了才回來。"""
        before = len(self.bridge.clients)
        ws = await websockets.connect(f"ws://127.0.0.1:{self.bridge.port}")
        self.addAsyncCleanup(ws.close)
        for _ in range(100):
            if len(self.bridge.clients) > before:
                return ws
            await asyncio.sleep(0.05)
        self.fail("連上了，伺服器卻沒有把它記下來")

    async def next_message(self, ws):
        return json.loads(await asyncio.wait_for(ws.recv(), timeout=5))

    async def test_messages_arrive_unchanged(self):
        ws = await self.phone()
        self.assertEqual(await self.bridge.push("測試訊息一", level="ok"), 1, "回報送達幾台")
        await self.bridge.push("心率到 120 了", level="warn", pattern=[200, 100, 200])
        await self.bridge.push("純文字訊息")
        first, second, third = [await self.next_message(ws) for _ in range(3)]
        self.assertEqual((first["text"], first["level"]), ("測試訊息一", "ok"))
        self.assertEqual((second["text"], second["level"], second["pattern"]), ("心率到 120 了", "warn", [200, 100, 200]))
        self.assertEqual(third["text"], "純文字訊息")

    async def test_every_connected_phone_gets_it(self):
        phones = [await self.phone(), await self.phone()]
        self.assertEqual(await self.bridge.push("兩台都要收到"), 2)
        self.assertEqual([(await self.next_message(ws))["text"] for ws in phones], ["兩台都要收到"] * 2)

    async def test_nobody_listening_is_not_an_error(self):
        self.assertEqual(await self.bridge.push("沒人在聽"), 0)

    async def test_a_phone_that_left_is_not_counted(self):
        ws = await self.phone()
        await ws.close()
        for _ in range(100):
            if not self.bridge.clients:
                break
            await asyncio.sleep(0.05)
        self.assertEqual(await self.bridge.push("它已經走了"), 0, "送給已經離開的手機，不能算成送達")

    async def test_the_page_is_on_the_same_port(self):
        """手機只要記一個網址：開網頁和收訊息是同一個埠。"""
        def get():
            with urllib.request.urlopen(f"http://127.0.0.1:{self.bridge.port}/", timeout=5) as r:
                return r.status, r.read().decode("utf-8")
        status, page = await asyncio.to_thread(get)
        self.assertEqual(status, 200)
        self.assertIn("new WebSocket('ws://' + location.host)", page)

    async def test_port_zero_means_any_free_port(self):
        """網址上要寫真的那個埠，不能寫 0。同時開兩座也不會搶。"""
        other = NotifyBridge(port=0, host="127.0.0.1")
        url = await other.start()
        self.addAsyncCleanup(other.stop)
        self.assertGreater(self.bridge.port, 0)
        self.assertTrue(self.url.endswith(f":{self.bridge.port}"), self.url)
        self.assertTrue(url.endswith(f":{other.port}"), url)
        self.assertNotEqual(self.bridge.port, other.port)


if __name__ == "__main__":
    unittest.main()
