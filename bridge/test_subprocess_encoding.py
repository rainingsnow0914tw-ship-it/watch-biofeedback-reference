# -*- coding: utf-8 -*-
"""中文進得來、出得去：叫外部程式（adb 那些）拿文字回來要寫明編碼，自己印的字別人也要讀得懂。

進來：手機連不上時，adb 把 Windows 的中文錯誤訊息用 UTF-8 印出來。沒寫編碼，Python 就照系統的編碼去解；
繁體中文的 Windows 是 cp950，當場解不開，紀錄檔被解碼錯誤洗版，真正的原因反而看不到。
出去：輸出接到別的程式的時候，Windows 也是改用系統的編碼，原因寫在 utf8_output.py。
兩種都是寫的人自己在視窗裡測不出來的。所以這裡一半用看的（在哪一國的電腦都有效），一半真的跑一次。
跑：python -X utf8 test_subprocess_encoding.py"""
import ast
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
EVERY = sorted(HERE.glob("*.py"))
SCRIPTS = [f for f in EVERY if not f.name.startswith("test_") and '\nif __name__ == "__main__":' in f.read_text(encoding="utf-8")]
ADB_SAYS = "cannot connect to 192.0.2.9:5555: 無法連線，因為目標電腦拒絕連線。 (10061)\n"


def calls_without_encoding(source: str) -> list[int]:
    """回哪幾行叫了外部程式、要文字、卻沒寫 encoding。"""
    bad = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Call) and getattr(node.func, "attr", "") in ("run", "Popen", "check_output"):
            given = {k.arg: k.value for k in node.keywords}
            wants_text = any(getattr(given.get(k), "value", False) is True for k in ("text", "universal_newlines"))
            if wants_text and "encoding" not in given:
                bad.append(node.lineno)
    return bad


def without_utf8_mode() -> dict:
    """環境變數裡要是已經叫 Python 用 UTF-8，就看不出問題了，先拿掉。"""
    return {k: v for k, v in os.environ.items() if k not in ("PYTHONUTF8", "PYTHONIOENCODING")}


class SubprocessEncodingTest(unittest.TestCase):
    def test_the_checker_itself_can_see_a_bad_call(self):
        self.assertEqual(calls_without_encoding("import subprocess\nsubprocess.run(['adb'], text=True)\n"), [2])
        self.assertEqual(calls_without_encoding("subprocess.run(['adb'], text=True, encoding='utf-8')"), [])

    def test_every_call_says_which_encoding(self):
        for f in EVERY:
            with self.subTest(file=f.name):
                self.assertEqual(calls_without_encoding(f.read_text(encoding="utf-8")), [])

    def test_every_script_prints_in_utf8(self):
        """新加的一支忘了開，自己在視窗裡跑是好的，被 AI 助手或排程接走才會壞。"""
        self.assertGreater(len(SCRIPTS), 40)
        for f in SCRIPTS:
            with self.subTest(file=f.name):
                self.assertIn("utf8_output.on()", f.read_text(encoding="utf-8"))

    def test_adb_error_in_chinese_does_not_break_the_puller(self):
        """真的跑：假的 adb 用 UTF-8 吐中文錯誤，hc_puller 在「系統編碼」底下去接。"""
        plain = subprocess.run([sys.executable, "-X", "utf8=0", "-c", "import locale; print(locale.getpreferredencoding(False))"],
                               capture_output=True, text=True, encoding="utf-8", env=without_utf8_mode()).stdout.strip()
        try:
            ADB_SAYS.encode("utf-8").decode(plain)
            self.skipTest(f"這台電腦的系統編碼是 {plain}，解得開這句，遇不到這個問題")
        except UnicodeDecodeError:
            pass
        with tempfile.TemporaryDirectory() as d:
            talk = Path(d) / "talk.py"
            talk.write_text(f"import sys; sys.stdout.buffer.write({ADB_SAYS.encode('utf-8')!r}); sys.exit(1)", encoding="utf-8")
            if os.name == "nt":
                adb = Path(d) / "adb.cmd"
                adb.write_text(f'@"{sys.executable}" "{talk}" %*\r\n', encoding="mbcs")
            else:
                adb = Path(d) / "adb"
                adb.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{talk}" "$@"\n', encoding="utf-8")
                adb.chmod(0o755)
            code = ("import sys; sys.path.insert(0, sys.argv[1]); import hc_puller; from pathlib import Path\n"
                    "hc_puller.ADB = Path(sys.argv[2])\n"
                    "r = hc_puller._adb('connect', '192.0.2.9:5555')\n"
                    "sys.stdout.buffer.write((r.stdout or '').encode('utf-8'))")
            r = subprocess.run([sys.executable, "-X", "utf8=0", "-B", "-c", code, str(HERE), str(adb)], capture_output=True, timeout=60,
                               env=without_utf8_mode())
        self.assertEqual(r.stdout.decode("utf-8").replace("\r\n", "\n"), ADB_SAYS)
        self.assertNotIn(b"UnicodeDecodeError", r.stderr)

    def test_help_works_when_the_output_goes_to_another_program(self):
        """AI 助手或別的程式來跑的時候，輸出是接到管子的，Windows 會改用系統編碼。假裝這台是英文 Windows，每一支的說明都要印得出來。"""
        for name in ("call_phone.py", "hc_puller.py", "hc_receiver.py", "merge_samsung_export.py", "watch_connect.py", "watch_puller.py", "睡眠體溫對照.py"):
            with self.subTest(file=name):
                r = subprocess.run([sys.executable, "-X", "utf8=0", "-B", str(HERE / name), "--help"], capture_output=True, timeout=60,
                                   env={**without_utf8_mode(), "PYTHONIOENCODING": "cp1252"})
                self.assertEqual(r.returncode, 0, r.stderr.decode("utf-8", "replace")[-300:])
                self.assertRegex(r.stdout.decode("utf-8"), "[\u4e00-\u9fff]")

    def test_what_went_wrong_is_readable_too(self):
        """失敗的訊息走 stderr。只換 stdout 的話，偏偏是出錯的時候看不懂。假裝這台是英文 Windows，故意給錯的參數真的跑。"""
        for name, arg, word in (("今日報告.py", "2027-13-01", "看不懂"), ("hrv.py", "沒有這個.jsonl", "沒有這個檔")):
            with self.subTest(file=name):
                r = subprocess.run([sys.executable, "-X", "utf8=0", "-B", str(HERE / name), arg], capture_output=True, timeout=60,
                                   env={**without_utf8_mode(), "PYTHONIOENCODING": "cp1252"})
                self.assertNotEqual(r.returncode, 0)
                self.assertIn(word, r.stderr.decode("utf-8", "replace"))

    def test_canary_result_is_readable(self):
        """金絲雀是另外開的一個 Python。它說的話會存進判斷日誌，存成亂碼就等於沒記。真的跑一次。"""
        code = ("import sys; sys.path.insert(0, sys.argv[1]); import watch_puller\n"
                "ok, msg = watch_puller.run_canary(); sys.stdout.buffer.write(f'{ok} {msg}'.encode('utf-8'))")
        r = subprocess.run([sys.executable, "-X", "utf8=0", "-B", "-c", code, str(HERE)], capture_output=True, timeout=120, env=without_utf8_mode())
        said = r.stdout.decode("utf-8")
        self.assertTrue(said.startswith("True "), said + r.stderr.decode("utf-8", "replace"))
        self.assertNotIn("\ufffd", said)
        self.assertRegex(said, "[\u4e00-\u9fff]")        # 真的有中文，不是剛好一句英文


if __name__ == "__main__":
    unittest.main(verbosity=1)
