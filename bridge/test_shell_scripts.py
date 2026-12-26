"""裝新版、救連線的那幾支 .sh。adb 是假的，不碰任何真的手機或手錶；要有 sh 才跑（Windows 裝 Git Bash 就有）。"""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import 裝置

HERE = Path(__file__).resolve().parent
SH, PATH = 裝置.find_sh(), os.environ["PATH"]
if SH and os.name == "nt":
    # 用 usr/bin 裡的那一支：bin/sh.exe 會把系統的 sleep 排到假的前面，等連線的那幾段就會真的等
    tools = Path(SH).parent.parent / "usr" / "bin"
    SH, PATH = str(tools / "sh.exe"), f"{tools}{os.pathsep}{PATH}"
WATCH = "adb-XXXXXXXXXXX-xxxxxx (2)._adb-tls-connect._tcp"      # 撞名時序號裡會有空格


# 假的 adb。list／models／mdns／pair／last 這些檔放它要回答的話，收到的指令寫進 calls。
# 只用 shell 內建的功能：在 Windows 上多開一個小程式就要零點幾秒，用 cat、grep 會讓整支慢好幾倍。
FAKE_ADB = r"""#!/bin/sh
D=${0%/*}
show() { [ -e "$D/$1" ] || return 0; while IFS= read -r l || [ -n "$l" ]; do printf '%s\n' "$l"; done < "$D/$1"; }
case "$1" in
  devices) show list; exit 0 ;;
  mdns) show mdns; exit 0 ;;
  pair) echo "$*" >> "$D/calls"; show pair; exit 0 ;;
  connect) echo "$*" >> "$D/calls"; exit 0 ;;
esac
S="$2"; shift 2
echo "$S|$*" >> "$D/calls"
case "$*" in
  *ro.product.model*) while IFS='|' read -r who model; do [ "$who" = "$S" ] && echo "$model"; done < "$D/models" ;;
  *bluetooth_manager*) if [ -e "$D/tapped" ] || [ -e "$D/linked" ]; then echo "XX:XX(Public) ACL BR/EDR:Y"; else echo "XX:XX(Public) ACL BR/EDR:N"; fi ;;
  *"wm size"*) show size ;;
  *"input tap"*) : > "$D/tapped" ;;
  *"run-as"*"files/生理資料/"*) show last ;;
  install*) [ -e "$D/no_install" ] && exit 1; [ -e "$D/after" ] && show after > "$D/last"; echo Success ;;
esac
exit 0
"""


@unittest.skipUnless(SH, "這台沒有 sh（Windows 要裝 Git for Windows）")
class FakeAdbCase(unittest.TestCase):
    """共用的準備：一支假的 adb、一支不會真的等的 sleep。自己沒有測試。"""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.put("adb", FAKE_ADB)
        self.put("sleep", "#!/bin/sh\n")      # 等連線的那幾段不要真的等
        self.put("list", f"List of devices attached\r\n{WATCH}\tdevice\r\nAAAA0000\tunauthorized\r\nBBBB0000\tdevice\r\n")
        self.put("models", f"{WATCH}|SM-R000\nBBBB0000|SM_S000\n")
        self.put("size", "Physical size: 1080x2340\n")

    def put(self, name, text):
        f = self.dir / name
        f.write_bytes(text.encode("utf-8"))
        f.chmod(0o755)

    def sh(self, script, *args, here=HERE, **env):
        """LOCALAPPDATA 和 HOME 都換成暫存資料夾：就算腳本寫錯，也找不到這台電腦上真的 adb。"""
        base = {k: v for k, v in os.environ.items() if k not in ("WATCH_BLUETOOTH_MATCH", "WEARABLE_CONNECT_XY")}
        base |= {"ADB": (self.dir / "adb").as_posix(), "PATH": f"{self.dir}{os.pathsep}{PATH}", "TMPDIR": self.dir.as_posix(),
                 "LOCALAPPDATA": self.dir.as_posix(), "HOME": self.dir.as_posix(), **env}
        r = subprocess.run([SH, str(here / script), *args], capture_output=True, text=True, encoding="utf-8", errors="replace", env=base, timeout=170)
        calls = self.dir / "calls"
        return r.returncode, r.stdout, r.stderr, calls.read_text(encoding="utf-8") if calls.exists() else ""


class ShellScriptTest(FakeAdbCase):
    def test_target_keeps_a_serial_with_a_space(self):
        self.assertEqual(self.sh("adb_target.sh", "watch")[:2], (0, WATCH + "\n"))
        self.assertEqual(self.sh("adb_target.sh", "phone")[:2], (0, "BBBB0000\n"), "型號寫成底線的手機也要認得")

    def test_target_never_returns_an_empty_serial(self):
        self.put("list", "List of devices attached\r\nBBBB0000\tdevice\r\n")
        code, out, err, _ = self.sh("adb_target.sh", "watch")
        self.assertEqual((code, out), (1, ""), "空序號會落到唯一連著的那一台，改到別的機器")
        self.assertIn("找不到 watch", err)

    def rescue(self, **env):
        return self.sh("手錶失聯救回來.sh", WATCH_BLUETOOTH_MATCH="XX:XX(Public", **env)

    def test_rescue_needs_the_setting(self):
        code, _, err, calls = self.sh("手錶失聯救回來.sh")
        self.assertNotEqual(code, 0)
        self.assertIn("WATCH_BLUETOOTH_MATCH", err)
        self.assertNotIn("input tap", calls)

    def test_rescue_does_nothing_when_connected(self):
        self.put("linked", "")
        code, _, _, calls = self.rescue()
        self.assertEqual(code, 0)
        self.assertNotIn("input tap", calls)

    def test_rescue_does_not_tap_on_an_unknown_screen(self):
        code, out, _, calls = self.rescue()
        self.assertEqual(code, 1)
        self.assertNotIn("input tap", calls, "別的手機上，同一個座標是別的東西")
        self.assertIn("1080x2340", out)

    def test_rescue_taps_where_it_was_told(self):
        self.put("size", "Physical size: 1440x3120\n")
        code, _, _, calls = self.rescue()
        self.assertEqual(code, 0)
        self.assertIn("BBBB0000|shell input tap 718 1103", calls)
        (self.dir / "tapped").unlink()
        self.put("size", "Physical size: 1080x2340\n")
        code, _, _, calls = self.rescue(WEARABLE_CONNECT_XY="540 830")
        self.assertEqual(code, 0)
        self.assertIn("BBBB0000|shell input tap 540 830", calls)


class WhichAdbTest(FakeAdbCase):
    """用哪一支 adb。要跟 裝置.py 選的一樣：兩支版本不同的 adb 會互相把對方的服務停掉。"""

    def studio(self):
        """假裝 Android Studio 也裝了一支，它看到的是另一支錶。"""
        home = self.dir / "Android/Sdk/platform-tools"
        home.mkdir(parents=True)
        shutil.copy2(self.dir / "adb", home / "adb.exe")
        (home / "list").write_bytes(b"List of devices attached\r\nSTUDIO00\tdevice\r\n")
        (home / "models").write_bytes(b"STUDIO00|SM-R000\n")
        return home / "adb.exe"

    def test_the_one_you_named(self):
        self.studio()
        self.assertEqual(self.sh("adb_target.sh", "watch")[1], WATCH + "\n")

    def test_nobody_said_which(self):
        self.studio()
        self.assertEqual(self.sh("adb_target.sh", "watch", ADB="")[1], "STUDIO00\n", "裝置.py 也是先看 Android Studio 那一支")

    def test_only_on_path(self):
        self.assertEqual(self.sh("adb_target.sh", "watch", ADB="")[1], WATCH + "\n")

    def test_a_missing_adb_is_said_as_such(self):
        """找不到 adb 和找不到手錶，要去修的東西完全不一樣。指定錯了也不准自己換成別支。"""
        self.studio()
        for script in ("adb_target.sh", "手錶瘦身還原.sh", "手錶失聯救回來.sh"):
            with self.subTest(script=script):
                code, out, err, _ = self.sh(script, ADB=(self.dir / "typo/adb.exe").as_posix(), WATCH_BLUETOOTH_MATCH="XX:XX(Public")
                self.assertEqual((code, out), (1, ""))
                self.assertIn("找不到 adb", err)
                self.assertNotIn("找不到 watch", err)

    def test_every_script_asks_the_same_place(self):
        own = [f.name for f in HERE.glob("*.sh") if f.name != "adb_path.sh" and "ADB=" in f.read_text(encoding="utf-8")]
        self.assertEqual(own, [], "這幾支自己又找了一次 adb，請改成 . adb_path.sh")


class InstallTest(FakeAdbCase):
    """裝新版的兩支。「安裝成功」不算數，要看新版真的寫出新的一行資料。"""

    OLD, NEW = '{"type":"motion","on_body":"on","activity":1}\n', '{"type":"motion","on_body":"on","activity":2}\n'

    def setUp(self):
        super().setUp()
        # 整套搬到暫存資料夾：腳本用相對位置找 APK，不要在倉庫裡放假的 APK
        self.repo = self.dir / "repo"
        (self.repo / "bridge").mkdir(parents=True)
        for name in ("adb_path.sh", "adb_target.sh", "等手錶上線就裝新版.sh", "配對並裝新版.sh"):
            shutil.copy2(HERE / name, self.repo / "bridge" / name)
        apk = self.repo / "watch-app/wear/build/outputs/apk/debug/wear-debug.apk"
        apk.parent.mkdir(parents=True)
        apk.write_bytes(b"fake")
        self.put("last", self.OLD)

    def install(self, script="等手錶上線就裝新版.sh", arg="1"):
        return self.sh(script, arg, here=self.repo / "bridge")

    def test_new_data_after_installing_is_success(self):
        self.put("after", self.NEW)
        code, out, _, calls = self.install()
        self.assertEqual(code, 0, out)
        self.assertIn("服務在寫資料了", out)
        self.assertIn(f"{WATCH}|install -r", calls)

    def test_the_line_the_old_version_wrote_is_not_success(self):
        code, out, _, _ = self.install()
        self.assertEqual(code, 2, out)
        self.assertNotIn("服務在寫資料了", out)

    def test_failed_install_says_so(self):
        self.put("no_install", "")
        code, out, _, _ = self.install()
        self.assertEqual(code, 1)
        self.assertIn("安裝失敗", out)

    def test_wrong_pairing_code_stops_there(self):
        self.put("mdns", "adb-X\t_adb-tls-pairing._tcp\t192.0.2.7:41000\n")
        self.put("pair", "Failed: Wrong password or connection was dropped.\n")
        code, out, _, calls = self.install("配對並裝新版.sh", "123456")
        self.assertEqual(code, 1, out)
        self.assertIn("配對失敗", out)
        self.assertNotIn("install", calls)

    def test_pairing_goes_on_to_install_and_check(self):
        self.put("mdns", "adb-X\t_adb-tls-pairing._tcp\t192.0.2.7:41000\nadb-X\t_adb-tls-connect._tcp\t192.0.2.7:37001\n")
        self.put("pair", "Successfully paired to 192.0.2.7:41000 [guid=adb-X]\n")
        self.put("after", self.NEW)
        code, out, _, calls = self.install("配對並裝新版.sh", "123456")
        self.assertEqual(code, 0, out)
        self.assertIn("pair 192.0.2.7:41000 123456", calls)
        self.assertIn("connect 192.0.2.7:37001", calls)


if __name__ == "__main__":
    unittest.main()
