"""開機用的啟動檔真的叫得起東西嗎。整套搬到暫存資料夾，收集器換成只會記一筆就結束的假程式，不會真的開始收資料。"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
FAKE = ("import json, pathlib, sys\n"
        "pathlib.Path(__file__).with_suffix('.ran').write_text(json.dumps(sys.argv[1:]), encoding='utf-8')\n")
CHAINS = (("run-health-puller-hidden.vbs", "啟動收資料.bat", "hc_puller.py", ["--interval", "10", "--log"]),
          ("run-shadow-mode-hidden.vbs", "啟動影子模式.bat", "watch_puller.py", ["--interval", "10"]))


@unittest.skipUnless(sys.platform == "win32", "啟動檔是 Windows 的東西")
class LauncherTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name) / "有 空格的資料夾" / "bridge"
        self.dir.mkdir(parents=True)

    def bring(self, *names):
        for name in names:
            shutil.copy2(HERE / name, self.dir / name)

    def start(self, vbs, **env):
        return subprocess.run(["cscript", "//B", "//NoLogo", str(self.dir / vbs)], env={**os.environ, **env}, timeout=60).returncode

    def ran(self, script, seconds=30):
        mark, end = (self.dir / script).with_suffix(".ran"), time.time() + seconds
        while time.time() < end:
            if mark.exists() and (text := mark.read_text(encoding="utf-8")):
                return json.loads(text)
            time.sleep(0.1)
        return None

    def test_the_whole_chain_starts_the_right_script(self):
        """vbs → bat → pythonw → 收集器。資料夾名稱有空格、有中文也要叫得起來。"""
        for vbs, bat, script, args in CHAINS:
            with self.subTest(vbs=vbs):
                self.bring(vbs, bat)
                (self.dir / script).write_text(FAKE, encoding="utf-8")
                self.assertEqual(self.start(vbs), 0)
                self.assertEqual(self.ran(script), args)

    def test_python_somewhere_else_is_found_on_the_path(self):
        vbs, bat, script, args = CHAINS[0]
        self.bring(vbs, bat)
        (self.dir / script).write_text(FAKE, encoding="utf-8")
        self.start(vbs, LOCALAPPDATA=str(self.dir), PATH=f"{Path(sys.executable).parent}{os.pathsep}{os.environ['PATH']}")
        self.assertEqual(self.ran(script), args)

    def test_a_copied_launcher_says_it_found_nothing(self):
        """只把 vbs 複製到啟動資料夾，旁邊沒有 bat：要回錯，不能安靜地什麼都沒做。"""
        self.bring(CHAINS[0][0])
        self.assertEqual(self.start(CHAINS[0][0]), 1)

    def test_files_windows_reads_in_the_old_code_page_are_ascii(self):
        for vbs, bat, *_ in CHAINS:
            for name in (vbs, bat):
                with self.subTest(file=name):
                    self.assertTrue((HERE / name).read_bytes().isascii())

    def test_the_replace_script_only_accepts_exactly_one_match(self):
        """用系統內建的 Windows PowerShell 5.1 跑：沒有 BOM 的話，它會把中文檔名讀成亂碼。"""
        self.bring("換上新版收集器.ps1")
        self.assertTrue((HERE / "換上新版收集器.ps1").read_bytes().startswith(b"\xef\xbb\xbf"))
        r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(self.dir / "換上新版收集器.ps1"), "-TestLogic"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("PASS TestLogic", r.stdout)


if __name__ == "__main__":
    unittest.main()
