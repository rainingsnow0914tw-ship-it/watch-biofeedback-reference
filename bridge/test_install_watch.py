# -*- coding: utf-8 -*-
"""install_watch.sh：真的用 bash 跑整支腳本，adb 和錶都是假的（照劇本回話、記下每一條指令），不碰真的裝置。

Windows 上要用 Git Bash 跑，才測得到「路徑被偷改」那個坑；找不到就跳過並說明。
跑：python -X utf8 test_install_watch.py（約一分鐘）"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import 裝置

HERE = Path(__file__).resolve().parent
WINDOWS = os.name == "nt"

OLD = "1767000000000 裝好了 ✅"                      # 錶上留著的、上一次更新的結果
START = "1767323100000 收到手機送來的更新，開始接收"
READY = "1767323280000 已跳出安裝確認，等人按"
FAILED = "1767323280000 沒裝成（status=4 INSTALL_FAILED）"
DONE = "1767323290000 裝好了 ✅"

FAKE_ADB = '''import json, sys, pathlib
d = pathlib.Path(__file__).parent; a = sys.argv[1:]
with (d / "adb_calls.jsonl").open("a", encoding="utf-8") as f: f.write(json.dumps(a, ensure_ascii=False) + "\\n")
if "push" in a: sys.exit(int((d / "push_code").read_text()))
if "am" in a: sys.stdout.buffer.write((d / "am_says").read_bytes())
if "logcat" in a and "-d" in a: sys.stdout.buffer.write((d / "phone_log").read_bytes())
'''
FAKE_CALL_PHONE = '''import json, sys, pathlib
d = pathlib.Path(__file__).parent; p = d / "script.json"; script = json.loads(p.read_text(encoding="utf-8"))
now = script.pop(0) if len(script) > 1 else script[0]      # 劇本念完就一直回最後一句
p.write_text(json.dumps(script), encoding="utf-8")
with (d / "asked").open("a") as f: f.write("1")
if now is None: print("失敗：連不到手機 8788", file=sys.stderr); sys.exit(1)
sys.stdout.buffer.write(json.dumps({"ok": True, "cmd": "status", "watches": [
    {"ok": False, "error": "no_reply"}, {"ok": True, "update_last": now, "version_code": 141}]}, ensure_ascii=False, indent=1).encode("utf-8"))
'''


BASH = 裝置.find_sh() if WINDOWS else shutil.which("bash")


@unittest.skipUnless(BASH, "找不到 bash（Windows 請裝 Git for Windows）")
class InstallWatchTest(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup)
        self.dir = Path(t.name)
        self.apk = self.dir / "my app.apk"                       # 有空白的檔名也要行
        self.apk.write_bytes(b"apk")
        for name in ("install_watch.sh", "adb_path.sh"):
            (self.dir / name).write_bytes((HERE / name).read_bytes().replace(b"\r\n", b"\n"))
        self.put("fake_adb.py", FAKE_ADB); self.put("call_phone.py", FAKE_CALL_PHONE)
        self.put("push_code", "0"); self.put("am_says", "Starting: Intent { ... }\n"); self.put("phone_log", "I WatchUpdate: 開始送 12900 KB 給 Watch（1234）\n")
        if WINDOWS:
            self.adb = self.put("adb.cmd", f'@echo off\r\n"{sys.executable}" "%~dp0fake_adb.py" %*\r\n')
        else:
            self.adb = self.put("adb", f'#!/bin/sh\nexec "{sys.executable}" "$(dirname "$0")/fake_adb.py" "$@"\n')
            self.adb.chmod(0o755)

    def put(self, name, text):
        p = self.dir / name; p.write_bytes(text.encode("utf-8")); return p

    def go(self, watch, apk=None, wait=60, adb=None):
        """watch 是錶每次被問到時回的話，None 是問不到。回（結束碼, 印出來的字）。
        wait 是最多等幾秒：有結果就會馬上收工，所以平常給寬一點，電腦忙的時候才不會亂紅；要測「時間到了」的才給短的。"""
        self.put("script.json", json.dumps(watch, ensure_ascii=False))
        # LOCALAPPDATA 換成暫存資料夾：就算腳本寫錯，也找不到這台電腦上真的 adb
        r = subprocess.run([BASH, "install_watch.sh", str(apk or self.apk)], cwd=self.dir, capture_output=True, timeout=90,
                           env={**os.environ, "LOCALAPPDATA": str(self.dir), "PHONE_SERIAL": "FAKE", "PYTHON": sys.executable,
                                "WAIT_SECONDS": str(wait), "POLL_SECONDS": "0.1", "SETTLE_SECONDS": "0", "ADB": str(adb or self.adb)})
        return r.returncode, r.stdout.decode("utf-8", "replace") + r.stderr.decode("utf-8", "replace")

    def calls(self, word):
        f = self.dir / "adb_calls.jsonl"
        return [c for c in map(json.loads, f.read_text(encoding="utf-8").splitlines()) if word in c] if f.exists() else []

    # ── 坑一：路徑 ──
    def test_paths_reach_adb_the_way_it_understands(self):
        self.go([OLD, READY])
        _, serial, _, local, remote = self.calls("push")[0]
        self.assertEqual(serial, "FAKE")
        self.assertEqual(remote, "/sdcard/Android/data/com.example.watchbridge/files/watch-update.apk")
        self.assertTrue(Path(local).is_file(), f"adb 收到的電腦路徑打不開：{local}")

    @unittest.skipUnless(WINDOWS, "這種寫法只有 Git Bash 有")
    def test_apk_given_as_a_git_bash_path(self):
        """在 Git Bash 裡按 Tab 補出來的是 /c/Users/…：手機那邊的路徑不准改，電腦這邊的要幫它轉。"""
        drive, rest = os.path.splitdrive(str(self.apk))
        code, out = self.go([OLD, READY], apk=f"/{drive[0].lower()}{rest.replace(os.sep, '/')}")
        self.assertEqual(code, 0, out)
        self.assertTrue(Path(self.calls("push")[0][3]).is_file(), self.calls("push"))

    # ── 坑二：上一次的結果 ──
    def test_last_times_result_is_not_taken_as_this_one(self):
        code, out = self.go([OLD, OLD, OLD, START, START, READY])
        self.assertEqual(code, 0, out)
        self.assertIn("等人按", out)
        self.assertGreaterEqual(len((self.dir / "asked").read_text()), 6, "還沒等到這一次的結果就收工了")

    def test_watch_never_reacts(self):
        code, out = self.go([OLD], wait=4)
        self.assertEqual(code, 3, out)
        self.assertIn("沒有回報這一次的結果", out)
        self.assertNotIn("Installed", out)

    def test_watch_that_could_not_be_asked_before_sending(self):
        """送之前問不到，之後讀到一句「裝好了」：那可能是上一次的，不能拿來說這次成功。"""
        code, out = self.go([None, None, OLD])
        self.assertEqual(code, 3, out)
        self.assertEqual(len(self.calls("push")), 1, "問不到錶還是要照送")
        self.assertNotIn("Installed", out)

    # ── 坑三：還在收 ──
    def test_still_receiving_says_do_not_send_again(self):
        code, out = self.go([OLD, START], wait=4)
        self.assertEqual(code, 3, out)
        self.assertIn("先不要重送", out)

    def test_watch_that_cannot_be_asked_for_a_moment_is_asked_again(self):
        code, out = self.go([OLD, START, None, None, DONE])
        self.assertEqual(code, 0, out)
        self.assertIn("Installed", out)

    def test_a_missing_adb_is_said_not_swapped(self):
        """指定的 adb 不在：說找不到，不准自己換成電腦上的另一支。"""
        code, out = self.go([OLD], adb=self.dir / "no-such-adb")
        self.assertEqual((code, self.calls("push")), (1, []))
        self.assertIn("adb not found", out)

    # ── 真的沒成功 ──
    def test_install_failed(self):
        code, out = self.go([OLD, START, FAILED])
        self.assertEqual(code, 1, out)
        self.assertIn("INSTALL_FAILED", out)

    def test_phone_has_no_watch_does_not_wait_four_minutes(self):
        self.put("phone_log", "W WatchUpdate: 藍牙上沒有連著的錶\n")
        code, out = self.go([OLD])
        self.assertEqual(code, 1, out)
        self.assertEqual(len((self.dir / "asked").read_text()), 1, "手機都說沒有錶了，還去等錶")

    def test_phone_app_is_not_installed(self):
        """am start 找不到 App 時結束碼還是 0，只在字裡面說 Error。"""
        self.put("am_says", "Starting: Intent { ... }\nError type 3\nError: Activity class {x/y} does not exist.\n")
        code, out = self.go([OLD], wait=4)
        self.assertEqual((code, len((self.dir / "asked").read_text())), (1, 1), out)

    def test_push_failed_stops_there(self):
        self.put("push_code", "1")
        code, _ = self.go([OLD])
        self.assertEqual((code, self.calls("am")), (1, []))

    def test_the_words_it_looks_for_are_what_the_apps_say(self):
        """腳本靠 App 寫的字判斷走到哪一步。App 改了一句台詞，這裡不會報錯，只會等滿四分鐘，再說沒有結果。"""
        script = (HERE / "install_watch.sh").read_text(encoding="utf-8")
        src = HERE.parent / "watch-app"
        said = {name: re.sub(r"/\*.*?\*/|//[^\n]*", "", (src / path).read_text(encoding="utf-8"), flags=re.S) for name, path in {      # 註解裡的不算
            "UpdateService": "wear/src/main/java/com/example/watchbridge/UpdateService.kt",
            "Diag": "wear/src/main/java/com/example/watchbridge/Diag.kt",
            "WatchUpdate": "mobile/src/main/java/com/example/watchbridge/phone/WatchUpdate.kt"}.items()}
        for where, words in (("UpdateService", ("開始接收", "收好了", "已跳出", "裝好了")), ("Diag", ("update_last", "version_code")),
                             ("WatchUpdate", ("沒有連著的錶", "送不出去", "沒有 ", "WatchUpdate"))):
            for word in words:
                with self.subTest(app=where, word=word):
                    self.assertIn(word, script)
                    self.assertIn(word, said[where])

    def test_windows_line_endings(self):
        """在 Windows 上從 git 拿下來，換行可能變成 CRLF。Git Bash 要照樣跑得動。"""
        if not WINDOWS:
            self.skipTest("別的系統從 git 拿下來是 LF")
        for script in self.dir.glob("*.sh"):
            script.write_bytes(script.read_bytes().replace(b"\n", b"\r\n"))
        code, out = self.go([OLD, START, READY])
        self.assertEqual(code, 0, out)


if __name__ == "__main__":
    unittest.main(verbosity=1)
