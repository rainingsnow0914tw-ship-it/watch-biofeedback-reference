"""找裝置、守連線的那幾支。adb 全部是假的，不碰任何真的手機或手錶。"""
import contextlib
import io
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import watch_deploy
import watch_notify
import 四條管路
import 手機在哪
import 手錶一亮就收
import 更新前存證
import 照鏡子
import 裝置
import 設定差異
import 連線守望 as guard
import 震動溯源

HERE = Path(__file__).resolve().parent
WATCH = "adb-XXXXXXXXXXX-xxxxxx (2)._adb-tls-connect._tcp"      # 撞名時序號裡會有空格


def done(out="", code=0, err=""):
    return subprocess.CompletedProcess([], code, stdout=out, stderr=err)


class FindTest(unittest.TestCase):
    LIST = ("List of devices attached\n"
            f"{WATCH} device product:p model:SM_R000 device:d\n"
            "AAAA0000 unauthorized usb:1-1\n"
            "BBBB0000 device product:q model:SM-S000 device:e\n")

    def test_a_serial_with_a_space_is_kept_whole(self):
        with patch.object(裝置.subprocess, "run", return_value=done(self.LIST)):
            self.assertEqual((裝置.找("watch"), 裝置.找("phone")), (WATCH, "BBBB0000"))

    def test_not_found_is_an_error_not_an_empty_answer(self):
        with patch.object(裝置.subprocess, "run", return_value=done("List of devices attached\n")):
            with self.assertRaises(裝置.裝置不見了):
                裝置.找("watch")

    def test_a_failed_command_is_not_an_empty_answer(self):
        with patch.object(裝置.subprocess, "run", return_value=done("", 1, "device offline")):
            with self.assertRaisesRegex(裝置.指令失敗, "device offline"):
                裝置.sh(WATCH, "ls")
            self.assertEqual(裝置.sh(WATCH, "ls", 容許失敗=True), "")

    def test_no_adb_on_this_computer_is_said_as_such(self):
        """沒有 adb 的時候說「手錶沒連上」，人會去檢查無線偵錯，查一整天也查不到。"""
        with patch.object(裝置, "ADB", str(HERE / "no-such-adb.exe")):
            with self.assertRaisesRegex(裝置.沒有adb, "找不到 adb"):
                裝置.找("watch")
            self.assertIn("找不到 adb", 四條管路.手錶到電腦()[1])


class NotSeenIsNotNothingTest(unittest.TestCase):
    """「我沒辦法看」跟「我看了，沒有」要分得開：讀失敗要丟例外，不能存成一份空的。"""

    def test_failed_reads_do_not_become_empty_records(self):
        with patch.object(裝置.subprocess, "run", return_value=done("", 1, "device offline")):
            for read in (設定差異.snap, 更新前存證.snap_settings, 震動溯源.pull_history):
                with self.subTest(read=read.__module__), self.assertRaises(裝置.指令失敗):
                    read(WATCH)

    def test_a_check_that_finds_nothing_is_allowed(self):
        with patch.object(裝置.subprocess, "run", return_value=done("", 1)):
            self.assertEqual(更新前存證.sh(WATCH, "pm list packages | grep nothing"), "")

    def test_vibration_history_is_read(self):
        line = ("  01-05 09:00:00.000 | effect | finished | duration: 2000ms | start: x | usage: UNKNOWN | "
                "com.google.android.apps.wearable.settings (uid=1000, x) | y")
        with patch.object(裝置.subprocess, "run", return_value=done(f"{line}\r\n{line}\r\n")):
            self.assertEqual(震動溯源.pull_history(WATCH), [
                {"t": "01-05 09:00:00", "ms": 2000, "usage": "UNKNOWN", "pkg": "com.google.android.apps.wearable.settings"}])


class ManyDevicesTest(unittest.TestCase):
    """手機和手錶常常同時連著。沒有指定要跟誰講話，adb 會直接拒絕。"""

    def test_a_note_for_the_phone_names_the_phone(self):
        sent = []

        def fake(cmd, **_):
            sent.append(cmd)
            return done(FindTest.LIST if "devices" in cmd else "")
        with patch.object(subprocess, "run", side_effect=fake), patch.object(watch_notify.shutil, "which", return_value="adb"):
            self.assertTrue(watch_notify.notify_watch("現在幾點了 6")[0])
            self.assertTrue(watch_notify.notify_phone("有 空格", "it's ok")[0])
        orders = [c for c in sent if "devices" not in c]
        self.assertEqual([c[1:3] for c in orders], [["-s", "BBBB0000"]] * 2)
        self.assertIn("'現在幾點了 6'", orders[0], "有空格的訊息要包單引號，不然後面那截會變成別的參數")
        self.assertIn("'有 空格'", orders[1])
        self.assertEqual(shlex.split(" ".join(orders[1]))[-1], "it's ok", "訊息裡自己有單引號也不能斷掉")

    def test_a_watch_connected_by_address_gets_the_new_build(self):
        """用 connect 連上的錶，序號是 IP:埠，不是 mDNS 的名字。"""
        listing = "List of devices attached\n192.0.2.7:37001 device product:p model:SM_L000 device:d\n"
        with patch.object(裝置.subprocess, "run", return_value=done(listing)):
            self.assertEqual(watch_deploy.watch_serial(), "192.0.2.7:37001")

    def test_waiting_for_the_watch_skips_stale_addresses(self):
        """mDNS 會一直報已經沒人在的位址，連上去只會白等。"""
        found, tried = iter([None, WATCH]), []
        with patch.object(手錶一亮就收, "connected_watch", side_effect=lambda: next(found)), \
                patch.object(手錶一亮就收, "discover_mdns", return_value=["192.0.2.8:40001", "192.0.2.9:40002"]), \
                patch.object(手錶一亮就收, "埠開著", side_effect=lambda ip, port: (ip, port) == ("192.0.2.9", 40002)), \
                patch.object(手錶一亮就收, "adb", side_effect=lambda *a, **_: tried.append(a)), \
                patch.object(手錶一亮就收, "記"), patch.object(手錶一亮就收.time, "sleep"):
            self.assertEqual(手錶一亮就收.等錶(), WATCH)
        self.assertEqual(tried, [("connect", "192.0.2.9:40002")])


@unittest.skipUnless(sys.platform == "win32", "具名互斥鎖是 Windows 的東西")
class OnlyOneCopyTest(unittest.TestCase):
    def test_second_copy_steps_aside_and_the_lock_dies_with_its_owner(self):
        name = f"test-{os.getpid()}-{time.time_ns()}"
        code = f"import sys, 照鏡子; print(照鏡子.獨占({name!r}, 退出=False), flush=True); sys.stdin.read()"
        first = subprocess.Popen([sys.executable, "-X", "utf8", "-B", "-c", code], cwd=HERE, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8")
        self.addCleanup(first.stdout.close)
        self.addCleanup(first.stdin.close)
        self.addCleanup(first.kill)
        self.assertEqual(first.stdout.readline().strip(), "True")
        with tempfile.TemporaryDirectory() as tmp, patch.object(照鏡子, "__file__", str(Path(tmp) / "x.py")):      # 日誌不要寫進倉庫
            self.assertFalse(照鏡子.獨占(name, 退出=False), "已經有一個在跑")
            first.kill()
            first.communicate(timeout=30)
            # 給系統一點時間收拾。在虛擬環境裡，python.exe 只是一個殼，真正在跑的那一支會晚一下才停
            until = time.monotonic() + 10
            while not (free := 照鏡子.獨占(name, 退出=False)) and time.monotonic() < until:
                time.sleep(0.05)
            self.assertTrue(free, "被強制關掉，鎖也要自己放開")


class FourPipesTest(unittest.TestCase):
    def test_a_watch_connected_by_address_is_still_a_watch(self):
        """無線連著的錶，序號有時候是名字、有時候是 IP:5555。"""
        listing = "List of devices attached\n192.0.2.7:5555 device product:p model:SM_L000 device:d\n"
        with patch.object(裝置.subprocess, "run", return_value=done(listing)):
            self.assertEqual(四條管路.手錶到電腦()[0], "✅")
        with patch.object(裝置.subprocess, "run", return_value=done("List of devices attached\n")):
            self.assertEqual(四條管路.手錶到電腦()[0], "🔴")

    def whitelist(self, listing, kinds, listed):
        def fake(cmd, **_):
            if cmd[1] == "devices":
                return done(listing)
            return done(kinds.get(cmd[2], "")) if "characteristics" in cmd[-1] else done("com.example.watchbridge" if cmd[2] in listed else "")
        with patch.object(四條管路.subprocess, "run", side_effect=fake):
            return 四條管路.電池白名單()

    def test_the_device_itself_says_what_it_is(self):
        listing = "List of devices attached\n192.0.2.7:5555\tdevice\nBBBB0000\tdevice\n"
        mark, why = self.whitelist(listing, {"192.0.2.7:5555": "nosdcard,watch"}, {"BBBB0000"})
        self.assertEqual(mark, "🔴")
        self.assertTrue(why.startswith("手錶 不在白名單"), why)

    def test_a_device_we_cannot_ask_is_not_blamed(self):
        mark, why = self.whitelist("List of devices attached\nAAAA0000\tunauthorized\n", {}, set())
        self.assertEqual(mark, "?", why)

    def test_wrong_key_and_server_trouble_are_different(self):
        def answer(code):
            err = 四條管路.urllib.error.HTTPError("http://x", code, "x", None, None)
            self.addCleanup(err.close)
            with patch.object(四條管路.urllib.request, "urlopen", side_effect=err):
                return 四條管路._談("http://x", "/status", "k")[1]
        self.assertIn("鑰匙不對", answer(401))
        self.assertNotIn("鑰匙不對", answer(500))

    def test_a_config_we_cannot_read_is_not_a_wrong_key(self):
        """設定檔剛好讀不到，就拿空的鑰匙去問，手機會拒絕，畫面上就變成「鑰匙不對」：人跑去換一把好好的鑰匙。"""
        out, asked = io.StringIO(), []
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "puller_config.json").write_text('{"token": "abc', encoding="utf-8")
            with patch.object(四條管路, "橋", Path(tmp)), patch.object(手機在哪, "找手機", return_value=("http://phone", "Wi-Fi")), \
                    patch.object(四條管路.urllib.request, "urlopen", side_effect=lambda *a, **k: asked.append(a)), \
                    patch.object(四條管路, "手錶到電腦", return_value=("✅", "")), \
                    patch.object(四條管路, "電池白名單", return_value=("✅", "")), contextlib.redirect_stdout(out):
                四條管路.main()
        self.assertEqual(asked, [], "沒有鑰匙就不要去敲門")
        self.assertEqual(out.getvalue().count("puller_config.json 讀不到"), 3)

    def test_one_pipe_failing_does_not_hide_the_others(self):
        out = io.StringIO()
        with patch.object(四條管路, "手錶到手機", side_effect=FileNotFoundError("puller_config.json")), \
                patch.object(四條管路, "手機到電腦", return_value=("✅", "Wi-Fi 直達")), \
                patch.object(四條管路, "三星到手機", return_value=("✅", "")), \
                patch.object(四條管路, "手錶到電腦", return_value=("✅", "")), \
                patch.object(四條管路, "電池白名單", return_value=("✅", "")), contextlib.redirect_stdout(out):
            四條管路.main()
        self.assertIn("查不到：FileNotFoundError", out.getvalue())
        self.assertIn("Wi-Fi 直達", out.getvalue())


class WhereIsShTest(unittest.TestCase):
    """跑 .sh 的 sh。從 Git Bash 裡面試永遠找得到，要從外面（工作排程器）試才算數。"""

    @unittest.skipUnless(os.name == "nt", "其他系統本來就有 sh")
    def test_only_git_is_on_the_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            for f in ("Git/cmd/git.exe", "Git/bin/sh.exe", "Git/bin/bash.exe", "system32/bash.exe"):
                (Path(tmp) / f).parent.mkdir(parents=True, exist_ok=True)
                (Path(tmp) / f).write_bytes(b"")
            with patch.dict(os.environ, {"PATH": os.pathsep.join([f"{tmp}\\system32", f"{tmp}\\Git\\cmd"])}):
                self.assertEqual(Path(裝置.find_sh()), (Path(tmp) / "Git/bin/sh.exe").resolve())
            with patch.dict(os.environ, {"PATH": f"{tmp}\\system32"}):
                self.assertIsNone(裝置.find_sh(), "只有 WSL 的 bash，等於沒有")

    @unittest.skipUnless(裝置.find_sh(), "這台沒有 sh")
    def test_really_runs_one(self):
        """真的跑一支：資料夾有空格、檔名是中文、印中文、照原樣回結束碼。"""
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / "my scripts" / "試試看.sh"
            script.parent.mkdir()
            script.write_bytes('echo "收到 $1"; ls; echo 原因 >&2; exit 7\n'.encode("utf-8"))
            r = 裝置.run_sh(script, "兩個 字")
            self.assertEqual((r.returncode, r.stdout, r.stderr), (7, "收到 兩個 字\n試試看.sh\n", "原因\n"))
            # 卡住的是它開出去的程式（平常是 adb）：到時間就不等了，那一支也要真的停掉
            beat = Path(tmp) / "beat"
            child = f"import pathlib, time\nfor i in range(400): pathlib.Path({beat.as_posix()!r}).write_text(str(i)); time.sleep(0.1)"
            (Path(tmp) / "child.py").write_text(child, encoding="utf-8")
            script.write_bytes(f"X=$('{Path(sys.executable).as_posix()}' ../child.py)\n".encode("utf-8"))
            t0 = time.monotonic()
            r = 裝置.run_sh(script, timeout=2)
            self.assertEqual(r.returncode, 124)
            self.assertLess(time.monotonic() - t0, 20)
            self.assertIn("還沒結束", r.stderr)
            last = beat.read_text()
            time.sleep(0.6)
            self.assertEqual(beat.read_text(), last, "它開出去的那支還在背景跑")

    def test_cannot_start_it_is_an_answer_not_a_crash(self):
        with patch.object(裝置, "find_sh", return_value="sh.exe"), patch.object(subprocess, "Popen", side_effect=PermissionError("拒絕存取")):
            r = 裝置.run_sh(Path("a.sh"))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("拒絕存取", r.stderr)

    def test_nobody_calls_sh_on_their_own(self):
        here = Path(裝置.__file__).parent
        own = [f.name for f in here.glob("*.py") if not f.name.startswith("test_") and re.search(r"""\[\s*["'](?:ba)?sh["']""", f.read_text(encoding="utf-8"))]
        self.assertEqual(own, [], "請改用 裝置.run_sh")


class GuardTest(unittest.TestCase):
    """斷線守望：自己救得回來不出聲，救不回來才出聲，沒設定就不要假裝在守。"""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.log = Path(tmp.name) / "log.jsonl"
        self.calls = []
        self.hook("notify.ps1")
        for name, value in (("LOG", self.log), ("WATCH_BT", "XX:XX(Public")):
            p = patch.object(guard, name, value)
            p.start()
            self.addCleanup(p.stop)
        p = patch.object(guard, "phone", return_value="BBBB0000")
        p.start()
        self.addCleanup(p.stop)

    def hook(self, program):
        p = patch.dict(os.environ, {"WATCH_NOTICE_HOOK": program})
        p.start()
        self.addCleanup(p.stop)

    def run_check(self, bluetooth, rescue=0, notify=0):
        def fake(cmd, **_):
            self.calls.append(cmd)
            if cmd[0] in ("powershell", "say.exe"):
                return done(code=notify)
            return done(f"  XX:XX(Public) {bluetooth}\n")
        out = io.StringIO()
        with patch.object(guard.subprocess, "run", side_effect=fake), contextlib.redirect_stdout(out), \
                (patch.object(裝置, "run_sh", return_value=done("過程", rescue, "原因")) if rescue is not None else contextlib.nullcontext()):
            guard.check()
        return out.getvalue(), json.loads(self.log.read_text(encoding="utf-8").splitlines()[-1])

    def told(self):
        return [c for c in self.calls if c[0] in ("powershell", "say.exe")]

    def test_connected_says_nothing(self):
        _, row = self.run_check("ACL BR/EDR:Y")
        self.assertEqual((row["state"], len(self.calls)), ("ok", 1))
        self.assertIn("XX:XX(Public", self.calls[0][-1])

    def test_rescued_is_logged_but_quiet(self):
        _, row = self.run_check("ACL BR/EDR:N", rescue=0)
        self.assertEqual((row["state"], self.told()), ("recovered", []))

    def test_failed_rescue_speaks_up(self):
        _, row = self.run_check("ACL BR/EDR:N", rescue=1)
        cmd, = self.told()
        self.assertEqual((row["state"], row["told"]), ("failed", True))
        self.assertEqual(cmd[cmd.index("-File") + 1], "notify.ps1")
        self.assertIn("斷線", cmd[cmd.index("-Title") + 1])

    def test_no_sh_on_this_computer_still_speaks_up(self):
        """救不救得回來是一回事，人一定要知道。以前叫不到 sh 就整段炸掉，那一輪什麼都沒說。"""
        with patch.object(裝置, "find_sh", return_value=None):
            out, row = self.run_check("ACL BR/EDR:N", rescue=None)
        self.assertEqual((row["state"], row["told"]), ("failed", True))
        self.assertIn("Git for Windows", out)
        self.assertIn("Git for Windows", row["out"])

    def test_notice_that_was_not_sent_is_not_logged_as_sent(self):
        out, row = self.run_check("ACL BR/EDR:N", rescue=1, notify=1)
        self.assertFalse(row["told"])
        self.assertIn("沒跑成功", out)
        self.hook("")
        out, row = self.run_check("ACL BR/EDR:N", rescue=1)
        self.assertFalse(row["told"])
        self.assertIn("WATCH_NOTICE_HOOK", out)

    def test_watch_missing_from_the_list_is_unknown_not_fine(self):
        _, row = self.run_check("（別的東西）")
        self.assertEqual(row["state"], "unknown")

    def test_without_the_setting_it_refuses_to_run(self):
        """沒設定時 grep 空字串會對到第一行，每次都回「問不到」，看起來像有在守。"""
        with patch.object(guard, "WATCH_BT", ""), patch.object(guard, "check") as check, \
                patch.object(guard.sys, "argv", ["連線守望.py", "--once"]):
            with self.assertRaisesRegex(SystemExit, "WATCH_BLUETOOTH_MATCH"):
                guard.main()
        check.assert_not_called()


if __name__ == "__main__":
    unittest.main()
