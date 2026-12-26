# -*- coding: utf-8 -*-
"""引導安裝腳本（setup_phone_watch.ps1）：真的用 PowerShell 跑，adb、gradle 都是假的，不碰真的手機和手錶。

它會替使用者代開權限。要不要讓手機知道人在哪裡，是使用者要決定的事，不能順手開好再告訴他。
裝好之後它也會替人打開 App。打開的要是會開始收資料的那一頁。
跑：python -X utf8 test_setup_script.py"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPT = HERE / "setup_phone_watch.ps1"
STAND_IN = "watch-app/wear/src/main/java/com/samsung/android/service/health/tracking/data/TrackerUserProfile.kt"

FAKE_ADB = """import json, pathlib, sys
with (pathlib.Path(__file__).parent / "calls.jsonl").open("a", encoding="utf-8") as f: f.write(json.dumps(sys.argv[1:]) + "\\n")
if sys.argv[1:] == ["devices"]: print("List of devices attached\\nBBBB0000\\tdevice\\n")
if sys.argv[1:2] == ["connect"]: print("connected to " + sys.argv[2])
"""


@unittest.skipUnless(shutil.which("powershell"), "這支腳本是 Windows PowerShell 的")
class SetupScriptTest(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(t.cleanup)
        self.dir = Path(t.name)
        for d in ("tools", "watch-app", "bin", "Sdk/platforms"):
            (self.dir / d).mkdir(parents=True)
        # 找 Java 那一段跟這裡要測的無關，而且每台電腦裝的不一樣，換成「有 21」
        text = SCRIPT.read_bytes().decode("utf-8-sig")
        head, tail = text.split("function JavaMajor($jh) {", 1)
        text = head + "function JavaMajor($jh) { return 21 }\r\nfunction Unused($jh) {" + tail
        (self.dir / "tools" / SCRIPT.name).write_bytes(text.encode("utf-8-sig"))
        (self.dir / "bin" / "fake_adb.py").write_text(FAKE_ADB, encoding="utf-8")
        (self.dir / "bin" / "adb.cmd").write_text(f'@"{sys.executable}" "%~dp0fake_adb.py" %*\r\n', encoding="utf-8")
        (self.dir / "watch-app" / "gradlew.bat").write_text("@exit /b 0\r\n", encoding="utf-8")
        self.before = self.files()

    def files(self):
        return sorted(p.relative_to(self.dir).as_posix() for p in (self.dir / "watch-app").rglob("*"))

    def run_script(self, *args, answers="", with_adb=True):
        system = Path(os.environ["SystemRoot"]) / "System32"
        folders = ((self.dir / "bin",) if with_adb else ()) + (system, system / "WindowsPowerShell/v1.0")
        env = {**{k: v for k, v in os.environ.items() if k.upper() not in ("PATH", "ANDROID_HOME", "ANDROID_SDK_ROOT", "ADB")},
               "PATH": os.pathsep.join(map(str, folders)),
               "ANDROID_HOME": str(self.dir / "Sdk"), "JAVA_HOME": str(self.dir), "LOCALAPPDATA": str(self.dir)}      # 這台電腦上真的 adb 一支都找不到
        r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(self.dir / "tools" / SCRIPT.name), *args],
                           input=answers.encode(), capture_output=True, env=env, timeout=170)
        log = self.dir / "bin" / "calls.jsonl"
        calls = [json.loads(x) for x in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []
        return r.returncode, r.stdout + r.stderr, calls

    def granted(self, calls):
        return {c[-1].rsplit(".", 1)[-1] for c in calls if "grant" in c}

    def test_check_only_really_only_checks(self):
        code, out, calls = self.run_script("-CheckOnly")
        self.assertEqual(code, 0, out)
        self.assertEqual(calls, [["devices"]])
        self.assertEqual(self.files(), self.before, "說好只檢查，卻寫了檔")

    def test_check_only_without_adb_says_so_in_plain_words(self):
        """會跑 -CheckOnly 的，正是什麼都還沒裝的人。沒有 adb 時要講缺什麼，不能噴一段 PowerShell 的紅字。"""
        code, out, calls = self.run_script("-CheckOnly", with_adb=False)
        text = out.decode("utf-8", "replace") + out.decode("mbcs", "replace")
        self.assertEqual(code, 0, text)
        self.assertEqual(calls, [])
        for red in ("BadExpression", "FullyQualifiedErrorId", "CategoryInfo"):
            self.assertNotIn(red, text)
        self.assertIn("adb", text)

    def test_location_is_opened_only_after_a_yes(self):
        for answer, opened in (("n", set()), ("y", {"ACCESS_COARSE_LOCATION", "ACCESS_FINE_LOCATION"})):
            with self.subTest(answer=answer):
                (self.dir / "bin" / "calls.jsonl").unlink(missing_ok=True)
                code, out, calls = self.run_script("-PhoneOnly", answers=f"\r\n{answer}\r\n")
                self.assertEqual(code, 0, out)
                got = self.granted(calls)
                self.assertEqual({p for p in got if "LOCATION" in p}, opened)
                self.assertLessEqual({"POST_NOTIFICATIONS", "RECORD_AUDIO"}, got, "其他該代開的還是要開")

    def opened(self, calls):
        """叫 App 打開的那幾次：（哪一台, 打開哪一頁）。"""
        self.assertEqual([c for c in calls if "monkey" in c], [], "monkey 是從所有圖示裡隨便挑一個來開")
        return [(c[1], c[-1]) for c in calls if c[2:5] == ["shell", "am", "start"]]

    def test_opens_the_page_that_starts_collecting(self):
        """手機的 App 有兩個圖示、錶的有九個，只有一個會開始收資料。開錯了，畫面上一樣寫「裝好、打開了」，資料卻永遠不會來。"""
        code, out, calls = self.run_script("-PhoneOnly", answers="\r\nn\r\n")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.opened(calls), [("BBBB0000", "com.example.watchbridge/.phone.MainActivity")])

        (self.dir / "bin" / "calls.jsonl").unlink()
        libs = self.dir / "watch-app" / "wear" / "libs"
        libs.mkdir(parents=True)
        (libs / "made-up.aar").touch()
        code, out, calls = self.run_script("-WatchOnly", answers="PAIR-HERE\r\n000000\r\nWATCH-HERE\r\n")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.opened(calls), [("WATCH-HERE", "com.example.watchbridge/.MainActivity")])

        app = HERE.parent / "watch-app"
        for page, starts in (("mobile/src/main/java/com/example/watchbridge/phone/MainActivity.kt", "BridgeServer.start(this)"),
                             ("wear/src/main/java/com/example/watchbridge/MainActivity.kt", "CollectorService.start(this)")):
            self.assertIn(starts, (app / page).read_text(encoding="utf-8"), "會開始收資料的不是這一頁了，腳本要跟著改")

    def test_the_stand_in_file_is_enough_for_the_watch(self):
        """沒有三星帳號的人，照 FOR-AI.md 放兩個頂替的小檔就編得過。腳本不認得的話會說「編不過」，然後跳過手錶。"""
        self.assertIn(f"`{STAND_IN}`", (HERE.parent / "FOR-AI.md").read_text(encoding="utf-8"), "說明書叫人放的位置，跟這裡測的不一樣")
        f = self.dir / STAND_IN
        f.parent.mkdir(parents=True)
        f.touch()
        code, out, calls = self.run_script("-WatchOnly", answers="PAIR-HERE\r\n000000\r\nWATCH-HERE\r\n")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.opened(calls), [("WATCH-HERE", "com.example.watchbridge/.MainActivity")])

    def test_saved_so_that_the_old_powershell_can_read_it(self):
        """沒有 BOM 的中文 .ps1，PowerShell 5.1 會讀成亂碼，連語法都壞掉。"""
        self.assertTrue(SCRIPT.read_bytes().startswith(b"\xef\xbb\xbf"))


if __name__ == "__main__":
    unittest.main()
