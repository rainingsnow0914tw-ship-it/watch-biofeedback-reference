"""hc_puller：不搶人家正在用的畫面、設定檔的鑰匙不會被洗掉。
假的 adb、暫存的設定檔，不碰真的手機、不連網。跑：python -X utf8 test_hc_puller_guard.py"""
import io
import json
import os
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout, suppress
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import atomic_swap
import hc_puller


class HcForegroundGuardTest(unittest.TestCase):
    def setUp(self):
        self.old_run = hc_puller.subprocess.run
        self.old_foreground = hc_puller.前台
        self.old_can = hc_puller.可以動前台
        self.old_journal = hc_puller.延後紀錄
        self.old_deferred = hc_puller._延後過
        self.old_adb = hc_puller.ADB
        self.old_sleep = hc_puller.time.sleep
        self.temp = tempfile.TemporaryDirectory()
        hc_puller.延後紀錄 = Path(self.temp.name) / "deferred.jsonl"
        hc_puller._延後過 = set()
        hc_puller.ADB = Path(self.temp.name) / "adb.exe"
        hc_puller.ADB.write_bytes(b"stub")
        # 平常當成「剛剛才接過 adb」，要測重接的那幾條自己改
        for d, values in ((hc_puller._接adb, {"t": time.time()}), (hc_puller._延後起, {}), (hc_puller._延後喊過, {})):
            p = mock.patch.dict(d, values, clear=True); p.start(); self.addCleanup(p.stop)

    def tearDown(self):
        hc_puller.subprocess.run = self.old_run
        hc_puller.前台 = self.old_foreground
        hc_puller.可以動前台 = self.old_can
        hc_puller.延後紀錄 = self.old_journal
        hc_puller._延後過 = self.old_deferred
        hc_puller.ADB = self.old_adb
        hc_puller.time.sleep = self.old_sleep
        self.temp.cleanup()

    def test_adb_failure_is_unknown_foreground_not_screen_off(self):
        hc_puller.subprocess.run = lambda *args, **kwargs: SimpleNamespace(
            returncode=1, stdout="", stderr="device not found")
        self.assertEqual(hc_puller.前台(), (True, None))

    def test_deferred_receipt_waits_until_command_succeeds(self):
        hc_puller.前台 = lambda: (True, "com.example.someones.game")
        with redirect_stdout(io.StringIO()):
            self.assertFalse(hc_puller.可以動前台("叫醒 HC"))
            self.assertFalse(hc_puller.可以動前台("叫醒 HC"))
        rows = [json.loads(x) for x in hc_puller.延後紀錄.read_text(encoding="utf-8").splitlines()]
        self.assertEqual([r["狀態"] for r in rows], ["延後"])
        hc_puller.前台 = lambda: (False, None)
        self.assertTrue(hc_puller.可以動前台("叫醒 HC"))
        self.assertIn("叫醒 HC", hc_puller._延後過)
        with redirect_stdout(io.StringIO()):
            hc_puller.完成延後("叫醒 HC")
        rows = [json.loads(x) for x in hc_puller.延後紀錄.read_text(encoding="utf-8").splitlines()]
        self.assertEqual([r["狀態"] for r in rows], ["延後", "補做"])

    def test_failed_adb_wake_does_not_claim_success(self):
        hc_puller.可以動前台 = lambda action: True
        hc_puller._延後過.add("叫醒 HC")
        hc_puller.subprocess.run = lambda *args, **kwargs: SimpleNamespace(
            returncode=1, stdout="", stderr="device not found")
        self.assertFalse(hc_puller.wake_app())
        self.assertIn("叫醒 HC", hc_puller._延後過)
        self.assertFalse(hc_puller.延後紀錄.exists())

    def test_failed_restart_launch_never_taps_screen(self):
        hc_puller.可以動前台 = lambda action: True
        calls = []
        def failed_run(*args, **kwargs):
            calls.append(args)
            return SimpleNamespace(returncode=1, stdout=b"", stderr=b"device not found")
        hc_puller.subprocess.run = failed_run
        hc_puller.time.sleep = lambda seconds: self.fail("must not wait or tap after failed launch")
        self.assertFalse(hc_puller.restart_local_server())
        self.assertEqual(len(calls), 1)


    def test_restart_stops_if_foreground_changes_between_taps(self):
        hc_puller.可以動前台 = lambda action: True
        seen = iter([(True, hc_puller.HCWEBHOOK),
                     (True, hc_puller.HCWEBHOOK),
                     (True, "com.example.someones.game")])
        hc_puller.前台 = lambda: next(seen)
        commands = []

        def run(*args, **kwargs):
            commands.append(args[0])
            return SimpleNamespace(returncode=0, stdout=b"", stderr=b"")

        hc_puller.subprocess.run = run
        hc_puller.time.sleep = lambda seconds: None
        self.assertFalse(hc_puller.restart_local_server())
        taps = [cmd for cmd in commands if "input" in cmd]
        self.assertEqual(len(taps), 1)

    def phone_showing(self, app, listening=True):
        """假的手機：前台是 app。回傳它收到的每一條 adb 指令。"""
        commands = []

        def run(cmd, **kwargs):
            commands.append(cmd)
            out = ""
            if "dumpsys power" in cmd[-1]:
                out = f"mWakefulness=Awake\n  mFocusedApp=ActivityRecord{{1 u0 {app}/.Main t1}}\n"
            elif cmd[-1] == "ss -ltn" and listening:
                out = "LISTEN 0 50 *:8787 *:*\n"
            return SimpleNamespace(returncode=0, stdout=out, stderr="")
        hc_puller.subprocess.run = run
        hc_puller.time.sleep = lambda seconds: None
        return commands

    def test_restart_never_covers_the_app_in_use(self):
        """8787 拒絕連線要重開 HC，可是人正在用別的 App：只記延後，一條會改變畫面的指令都不准送。"""
        commands = self.phone_showing("com.example.someones.game")
        with redirect_stdout(io.StringIO()), mock.patch.object(hc_puller, "DATA_DIR", Path(self.temp.name)), \
                mock.patch.object(hc_puller, "fetch", lambda *a, **k: (None, "連不到手機（[WinError 10061] 拒絕連線）")):
            self.assertFalse(hc_puller.pull_once(None, "192.0.2.50", 2))
        self.assertEqual([c for c in commands if "am" in c or "input" in c], [])
        self.assertIn("重開 HC 伺服器", hc_puller._延後過)      # 記著，之後每一輪都會再試

    def test_restart_still_works_from_the_home_screen(self):
        commands = self.phone_showing(hc_puller.LAUNCHER)
        with redirect_stdout(io.StringIO()):
            self.assertTrue(hc_puller.restart_local_server())
        self.assertEqual([c[5] for c in commands if "am" in c], ["force-stop", "start"])

    def test_long_delay_is_written_down_where_people_look(self):
        """延後太久要寫進 收集中斷.txt，而且同一件事兩小時內只寫一次。"""
        with redirect_stdout(io.StringIO()), mock.patch.object(hc_puller, "DATA_DIR", Path(self.temp.name)), \
                mock.patch.dict(hc_puller._延後起, {"叫醒 HC": 0.0}, clear=True), mock.patch.dict(hc_puller._延後喊過, clear=True):
            for _ in range(3):
                hc_puller.喊救命("叫醒 HC", "某個 App")
        self.assertEqual(len((Path(self.temp.name) / "收集中斷.txt").read_text(encoding="utf-8").splitlines()), 1)


    # ── adb 斷了自己接 ──
    PHONE = "192.0.2.50:5555"

    def reconnect(self, connect, listed="offline"):
        """假的 adb：名單上手機那一行是 listed，斷開之後那一行就不見。connect 是接的時候它回的話。回（結果, 印的字, 收到的指令）。"""
        state, commands = {"phone": listed}, []

        def run(cmd, **kwargs):
            cmd = cmd[1:]; commands.append(cmd); out = ""
            if cmd[0] == "devices":
                out = "List of devices attached\nOTHER000\tdevice\n" + (f"{self.PHONE}\t{state['phone']}\n" if state["phone"] else "")
            elif cmd[0] == "disconnect":
                state["phone"] = ""
            elif cmd[0] == "connect":
                out = "already connected to " + cmd[1] if state["phone"] == "offline" else connect
                if out.startswith("connected"):
                    state["phone"] = "device"
            elif cmd[-1] == "ro.serialno":
                out = "FAKE\n"
            return SimpleNamespace(returncode=0, stdout=out, stderr="")
        hc_puller.subprocess.run = run
        said = io.StringIO()
        with redirect_stdout(said), mock.patch.dict(os.environ, {"PHONE_SERIAL": "FAKE"}), mock.patch.dict(hc_puller._目標快取), \
                mock.patch("手機在哪.手機位址候選", return_value=[]), mock.patch.object(hc_puller, "watch_bridge_ip_hint", return_value="192.0.2.50"), \
                mock.patch.object(hc_puller, "load_config", return_value={}):
            return hc_puller.reconnect_adb(), said.getvalue(), commands

    def test_dead_entry_is_dropped_before_connecting_again(self):
        """名單上是 offline 的，直接接只會回 already connected，永遠好不了。只斷那一個，別的裝置不碰。"""
        got, said, commands = self.reconnect(f"connected to {self.PHONE}")
        self.assertEqual(got, self.PHONE, said)
        self.assertEqual([c for c in commands if c[0] in ("disconnect", "kill-server")], [["disconnect", self.PHONE]])

    def test_says_why_it_could_not_connect(self):
        got, said, _ = self.reconnect(f"cannot connect to {self.PHONE}: 無法連線，因為目標電腦拒絕連線。 (10061)", listed="")
        self.assertIsNone(got)
        self.assertIn(self.PHONE, said)
        self.assertIn("10061", said)
        self.assertIn("adb tcpip 5555", said, "手機重開過，要插線才救得了；這裡一直試也沒用，要講")
        got, said, _ = self.reconnect(f"failed to connect to {self.PHONE}", listed="")
        self.assertNotIn("tcpip", said, "別種原因不要叫人去插線")

    def test_unknown_foreground_reconnects_then_asks_again(self):
        """網路拉得到、只有 adb 斷掉：以前沒有人去接，三星健康就一直延後下去。"""
        answers, tried = iter([(True, None), (True, hc_puller.LAUNCHER), (True, None)]), []
        hc_puller.前台 = lambda: next(answers)
        hc_puller._接adb["t"] = 0.0
        with redirect_stdout(io.StringIO()), mock.patch.object(hc_puller, "reconnect_adb", lambda: tried.append(1) or self.PHONE), \
                mock.patch.object(hc_puller, "DATA_DIR", Path(self.temp.name)):
            self.assertTrue(hc_puller.可以動前台("叫醒 Samsung Health"))
            self.assertFalse(hc_puller.可以動前台("叫醒 Samsung Health"), "還是問不到，就當成有人在用")
        self.assertEqual(len(tried), 1, "十分鐘內不要一直接")

    def test_getting_better_by_itself_resets_the_clock(self):
        """自己恢復的也要歸零，不然過幾天會報出根本沒有的「已延後五十小時」。也不能說成是我們補做的。"""
        hc_puller._延後過 = {"叫醒 HC", "重開 HC 伺服器"}
        hc_puller._延後起.update({"叫醒 HC": 1.0, "重開 HC 伺服器": 1.0})
        store = SimpleNamespace(ingest=lambda payload, host: {"added": {}, "duplicates": 0})
        with redirect_stdout(io.StringIO()), mock.patch.object(hc_puller, "fetch", lambda *a, **k: ({}, "ok")), mock.patch.object(hc_puller, "daily_snapshot", lambda: None):
            self.assertTrue(hc_puller.pull_once(store, "192.0.2.50", 2))
        self.assertEqual((hc_puller._延後過, hc_puller._延後起), (set(), {}))
        self.assertFalse(hc_puller.延後紀錄.exists())


class HcSettingsTest(unittest.TestCase):
    """手機位址和鑰匙在同一個檔裡。換位址只准動位址，讀不到就一個字都不寫。"""
    SAVED = {"host": "192.0.2.50", "token": "假鑰匙", "別的": 1}

    def setUp(self):
        t = tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup)
        self.dir = Path(t.name)
        self.path = self.dir / "puller_config.json"
        self.write(self.SAVED)
        self.swap("CONFIG_FILE", self.path)
        self.swap("WATCH_CONFIG_FILE", self.dir / "還沒有這個檔.json")
        self.swap("DATA_DIR", self.dir)
        self.swap("Store", lambda: None)
        self.swap("newest_data_age_minutes", lambda: None)
        self.swap("open_tunnel", lambda port=8787: False)
        self.swap("adb_wifi_ip", lambda: None)
        self.out = io.StringIO()

    def swap(self, name, value):
        p = mock.patch.object(hc_puller, name, value); p.start(); self.addCleanup(p.stop)

    def write(self, cfg):
        self.path.write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")

    def saved(self):
        return json.loads(self.path.read_text(encoding="utf-8"))

    def run_rounds(self, host, pull, rounds=1, token=None):
        """跑主迴圈幾輪就停。pull(第幾輪, 位址, 鑰匙) 決定那一輪拉不拉得到。"""
        seen, slept, real_sleep = [], [], hc_puller.time.sleep

        def pull_once(store, host, days, port=8787, token=None, **kwargs):
            seen.append((host, token))
            return pull(len(seen), host, token)

        def nap(seconds):
            if seconds < 1:                       # 換檔被擋時自己等的那一下，不是主迴圈的休息
                return real_sleep(0)
            slept.append(seconds)
            if len(slept) >= rounds:
                raise KeyboardInterrupt
        self.swap("pull_once", pull_once)
        with mock.patch.object(hc_puller.time, "sleep", nap), redirect_stdout(self.out), redirect_stderr(self.out), \
                suppress(KeyboardInterrupt):
            hc_puller.run(host, 10, 2, 8787, False, token)
        return seen

    def once(self, host="192.0.2.51"):
        self.swap("pull_once", lambda *a, **k: True)
        with redirect_stdout(self.out), redirect_stderr(self.out):
            return hc_puller.run(host, 10, 2, 8787, True)

    def test_new_address_keeps_every_other_key(self):
        self.assertEqual(self.once(), 0)
        self.assertEqual(self.saved(), {**self.SAVED, "host": "192.0.2.51"})

    def test_broken_config_is_never_overwritten(self):
        for text in ('{"host": "192.0.2.50", "token": "假鑰', "", '["不是一份設定"]'):
            with self.subTest(text=text):
                self.path.write_bytes(text.encode("utf-8"))
                self.assertEqual(self.once(), 0)
                self.assertEqual(self.path.read_bytes(), text.encode("utf-8"))
        self.assertIn("沒存成", self.out.getvalue())

    def test_new_address_does_not_bring_back_an_old_key(self):
        """跑到一半有人換了鑰匙，這一輪又剛好換位址：新鑰匙要留著。"""
        def pull(n, host, token):
            self.write({**self.SAVED, "token": "剛換的新鑰匙"})
            return True
        self.run_rounds("192.0.2.51", pull)
        self.assertEqual(self.saved(), {**self.SAVED, "host": "192.0.2.51", "token": "剛換的新鑰匙"})

    def test_address_found_again_while_the_config_is_half_written(self):
        broken = b'{"host": "192.0.2.50", "tok'
        self.swap("recovery_host_candidates", lambda current: ["192.0.2.51"])

        def pull(n, host, token):
            self.path.write_bytes(broken)
            return host == "192.0.2.51"
        self.run_rounds("192.0.2.50", pull)
        self.assertEqual(self.path.read_bytes(), broken)

    def test_save_blocked_this_round_is_done_next_round(self):
        real, blocked = atomic_swap.swap, [1]

        def swap(*a, **k):
            if blocked:
                blocked.pop()
                raise PermissionError(13, "別的程式正開著")
            return real(*a, **k)
        states = []
        with mock.patch.object(atomic_swap, "swap", swap):
            self.run_rounds("192.0.2.51", lambda *a: states.append(self.saved()["host"]) or True, rounds=3)
        self.assertEqual(states, ["192.0.2.50", "192.0.2.50", "192.0.2.51"])      # 第一輪沒存成，第二輪補存
        self.assertEqual(self.saved(), {**self.SAVED, "host": "192.0.2.51"})

    def test_key_unreadable_at_startup_is_picked_up_later(self):
        """啟動那一下設定檔剛好讀不到：第一輪沒有鑰匙，之後要自己補讀到，不能要人重開程式。"""
        self.path.write_bytes(b'{"tok')

        def pull(n, host, token):
            self.write(self.SAVED)                  # 第一輪拉完，檔案好了
            return token == "假鑰匙"
        seen = self.run_rounds("192.0.2.50", pull, rounds=2)
        self.assertEqual((seen[0][1], seen[-1][1]), (None, "假鑰匙"))

    def test_token_option_only_changes_the_token(self):
        self.swap("run", lambda *a: 0)
        with mock.patch.object(sys, "argv", ["hc_puller.py", "--once", "--token", "新鑰匙"]), \
                redirect_stdout(self.out), self.assertRaises(SystemExit):
            hc_puller.main()
        self.assertEqual(self.saved(), {**self.SAVED, "token": "新鑰匙"})

    def test_fresh_data_forgets_the_postponed_wake_up(self):
        for age, left in ((5.0, set()), (None, {"叫醒 Samsung Health"})):
            with self.subTest(age=age), mock.patch.object(hc_puller, "_延後過", {"叫醒 Samsung Health"}):
                self.swap("newest_data_age_minutes", lambda: age)
                self.run_rounds("192.0.2.50", lambda n, host, token: True)
                self.assertEqual(hc_puller._延後過, left, "沒有資料不等於資料是新的")

    def test_alert_says_whether_it_really_made_a_sound(self):
        with redirect_stdout(self.out):
            hc_puller.alert_human()
        self.assertIn("沒有出聲", self.out.getvalue())
        self.assertIn("連續 3 次拉不到手機", (self.dir / "收集中斷.txt").read_text(encoding="utf-8"))
        for code, words in ((0, "出聲提醒了"), (1, "沒有出聲")):
            out = io.StringIO()
            with redirect_stdout(out), mock.patch.dict(os.environ, {"WATCH_NOTICE_HOOK": "hook.ps1"}), \
                    mock.patch.object(hc_puller.subprocess, "run", lambda *a, **k: SimpleNamespace(returncode=code)):
                hc_puller.alert_human()
            self.assertIn(words, out.getvalue())


if __name__ == "__main__":
    unittest.main()
