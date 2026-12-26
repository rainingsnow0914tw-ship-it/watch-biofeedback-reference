# -*- coding: utf-8 -*-
"""叫人的那一段：每一支叫法都一樣，沒叫到要講沒叫到。通知程式是暫存資料夾裡的假腳本，不會真的響。
跑：python -X utf8 test_notice.py"""
import contextlib
import io
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import notice

HERE = Path(__file__).resolve().parent


class NoticeTest(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(t.cleanup)
        self.dir = Path(t.name)

    def send(self, hook, **kw):
        out = io.StringIO()
        with patch.dict(os.environ, {"WATCH_NOTICE_HOOK": str(hook)}), contextlib.redirect_stdout(out):
            return notice.send("手錶 斷線了", "要有人去按「連接」", **kw), out.getvalue()

    @unittest.skipUnless(sys.platform == "win32", "PowerShell 腳本這一種是 Windows 的東西")
    def test_a_powershell_script_really_gets_title_and_body(self):
        """真的叫 PowerShell 跑。有空格、有中文、有引號，都要一個字不差地到它手上。"""
        hook = self.dir / "my notice.ps1"
        hook.write_text('param([string]$Title, [string]$Body)\n[IO.File]::WriteAllText("$PSScriptRoot\\got.txt", "$Title|$Body")\n', encoding="utf-8-sig")
        ok, said = self.send(hook, timeout=90)
        self.assertTrue(ok, said)
        self.assertEqual((self.dir / "got.txt").read_text(encoding="utf-8"), "手錶 斷線了|要有人去按「連接」")

    def test_other_programs_get_two_arguments(self):
        seen = []
        with patch.object(subprocess, "run", side_effect=lambda cmd, **_: seen.append(cmd) or subprocess.CompletedProcess(cmd, 0)):
            self.assertTrue(self.send("say.exe")[0])
        self.assertEqual(seen, [["say.exe", "手錶 斷線了", "要有人去按「連接」"]])

    def test_not_told_is_said_and_the_words_are_not_lost(self):
        failing = patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 1))
        for name, hook, how in (("沒設定", "", contextlib.nullcontext()), ("程式不在", self.dir / "gone.exe", contextlib.nullcontext()), ("程式失敗", "say.exe", failing)):
            with self.subTest(name), how:
                ok, said = self.send(hook)
                self.assertFalse(ok)
                self.assertIn("手錶 斷線了。要有人去按「連接」", said, "至少要留在畫面和紀錄上")

    def test_nobody_calls_the_hook_on_their_own(self):
        """各叫各的，收到的參數就會不一樣：照一支寫好的腳本，另一支叫它就報錯。"""
        reading = [f.name for f in HERE.glob("*.py") if not f.name.startswith("test_") and re.search(r"environ.*WATCH_NOTICE_HOOK", f.read_text(encoding="utf-8"))]
        self.assertEqual(reading, ["notice.py"])


if __name__ == "__main__":
    unittest.main()
