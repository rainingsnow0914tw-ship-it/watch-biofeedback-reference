"""watch_puller 存檔和記設定：本機比較完整的不會被蓋掉、鑰匙不會被洗掉、壞了真的會重來。
不連網、不碰真的手機，全部在暫存資料夾裡。跑：python -X utf8 test_watch_puller_safe_copy.py"""
import tempfile
import threading
import unittest
import json
import os
import time
import io
import urllib.error
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

import atomic_swap
import safe_settings
import watch_puller


class WatchPullerSafeCopyTest(unittest.TestCase):
    def quiet(self, fn, *args, **kwargs):
        with redirect_stdout(io.StringIO()):
            return fn(*args, **kwargs)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.old_root = watch_puller.ROOT
        self.old_get = watch_puller._get
        watch_puller.ROOT = Path(self.temp.name) / "手錶橋接"
        watch_puller.ROOT.mkdir()
        self.path = watch_puller.ROOT / "2026-10-01.jsonl"

    def tearDown(self):
        watch_puller.ROOT = self.old_root
        watch_puller._get = self.old_get
        self.temp.cleanup()

    def test_shorter_phone_prefix_cannot_erase_verified_watch_tail(self):
        self.path.write_bytes(b'{"a":1}\n{"b":2}\n')
        watch_puller._get = lambda *args, **kwargs: b'{"a":1}\n'
        self.assertEqual(self.quiet(watch_puller.pull_day, "phone", "2026-10-01"), self.path)
        self.assertEqual(self.path.read_bytes(), b'{"a":1}\n{"b":2}\n')

    def test_longer_phone_prefix_extends_local_file(self):
        self.path.write_bytes(b'{"a":1}\n')
        watch_puller._get = lambda *args, **kwargs: b'{"a":1}\n{"b":2}\n'
        self.assertEqual(self.quiet(watch_puller.pull_day, "phone", "2026-10-01"), self.path)
        self.assertEqual(self.path.read_bytes(), b'{"a":1}\n{"b":2}\n')

    def test_divergence_is_reported_without_overwrite(self):
        self.path.write_bytes(b'{"a":1}\n')
        watch_puller._get = lambda *args, **kwargs: b'{"x":9}\n'
        self.assertIsNone(self.quiet(watch_puller.pull_day, "phone", "2026-10-01"))
        self.assertEqual(self.path.read_bytes(), b'{"a":1}\n')

    def test_a_phone_that_has_no_data_yet_does_not_sound_like_a_failure(self):
        """手機 App 剛裝好、手錶還沒送過資料，手機會回 404。那代表接通了，不能說得像沒接通；真的連不上才講原因。"""
        def said(error):
            def get(ip, path, **kwargs):
                if path == "/status":
                    return b'{"files":[]}'
                raise error
            watch_puller._get = get
            out = io.StringIO()
            with redirect_stdout(out):
                self.assertIsNone(watch_puller.pull_day("phone", "2026-10-01"))
            return out.getvalue()
        empty = said(urllib.error.HTTPError("http://phone/day", 404, "Not Found", {}, None))
        self.assertIn("手機接通了", empty)
        self.assertNotIn("抓不到", empty)
        self.assertIn("抓不到 2026-10-01：<urlopen error timed out>", said(urllib.error.URLError("timed out")))

    def test_same_size_hole_is_repaired_only_from_valid_phone_jsonl(self):
        clean = b'{"a":1}\n'
        broken = b'\x00' * len(clean)
        self.path.write_bytes(broken)
        watch_puller._get = lambda *args, **kwargs: clean
        self.assertEqual(self.quiet(watch_puller.pull_day, "phone", "2026-10-01",
                                    allow_valid_refresh=True), self.path)
        self.assertEqual(self.path.read_bytes(), clean)
        backup = watch_puller.ROOT.parent / "備份" / "同大小修補" / self.path.name
        self.assertEqual(backup.read_bytes(), broken)

    def test_catch_up_notices_newer_same_size_phone_file(self):
        clean = b'{"a":1}\n'
        self.path.write_bytes(b'\x00' * len(clean))
        os.utime(self.path, (1000, 1000))
        status = json.dumps({"now": int(time.time() * 1000),
                             "files": [{"day": "2026-10-01", "bytes": len(clean),
                                        "modified": int(time.time() * 1000)}]}).encode()
        watch_puller._get = lambda ip, path, **kwargs: status if path == "/status" else clean
        self.assertEqual(self.quiet(watch_puller.catch_up, "phone"), 1)
        self.assertEqual(self.path.read_bytes(), clean)

    def test_repair_blocked_once_is_done_next_round(self):
        """修補空洞那一刻檔案剛好被別的程式開著：這一輪沒修成，下一輪要修得好，不能從此卡死。"""
        clean, broken = b'{"a":1}\n', b'\x00' * 8
        longer = clean + b'{"b":2}\n'
        for phone in (clean, longer):                    # 同大小的洞、手機又往下長的洞，兩條路都要
            with self.subTest(phone=phone):
                self.path.write_bytes(broken)
                watch_puller._get = lambda *args, **kwargs: phone
                with mock.patch.object(atomic_swap, "swap", side_effect=PermissionError(13, "別的程式正開著")):
                    self.assertIsNone(self.quiet(watch_puller.pull_day, "phone", "2026-10-01", allow_valid_refresh=True))
                self.assertEqual(self.path.read_bytes(), broken)
                self.assertEqual(self.quiet(watch_puller.pull_day, "phone", "2026-10-01", allow_valid_refresh=True), self.path)
                self.assertEqual(self.path.read_bytes(), phone)
        self.assertEqual([p.name for p in watch_puller.ROOT.iterdir()], [self.path.name])

    def test_two_pullers_filling_in_at_the_same_moment(self):
        """常駐的那支和手動跑的 --once 同時補同一天：兩邊都看到同樣的舊檔、都要補同一段。結果只能是手機那一份，不能多一段。"""
        old, new = b'{"a":1}\n', b'{"a":1}\n{"b":2}\n{"c":3}\n'
        watch_puller._get = lambda *args, **kwargs: new
        real = Path.read_bytes
        for _ in range(20):
            self.path.write_bytes(old)
            both_read = threading.Barrier(2)

            def read_bytes(p):
                got = real(p)
                if p == self.path:
                    both_read.wait(10)                 # 等另一邊也讀完舊檔才放行：每一次都真的撞在一起
                return got
            with mock.patch.object(Path, "read_bytes", read_bytes), redirect_stdout(io.StringIO()):
                ts = [threading.Thread(target=watch_puller.pull_day, args=("phone", "2026-10-01")) for _ in range(2)]
                [t.start() for t in ts]; [t.join() for t in ts]
            self.assertEqual(self.path.read_bytes(), new)

    def test_someone_reading_never_sees_the_file_shrink(self):
        """當天的檔一直在長，另一條執行緒一直讀它：只准看到越來越長，不准看到清空重寫的那一下。"""
        block = b'{"pad":"' + b"x" * 990 + b'"}\n'
        self.path.write_bytes(block * 2000)               # 約 2 MB
        stop, shrank, sizes = threading.Event(), [], [0]

        def reader():
            while not stop.is_set():
                n = len(self.path.read_bytes())
                shrank.append((sizes[-1], n)) if n < sizes[-1] else sizes.append(n)
        t = threading.Thread(target=reader); t.start()
        try:
            for more in range(1, 61):
                watch_puller._get = lambda *args, **kwargs: block * (2000 + more)
                self.assertEqual(self.quiet(watch_puller.pull_day, "phone", "2026-10-01"), self.path)
        finally:
            stop.set(); t.join()
        self.assertGreater(len(sizes), 10, "讀的那條沒讀到幾次，等於沒測到")
        self.assertEqual(shrank, [])
        self.assertEqual(self.path.read_bytes(), block * 2060)


class WatchPullerSettingsTest(unittest.TestCase):
    """手機的位址和鑰匙放在同一個檔裡。記新位址的那一刻剛好讀不到，鑰匙不准跟著不見。"""
    SAVED = {"ip": "192.0.2.50", "token": "假鑰匙", "serial": "假序號"}

    def setUp(self):
        t = tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup)
        root = Path(t.name) / "手錶橋接"; root.mkdir()
        self.path = root / "puller_config.json"
        self.path.write_text(json.dumps(self.SAVED, ensure_ascii=False), encoding="utf-8")
        for name, value in (("ROOT", root), ("CONFIG", self.path), ("_local_prefixes", lambda: ["192.0.2"])):
            p = mock.patch.object(watch_puller, name, value); p.start(); self.addCleanup(p.stop)

    def saved(self):
        return json.loads(self.path.read_text(encoding="utf-8"))

    def look(self, at, then=lambda: None):
        """去找手機，手機在 at。then 是「剛認出它、正要記下來」那一刻發生的事。"""
        def ours(ip, timeout=2.0):
            if ip != at:
                return False
            then()
            return True
        with mock.patch.object(watch_puller, "_ours", ours), mock.patch.object(watch_puller, "_alive", lambda ip, timeout=2.0: ip == at), \
                mock.patch.object(watch_puller, "_accepts", ours), redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            return watch_puller.find_phone()

    def test_looking_through_a_network_says_so_and_takes_seconds(self):
        """以前一個一個敲、一個字都不印：一個網段一分半鐘，看的人和代裝的 AI 都當成卡死。"""
        import time
        def slow_door(ip, timeout=2.0):
            time.sleep(0.05)                    # 254 個依序敲就是 12 秒多
            return ip == "192.0.2.200"
        out, t0 = io.StringIO(), time.time()
        with mock.patch.object(watch_puller, "_ours", lambda ip, timeout=2.0: False), mock.patch.object(watch_puller, "_alive", slow_door), \
                mock.patch.object(watch_puller, "_accepts", lambda ip: True), redirect_stdout(out):
            self.assertEqual(watch_puller.find_phone(), "192.0.2.200")
        self.assertLess(time.time() - t0, 6)
        self.assertIn("正在 192.0.2.x 這個網段找手機", out.getvalue())

    def test_the_key_is_only_shown_to_doors_that_opened(self):
        """鑰匙是用沒加密的 HTTP 送的。網段上沒開 8788 的兩百多台，不該每一台都收到一次。"""
        shown = []
        with mock.patch.object(watch_puller, "_ours", lambda ip, timeout=2.0: False), \
                mock.patch.object(watch_puller, "_alive", lambda ip, timeout=2.0: ip in ("192.0.2.7", "192.0.2.9")), \
                mock.patch.object(watch_puller, "_accepts", lambda ip: shown.append(ip) or ip == "192.0.2.9"), redirect_stdout(io.StringIO()):
            self.assertEqual(watch_puller.find_phone(), "192.0.2.9")
        self.assertEqual(shown, ["192.0.2.7", "192.0.2.9"])

    def test_no_key_yet_is_said_before_anything_is_written(self):
        """還沒填鑰匙就跑：以前先跑金絲雀、建資料夾、寫一筆日誌，才說找不到鑰匙。"""
        def no_key():
            raise SystemExit("找不到存取權杖。（測試）")
        def canary():
            ran.append(1)
            raise AssertionError("還沒看鑰匙在不在，就先跑了金絲雀")
        ran, before = [], sorted(p.name for p in self.path.parent.iterdir())
        with mock.patch.object(watch_puller, "run_canary", canary), mock.patch.object(watch_puller, "_token", no_key), \
                mock.patch("sys.argv", ["watch_puller.py", "--once"]), redirect_stdout(io.StringIO()):
            with self.assertRaises(SystemExit) as e:
                watch_puller.main()
        self.assertIn("找不到存取權杖", str(e.exception))
        self.assertEqual(ran, [])
        self.assertEqual(sorted(p.name for p in self.path.parent.iterdir()), before)

    def test_new_address_changes_nothing_but_the_address(self):
        self.assertEqual(self.look("192.0.2.3"), "192.0.2.3")
        self.assertEqual(self.saved(), {**self.SAVED, "ip": "192.0.2.3"})

    def test_config_broken_at_that_moment_is_left_alone(self):
        for broken in ('{"ip": "192.0.2.50", "token": "假鑰'.encode("utf-8"), b""):
            with self.subTest(broken=broken):
                self.path.write_text(json.dumps(self.SAVED), encoding="utf-8")
                self.assertEqual(self.look("192.0.2.3", then=lambda: self.path.write_bytes(broken)), "192.0.2.3")   # 手機照樣找到
                self.assertEqual(self.path.read_bytes(), broken)

    def test_config_unreadable_for_a_moment_keeps_the_known_phone(self):
        self.assertEqual(self.look("192.0.2.50"), "192.0.2.50")
        with mock.patch.object(Path, "read_text", side_effect=PermissionError(13, "別的程式正開著")):
            self.assertEqual(self.look("192.0.2.50"), "192.0.2.50")
            with redirect_stderr(io.StringIO()):
                self.assertEqual(watch_puller._token(), "假鑰匙")

    def test_unreadable_config_never_falls_back_to_another_apps_key(self):
        """這支的設定檔讀不到，旁邊還有另一支 App 的設定檔：不准拿別人的鑰匙去敲門。"""
        other = self.path.parent.parent / "puller_config.json"
        other.write_text(json.dumps({"token": "別支 App 的鑰匙"}), encoding="utf-8")
        with mock.patch.object(watch_puller, "__file__", str(self.path.parent.parent.parent / "x" / "bridge" / "w.py")):
            self.path.write_bytes(b'{"token": "')
            with self.assertRaises(safe_settings.Unreadable):
                watch_puller._token()

    def run_once(self, at_wifi_or_usb):
        """跑一輪主迴圈，手機不在記住的位址上。at_wifi_or_usb 是「手機在哪」回的網址。回印出來的字。"""
        import 手機在哪
        out = io.StringIO()
        with mock.patch.object(watch_puller, "find_phone", lambda: None), \
                mock.patch.object(watch_puller, "run_canary", lambda: (True, "")), \
                mock.patch.object(watch_puller, "VERDICT_LOG", self.path.parent / "log.jsonl"), \
                mock.patch.object(手機在哪, "找手機", lambda port: (at_wifi_or_usb, "USB 隧道")), \
                mock.patch.object(手機在哪, "診斷", lambda: "（診斷）"), \
                mock.patch("sys.argv", ["watch_puller.py", "--once"]), redirect_stdout(out):
            watch_puller.main()
        return out.getvalue()

    def test_wrong_key_is_not_reported_as_nobody_home(self):
        """網址通、有人應，可是不認鑰匙（401）：要說鑰匙不對，不能當成接上了，也不能說沒人應。"""
        def refused(ip, path, timeout=30.0):
            raise urllib.error.HTTPError(ip + path, 401, "no", {}, None)
        with mock.patch.object(watch_puller, "_get", refused), mock.patch.object(watch_puller, "_rejected", set()):
            said = self.run_once("http://127.0.0.1:18788")
        self.assertIn("不認這把鑰匙", said)
        self.assertNotIn("改走", said)
        self.assertNotIn("沒人應", said)

    def test_really_nobody_home(self):
        with mock.patch.object(watch_puller, "_rejected", set()):
            said = self.run_once(None)
        self.assertIn("沒人應", said)
        self.assertIn("（診斷）", said)

    def test_first_address_creates_the_config(self):
        self.path.unlink()
        self.assertEqual(self.look("192.0.2.3"), "192.0.2.3")
        self.assertEqual(self.saved(), {"ip": "192.0.2.3"})


@unittest.skipUnless(os.name == "nt", "「只准跑一份」的鎖是 Windows 的")
class RunForeverTest(unittest.TestCase):
    def test_really_starts_over_after_a_crash(self):
        """用真的鎖（換一個自己的名字）。主迴圈壞兩次，第三次好了：要真的跑到第三次，不能被自己的鎖擋在外面。"""
        runs = []

        def main():
            runs.append(1)
            if len(runs) < 3:
                raise RuntimeError("這一輪壞了")
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(watch_puller, "main", main), \
                mock.patch.object(watch_puller, "LOCK", f"測試-{os.getpid()}"), \
                mock.patch.object(watch_puller, "ROOT", Path(d)), \
                mock.patch.object(watch_puller, "VERDICT_LOG", Path(d) / "log.jsonl"), \
                mock.patch.object(watch_puller.time, "sleep", lambda s: None), redirect_stdout(io.StringIO()):
            watch_puller.run_forever()
            crashes = (Path(d) / "log.jsonl").read_text(encoding="utf-8").splitlines()
        self.assertEqual((len(runs), len(crashes)), (3, 2))


if __name__ == "__main__":
    unittest.main()
