# -*- coding: utf-8 -*-
"""hc_receiver 的存檔：去重紀錄讀不到不會整批重存，存不進去也不會拖垮收集。
真的開本機伺服器（系統給的空埠）、真的很多人同時送，全部在暫存資料夾裡。跑：python -X utf8 test_hc_receiver_state.py"""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import atomic_swap
import hc_receiver


def beats(*numbers) -> dict:
    """假的心率：第幾筆就是第幾分鐘，數字是編的。"""
    return {"timestamp": "2026-01-01T00:00:00Z", "app_version": "test",
            "heart_rate": [{"bpm": 100, "time": f"2026-01-01T{n // 60:02d}:{n % 60:02d}:00Z"} for n in numbers]}


def child_reader(path: str, stop_file: str) -> None:
    seen = {"whole": 0, "half": 0}
    print("ready", flush=True)
    while not os.path.exists(stop_file):
        with contextlib.suppress(OSError):          # 正在換檔的那一瞬間打不開，不算讀到壞的
            try:
                json.loads(Path(path).read_text(encoding="utf-8")); seen["whole"] += 1
            except ValueError:
                seen["half"] += 1
        time.sleep(0.02)
    print(json.dumps(seen))


class StateTest(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup)
        self.root = Path(t.name)
        self.state = self.root / "state.json"
        self.said = io.StringIO()
        c = contextlib.redirect_stdout(self.said); c.__enter__(); self.addCleanup(c.__exit__, None, None, None)

    def lines(self):
        return [json.loads(x) for x in (self.root / "series" / "heart_rate.jsonl").read_text(encoding="utf-8").splitlines()]

    def test_unreadable_state_does_not_store_everything_twice(self):
        for broken in ('{"seen": ["ab', "", "\x00" * 200):       # 寫一半、空的、停電後只剩空白
            with self.subTest(broken=broken[:10]):
                self.setUp()
                hc_receiver.Store(self.root).ingest(beats(1, 2, 3), "phone")
                self.state.write_text(broken, encoding="utf-8")
                store = hc_receiver.Store(self.root)             # 重新啟動
                result = store.ingest(beats(1, 2, 3, 4), "phone")   # 手機每次都送最近兩天，大部分是舊的
                self.assertEqual((result["added"], result["duplicates"], result["first_seen"]), ({"heart_rate": 1}, 3, []))
                self.assertEqual(len(self.lines()), 4)
                self.assertEqual(store.stats()["counts"], {"heart_rate": 4})
                self.assertIn("重算", self.said.getvalue())

    def test_state_that_cannot_be_opened_for_a_while(self):
        hc_receiver.Store(self.root).ingest(beats(1, 2), "phone")
        real = Path.read_text

        def locked(p, *a, **k):
            if p == self.state:
                raise PermissionError(13, "別的程式正開著")
            return real(p, *a, **k)
        with mock.patch.object(Path, "read_text", locked):
            store = hc_receiver.Store(self.root)
        self.assertEqual(store.ingest(beats(1, 2), "phone")["added"], {})

    def test_first_run_starts_empty_and_says_nothing(self):
        store = hc_receiver.Store(self.root)
        self.assertEqual((store.stats()["counts"], self.said.getvalue()), ({}, ""))
        self.assertEqual(store.ingest(beats(1), "phone")["first_seen"], ["heart_rate"])

    def test_save_refused_a_few_times_still_gets_saved(self):
        store, real, refused = hc_receiver.Store(self.root), os.replace, []

        def replace(a, b):
            if len(refused) < 3:
                refused.append(1)
                raise PermissionError(13, "防毒正開著")
            real(a, b)
        with mock.patch.object(os, "replace", replace):
            store.ingest(beats(1, 2), "phone")
        self.assertEqual(len(refused), 3)
        self.assertEqual(json.loads(self.state.read_text(encoding="utf-8"))["counts"], {"heart_rate": 2})

    def test_save_refused_for_good_keeps_collecting(self):
        store = hc_receiver.Store(self.root)
        with mock.patch.object(atomic_swap, "swap", side_effect=PermissionError(13, "防毒一直開著")):
            self.assertEqual(store.ingest(beats(1, 2), "phone")["added"], {"heart_rate": 2})
        self.assertIn("沒存成", self.said.getvalue())
        self.assertFalse(self.state.exists())
        store.ingest(beats(3), "phone")                            # 下一次收到資料，連上次的一起存回去
        self.assertEqual(hc_receiver.Store(self.root).ingest(beats(1, 2, 3), "phone")["added"], {})

    def test_many_senders_at_once_while_another_program_reads(self):
        class Handler(hc_receiver.Handler):
            store = hc_receiver.Store(self.root)
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close); self.addCleanup(server.shutdown)
        stop, codes = self.root / "stop", []
        reader = subprocess.Popen([sys.executable, "-X", "utf8", __file__, "--child", str(self.state), str(stop)],
                                  stdout=subprocess.PIPE, text=True, encoding="utf-8")
        self.assertEqual(reader.stdout.readline().strip(), "ready")

        def send(who):
            for i in range(10):
                body = json.dumps(beats(*range(i * 5, i * 5 + 10), 1000 + who * 100 + i)).encode()      # 前十筆大家都送，最後一筆只有自己有
                req = urllib.request.Request(f"http://127.0.0.1:{server.server_port}/", data=body, method="POST")
                with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=20) as r:
                    codes.append(r.status)
        ts = [threading.Thread(target=send, args=(w,)) for w in range(5)]
        [t.start() for t in ts]; [t.join() for t in ts]
        stop.write_text("", encoding="utf-8")
        report = json.loads(reader.communicate(timeout=30)[0])
        self.assertEqual(codes, [200] * 50)
        self.assertGreater(report["whole"], 5, report)
        self.assertEqual(report["half"], 0, report)
        times = [r["time"] for r in self.lines()]
        self.assertEqual((len(times), len(set(times))), (55 + 50, 55 + 50))     # 沒有漏、也沒有重複
        saved = json.loads(self.state.read_text(encoding="utf-8"))
        self.assertEqual((len(saved["seen"]), saved["payloads_received"]), (105, 50))


if __name__ == "__main__":
    if sys.argv[1:2] == ["--child"]:
        child_reader(*sys.argv[2:])
    else:
        unittest.main(verbosity=1)
