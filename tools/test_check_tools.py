# -*- coding: utf-8 -*-
"""檢查工具自己也要被檢查：兩支總開關會不會把沒跑的說成過了，鎖門的那支抓不抓得到偷碰外面的。
跑：python -X utf8 test_check_tools.py（約半分鐘）"""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent

SNEAKY = '''import os, socket, subprocess, sys, unittest
from pathlib import Path
HERE = Path(__file__).resolve().parent
class Sneaky(unittest.TestCase):
    def test_fine(self): pass
    def test_starts_a_program(self): subprocess.run([sys.executable, "-c", "pass"])
    def test_shell(self): os.system("exit 0")
    def test_connects(self): socket.create_connection(("127.0.0.1", 9), 0.2)
    def test_opens_a_port(self): socket.socket().bind(("127.0.0.1", 0))
    def test_writes_into_the_project(self): (HERE / "left-behind.txt").write_text("x")
    def test_makes_a_folder_in_the_project(self): (HERE / "new").mkdir()
    def test_reads_somebody_s_body_data(self): (HERE.parent.parent / "生理資料" / "a.jsonl").read_text()
if __name__ == "__main__":
    unittest.main()
'''


class RunnersTest(unittest.TestCase):
    def test_both_runners_pass_their_own_selftest(self):
        for tool in ("run_tests.py", "run_app_tests.py"):
            with self.subTest(tool=tool):
                r = subprocess.run([sys.executable, str(HERE / tool), "--selftest"], capture_output=True, timeout=200)
                self.assertEqual(r.returncode, 0, (r.stdout + r.stderr).decode("utf-8", "replace")[-1500:])


class OfflineVerifyTest(unittest.TestCase):
    def test_this_repository(self):
        r = subprocess.run([sys.executable, str(HERE / "offline_verify.py")], capture_output=True, timeout=250)
        said = r.stdout.decode("utf-8")
        self.assertEqual(r.returncode, 0, said[-1500:] + r.stderr.decode("utf-8", "replace")[-1500:])
        self.assertGreater(json.loads(said)["tests_run"], 150)

    def run_on(self, **tests):
        """另外擺一個小小的專案，把門鎖上再跑。外面放一份別人的生理資料，看它會不會去讀。"""
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            root = Path(tmp) / "project"
            for d in ("bridge", "tools", "chores-helper", "watch-app"):
                (root / d).mkdir(parents=True)
            (Path(tmp) / "生理資料").mkdir()
            (Path(tmp) / "生理資料" / "a.jsonl").write_text("{}", encoding="utf-8")
            for name, text in tests.items():
                (root / "bridge" / f"{name}.py").write_text(text, encoding="utf-8")
            code = ("import sys, pathlib; sys.path.insert(0, sys.argv[1]); import offline_verify as o\n"
                    "o.ROOT = pathlib.Path(sys.argv[2]).resolve(); o.BRIDGE = o.ROOT / 'bridge'; o.NEEDS_A_DOOR = {}\n"
                    "sys.exit(o.main())")
            r = subprocess.run([sys.executable, "-X", "utf8", "-B", "-c", code, str(HERE), str(root)], capture_output=True, timeout=100)
            left = sorted(p.name for p in (root / "bridge").iterdir())
        return r.returncode, json.loads(r.stdout.decode("utf-8")), left

    def test_every_way_of_reaching_outside_is_caught(self):
        code, said, left = self.run_on(test_sneaky=SNEAKY)
        caught = {e["test"].rsplit(".", 1)[-1] for e in said["errors"]}
        self.assertEqual(caught, {l.split("def ")[1].split("(")[0] for l in SNEAKY.splitlines() if "def test_" in l} - {"test_fine"})
        self.assertEqual((code, left), (1, ["test_sneaky.py"]), "擋下來的時候，東西不能已經寫下去了")

    def test_nothing_ran_is_not_a_pass(self):
        self.assertEqual(self.run_on(test_empty='import unittest\nif __name__ == "__main__":\n    unittest.main()\n')[0], 1)


if __name__ == "__main__":
    unittest.main()
