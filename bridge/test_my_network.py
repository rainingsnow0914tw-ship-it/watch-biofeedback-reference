# -*- coding: utf-8 -*-
"""「我現在在哪個網路」和「在這個網路記過的位址」：記住的錶位址真的用得到，記新的不會把別的地方洗掉。

網路的狀況是假的，但壞法跟真的一樣：看不懂的位址（例如佔位用的 192.168.0.X）會丟 gaierror。
位址一律用說明文件專用的那三段；「什麼算家用區網」在測試裡改成認這三段。
兩支程式同時寫通訊錄那一條，是真的開兩個程序。不連手機、不連錶。跑：python -X utf8 test_my_network.py"""
import contextlib
import importlib
import io
import ipaddress
import json
import os
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import call_phone
import hc_puller
import watch_connect
locate = importlib.import_module("手機在哪")

HOME, HOME_NET = "192.0.2.5", "192.0.2."                 # 這台電腦在家裡的位址
VIRTUAL, VIRTUAL_NET = "198.51.100.1", "198.51.100."     # 虛擬機的那張網卡
ELSEWHERE, ELSEWHERE_NET = "203.0.113.77", "203.0.113."  # 另一個地方的網路
VPN = "10.x"                                             # VPN 發的位址：不是家用區網，內容不重要


def setUpModule():
    for module in (call_phone, locate):
        p = mock.patch.object(module, "HOME_LAN", (HOME_NET, VIRTUAL_NET, ELSEWHERE_NET))
        p.start(); unittest.addModuleCleanup(p.stop)


@contextlib.contextmanager
def network(goes_out_by, cards):
    """假裝這台電腦：往外連會用 goes_out_by 這個位址，全部的網卡有 cards 這些位址。"""
    class Udp:
        def __init__(self, *a): pass
        def __enter__(self): return self
        def __exit__(self, *a): pass
        def close(self): pass
        def getsockname(self): return (goes_out_by, 50000)

        def connect(self, addr):
            try:
                ipaddress.ip_address(addr[0])
            except ValueError:
                raise socket.gaierror(11001, "getaddrinfo failed") from None
    with mock.patch.object(socket, "socket", Udp), \
            mock.patch.object(socket, "getaddrinfo", lambda *a: [(None, None, None, "", (ip, 0)) for ip in cards]):
        yield


class WhereAmITest(unittest.TestCase):
    def test_probe_is_something_the_system_understands(self):
        """用真的 socket 問一次。這一條紅了，代表又有人把佔位用的位址寫進程式裡。"""
        for module in (call_phone, watch_connect, locate):
            with self.subTest(module=module.__name__), socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                try:
                    s.connect((module.PROBE, 9))
                except socket.gaierror as e:
                    self.fail(f"{module.PROBE} 系統看不懂：{e}")
                except OSError:
                    pass          # 沒有網路，不是位址寫錯

    def test_the_card_that_goes_out_comes_first(self):
        """電腦上有虛擬機的網卡，而且排在前面：要用真的接出去的那張去找手機。"""
        for ask in (call_phone._my_prefixes, locate.我的網段, watch_connect.my_prefixes):
            with self.subTest(ask=ask.__module__), network(HOME, [VIRTUAL, HOME]):
                self.assertEqual(ask(), [HOME_NET, VIRTUAL_NET])

    def test_vpn_does_not_hide_the_home_network(self):
        with network(VPN, [VPN, HOME]):
            self.assertEqual(call_phone._my_prefixes(), [HOME_NET])
            self.assertEqual(locate.我的網段(), [HOME_NET])
            self.assertIn(HOME_NET, watch_connect.my_prefixes())

    def test_no_network_at_all(self):
        with network(None, []), mock.patch.object(socket, "getaddrinfo", side_effect=OSError("沒有網路")), \
                mock.patch.object(socket, "socket", side_effect=OSError("沒有網路")):
            self.assertEqual((call_phone._my_prefixes(), locate.我的網段(), watch_connect.my_prefixes()), ([], [], []))

    def test_diagnosis_tells_vpn_from_app(self):
        with network(VPN, [VPN, HOME]):
            self.assertIn("VPN 開著", locate.診斷())
        with network(HOME, [HOME]):
            self.assertIn("app 是不是被系統收掉", locate.診斷())
        with network(None, []):
            self.assertIn("沒有 192.168 開頭的位址", locate.診斷())


class RememberedWatchTest(unittest.TestCase):
    """記住的錶位址，下一次真的拿來用。"""
    def setUp(self):
        t = tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup)
        self.book = Path(t.name) / "手錶位址.json"
        self.asked = []
        for name, value in (("BOOK", self.book), ("adb", lambda *a, **k: ""), ("discover_mdns", lambda: []),
                            ("敲到開", lambda ip, port, seconds=45: "open"), ("say", lambda msg: None),
                            ("try_connect", lambda addr, tries=4: addr),
                            ("ask_watch_ip", lambda wake: self.asked.append(1) or (None, False))):
            p = mock.patch.object(watch_connect, name, value); p.start(); self.addCleanup(p.stop)

    def test_second_time_goes_straight_to_the_remembered_address(self):
        for name, env in (("一般", network(HOME, [HOME])), ("VPN 開著", network(VPN, [VPN, HOME]))):
            with self.subTest(name), env:
                watch_connect.remember("192.0.2.77")
                self.assertEqual(watch_connect.find_and_connect(wake=False), ("192.0.2.77:5555", False))
                self.assertEqual(self.asked, [], "記得位址還跑去走藍牙問，等於沒有記")

    def test_address_from_another_place_is_not_used_here(self):
        watch_connect.remember(ELSEWHERE)
        with network(HOME, [HOME]):
            self.assertEqual(watch_connect.find_and_connect(wake=False), (None, False))
        self.assertEqual(self.asked, [1])


class AddressBookTest(unittest.TestCase):
    """三支都會記位址：記這裡的，不准把別的地方記過的洗掉。"""
    def setUp(self):
        t = tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup)
        self.dir = Path(t.name)
        self.phones, self.watches = self.dir / "手機位址.json", self.dir / "手錶位址.json"
        for module, name, value in ((call_phone, "_ADDR_BOOK", self.phones), (watch_connect, "BOOK", self.watches)):
            p = mock.patch.object(module, name, value); p.start(); self.addCleanup(p.stop)
        self.writers = [("call_phone", self.phones, lambda ip: call_phone._remember(ip.rsplit(".", 1)[0] + ".", ip)),
                        ("手機在哪", self.phones, lambda ip: locate.記住手機位址(ip, self.phones)),
                        ("watch_connect", self.watches, watch_connect.remember)]

    def test_other_places_stay(self):
        for name, book, remember in self.writers:
            with self.subTest(name):
                book.write_text(json.dumps({ELSEWHERE_NET: ELSEWHERE}), encoding="utf-8")
                remember("192.0.2.7")
                got = json.loads(book.read_text(encoding="utf-8"))
                self.assertEqual({k: v for k, v in got.items() if not k.startswith("_")},
                                 {ELSEWHERE_NET: ELSEWHERE, HOME_NET: "192.0.2.7"})

    def test_book_that_cannot_be_read_is_left_alone(self):
        for name, book, remember in self.writers:
            with self.subTest(name), contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                half = b'{"203.0.113.": "203.0.1'
                book.write_bytes(half)
                remember("192.0.2.7")
                self.assertEqual(book.read_bytes(), half)

    def test_two_programs_writing_the_same_book(self):
        """call_phone 和 手機在哪 會寫同一本通訊錄。真的開兩個程序，各記三十個地方，一個都不能少。"""
        code = ("import sys, importlib, pathlib; sys.path.insert(0, sys.argv[1]); book = pathlib.Path(sys.argv[2])\n"
                "import call_phone; locate = importlib.import_module('手機在哪'); call_phone._ADDR_BOOK = book\n"
                "net = '198.18.'; locate.HOME_LAN = net                     # 量測專用的位址，段數夠多\n"
                "for i in range(30):\n"
                "    if sys.argv[3] == 'a': call_phone._remember(f'{net}{i}.', f'{net}{i}.9')\n"
                "    else: locate.記住手機位址(f'{net}{100 + i}.9', book)\n")
        ps = [subprocess.Popen([sys.executable, "-X", "utf8", "-B", "-c", code, str(HERE), str(self.phones), who]) for who in "ab"]
        self.assertEqual([p.wait(timeout=60) for p in ps], [0, 0])
        got = json.loads(self.phones.read_text(encoding="utf-8"))
        self.assertEqual({k for k in got if not k.startswith("_")},
                         {f"198.18.{i}." for i in [*range(30), *range(100, 130)]})


class WhichPhoneTest(unittest.TestCase):
    """接著不只一台 Android：設定檔寫了要哪一台，就只能是那一台。"""
    def setUp(self):
        t = tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup)
        self.config = Path(t.name) / "手錶橋接" / "puller_config.json"
        self.config.parent.mkdir()
        env = mock.patch.dict(os.environ); env.start(); self.addCleanup(env.stop)
        os.environ.pop("PHONE_SERIAL", None)
        listing = "List of devices attached\nTABLET\tdevice\nPHONE\tdevice\n\n"
        for obj, name, value in ((locate, "ROOT", Path(t.name)),
                                 (locate.subprocess, "run", lambda *a, **k: SimpleNamespace(stdout=listing, returncode=0))):
            p = mock.patch.object(obj, name, value); p.start(); self.addCleanup(p.stop)

    def test_the_one_in_the_config(self):
        self.config.write_text(json.dumps({"serial": "PHONE"}), encoding="utf-8")
        self.assertEqual(locate._手機序號(), "PHONE")

    def test_filled_in_once_works_for_both_programs(self):
        """序號只填在設定檔一個地方，hc_puller 也要看得到。環境變數有設的話，兩支都以那個為準。"""
        self.config.write_text(json.dumps({"serial": "PHONE"}), encoding="utf-8")
        with mock.patch.object(hc_puller, "WATCH_CONFIG_FILE", self.config):
            for expected in ("PHONE", "TABLET"):
                with mock.patch.dict(hc_puller._目標快取, {"t": 0.0}):
                    self.assertEqual((locate._手機序號(), hc_puller.adb_target()), (expected, expected))
                os.environ["PHONE_SERIAL"] = "TABLET"

    def test_nobody_said_which_one(self):
        self.assertEqual(locate._手機序號(), "TABLET")

    def test_config_unreadable_means_do_not_guess(self):
        self.config.write_bytes(b'{"serial": "PHO')
        self.assertIsNone(locate._手機序號())
        base, why = locate.找手機(8788)
        self.assertIsNone(base)
        self.assertIn("不是手機不見了", why)


class WhereIsAdbTest(unittest.TestCase):
    """adb 不一定是 Android Studio 裝的。環境變數 ADB 說在哪，每一支程式都要聽，不能有的聽有的不聽。"""
    def setUp(self):
        t = tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup)
        self.dir = Path(t.name)
        self.studio = self.fake("local/Android/Sdk/platform-tools/adb.exe")
        self.on_path = self.fake("bin/adb.exe" if os.name == "nt" else "bin/adb")
        self.mine = self.fake("mine/my-adb.exe")

    def fake(self, where):
        f = self.dir / where
        f.parent.mkdir(parents=True); f.write_bytes(b""); f.chmod(0o755)
        return str(f)

    def who(self, **env):
        """真的開一個新的 Python（位置是一載入就決定的），看每一支用到 adb 的程式各自打算用哪一支。"""
        code = ("import sys, importlib, pathlib; sys.path.insert(0, sys.argv[1]); sys.stdout.reconfigure(encoding='utf-8')\n"
                "for f in sorted(pathlib.Path(sys.argv[1]).glob('*.py')):\n"
                "    if f.stem.startswith('test_') or 'ADB = ' not in f.read_text(encoding='utf-8'): continue\n"
                "    try: m = importlib.import_module(f.stem)\n"
                "    except ModuleNotFoundError: continue          # 沒裝選用套件的那一支，跳過\n"
                "    print(m.ADB)")
        clean = {k: v for k, v in os.environ.items() if k.upper() not in ("ADB", "PATH", "LOCALAPPDATA")}
        r = subprocess.run([sys.executable, "-X", "utf8", "-B", "-c", code, str(HERE)], capture_output=True, timeout=60,
                           env={**clean, "PATH": str(self.dir / "bin"), "LOCALAPPDATA": str(self.dir / "local"), **env})
        said = r.stdout.decode("utf-8").split("\n")[:-1]
        self.assertGreaterEqual(len(said), 12, r.stderr.decode("utf-8", "replace"))
        self.assertEqual(len({os.path.normcase(x.strip()) for x in said}), 1, said)
        return os.path.normcase(said[0].strip())

    def test_every_program_uses_the_one_you_named(self):
        self.assertEqual(self.who(ADB=self.mine), os.path.normcase(self.mine))
        self.assertEqual(self.who(ADB="adb"), os.path.normcase(self.on_path), "只寫名字也要認得，說明上寫可以")

    def test_wrong_place_is_not_swapped_for_another_one(self):
        wrong = str(self.dir / "typo" / "adb.exe")
        self.assertEqual(self.who(ADB=wrong), os.path.normcase(wrong))

    def test_nobody_said_where(self):
        self.assertEqual(self.who(), os.path.normcase(self.studio))
        self.assertEqual(self.who(LOCALAPPDATA=str(self.dir / "沒有裝")), os.path.normcase(self.on_path))

    def test_no_adb_is_not_reported_as_an_unplugged_cable(self):
        with mock.patch.object(locate, "_設定", lambda port: {}), mock.patch.object(locate, "adb接手機", lambda: None):
            with mock.patch.object(locate, "ADB", self.studio):
                self.assertIn("沒插線", locate.找手機(8788)[1])
            with mock.patch.object(locate, "ADB", str(self.dir / "typo" / "adb.exe")):
                self.assertIn("找不到 adb", locate.找手機(8788)[1])


if __name__ == "__main__":
    unittest.main(verbosity=1)
