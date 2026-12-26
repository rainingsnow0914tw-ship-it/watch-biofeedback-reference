# -*- coding: utf-8 -*-
"""改手機位址：兩個設定檔一起改，只動那一格，讀不到就不寫。設定檔放在暫存資料夾，位址和鑰匙是編的。
跑：python -X utf8 test_change_phone_address.py"""
import contextlib
import importlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

tool = importlib.import_module("改手機位址")
OLD, NEW = "192.0.2.5", "192.0.2.77"


class ChangeAddressTest(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.watch, self.health = Path(t.name) / "watch.json", Path(t.name) / "health.json"
        p = mock.patch.object(tool, "FILES", [(self.watch, "ip", "手錶"), (self.health, "host", "健康")])
        p.start()
        self.addCleanup(p.stop)

    def run_it(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = tool.main(list(args))
        return code, out.getvalue()

    def both(self):
        self.watch.write_text(json.dumps({"ip": OLD, "token": "watch-key", "serial": "S"}), encoding="utf-8")
        self.health.write_text(json.dumps({"host": OLD, "token": "health-key"}), encoding="utf-8")

    def test_only_the_address_changes(self):
        self.both()
        self.assertEqual(self.run_it(NEW)[0], 0)
        self.assertEqual(json.loads(self.watch.read_text(encoding="utf-8")), {"ip": NEW, "token": "watch-key", "serial": "S"})
        self.assertEqual(json.loads(self.health.read_text(encoding="utf-8")), {"host": NEW, "token": "health-key"})

    def test_a_config_that_cannot_be_read_is_left_alone(self):
        self.both()
        half = b'{"ip": "192.0.2.5", "tok'
        self.watch.write_bytes(half)
        code, said = self.run_it(NEW)
        self.assertEqual((code, self.watch.read_bytes()), (1, half))
        self.assertIn("沒改成", said)
        self.assertEqual(json.loads(self.health.read_text(encoding="utf-8"))["host"], NEW, "一個壞了，另一個照改")

    def test_a_config_that_was_never_there_is_not_created(self):
        """只有一條管線的人，另一個檔本來就不存在。憑空生一個只有位址、沒有鑰匙的檔，之後會一直被拒絕。"""
        self.assertEqual(self.run_it(NEW)[0], 0)
        self.assertFalse(self.watch.exists() or self.health.exists())

    def test_the_placeholder_is_not_an_address(self):
        self.both()
        code, said = self.run_it("192.168.x.x")
        self.assertEqual(code, 1)
        self.assertIn("不是一個位址", said)
        self.assertEqual(json.loads(self.watch.read_text(encoding="utf-8"))["ip"], OLD)

    def test_without_an_address_it_only_shows(self):
        self.both()
        code, said = self.run_it()
        self.assertEqual((code, said.count(OLD)), (0, 2))
        self.assertNotIn("key", said, "鑰匙不可以印出來")


if __name__ == "__main__":
    unittest.main()
