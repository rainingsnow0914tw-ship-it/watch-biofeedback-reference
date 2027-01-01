# -*- coding: utf-8 -*-
"""說明書裡叫人「存成檔就能跑」的程式，真的拿出來跑。

說明書裡的程式沒有人 import，改了它用到的函式也不會有任何一支測試變紅，只有照抄的人會發現它壞了。
這裡把 FOR-AI.md 那支「一直聽、一直回」的範例原封不動抽出來，對著假的手機、假的回話工具跑一圈；
其他頁的 python 範例至少確認語法是對的。
不碰真的手機和手錶，不連外面的網路，不打會花錢的 API，只在暫存資料夾寫東西。
跑：python -X utf8 test_docs_samples.py"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PAGES = [ROOT / "FOR-AI.md", ROOT / "README.md", ROOT / "README.zh-TW.md", *sorted((ROOT / "docs").glob("*.md")), ROOT / "chores-helper" / "README.md"]
TOOL = "claude"          # 回話的腦要另外裝的那支命令列工具。這裡放一支同名的假貨在 PATH 最前面

FAKE_TOOL = '''import json, sys
sys.stdout.reconfigure(encoding="utf-8"); sys.stdin.reconfigure(encoding="utf-8")
for line in sys.stdin:
    asked = json.loads(line)["message"]["content"]
    heard = "聽到了" if "你在嗎" in asked and "記得我養了一隻貓" in asked else "沒收到那一句或記憶"
    print(json.dumps({"type": "result", "is_error": False, "result": heard, "usage": {}}, ensure_ascii=False), flush=True)
'''

RUNNER = '''import sys
sys.path.insert(0, "bridge")
import call_phone
call_phone.PORT = {port}          # 假手機開在系統挑的埠上；範例本身一個字都沒改
exec(compile(open("talk_loop.py", encoding="utf-8").read(), "talk_loop.py", "exec"))
'''


def python_blocks(md: Path) -> list[tuple[int, str]]:
    """（第幾行開始, 程式）。只拿標了 python 的區塊。"""
    text = md.read_text(encoding="utf-8")
    return [(text[:m.start()].count("\n") + 2, m[1]) for m in re.finditer(r"^```python\n(.*?)^```", text, re.M | re.S)]


class FakePhone:
    """只會兩件事：回「錶上講過的話」，和收「要送到錶上的話」。"""

    def __init__(self):
        self.said_to_watch, self.asked = [], []
        phone = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a): pass

            def reply(self, obj):
                body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
                self.send_response(200); self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)

            def do_GET(self):
                since = int(self.path.split("since=")[1])
                phone.asked.append(since)
                self.reply({"lines": [{"t_recv": 2000, "text": "你在嗎"}] if since == 1000 else [], "now": 1000})

            def do_POST(self):
                phone.said_to_watch.append(json.loads(self.rfile.read(int(self.headers["Content-Length"])).decode("utf-8")))
                self.reply({"ok": True, "action": self.path.lstrip("/")})

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown(); self.server.server_close()


class SamplesTest(unittest.TestCase):
    def test_every_python_sample_is_at_least_valid_python(self):
        seen = 0
        for md in PAGES:
            for line, code in python_blocks(md):
                with self.subTest(page=md.name, line=line):
                    compile(code, f"{md.name}:{line}", "exec")
                    seen += 1
        self.assertGreaterEqual(seen, 4, "說明書裡的範例不見了，或是這支找不到它們")

    def test_the_talk_loop_in_for_ai_really_answers(self):
        text = (ROOT / "FOR-AI.md").read_text(encoding="utf-8")
        after = text.split('<a id="talk-loop"></a>', 1)[1]
        sample = re.search(r"^```python\n(.*?)^```", after, re.M | re.S)[1]
        self.assertIn("talk_loop.py", after.split("```python", 1)[0], "範例前面那句說的檔名變了，這裡要跟著改")

        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        d = Path(tmp.name)
        (d / "bridge").mkdir(); (d / "config").mkdir(); (d / "bin").mkdir()
        for f in (ROOT / "bridge").glob("*.py"):
            shutil.copy2(f, d / "bridge" / f.name)
        shutil.copy2(ROOT / "config" / "brain.example.json", d / "config")
        (d / "talk_loop.py").write_text(sample, encoding="utf-8")
        (d / "memory.txt").write_text("記得我養了一隻貓", encoding="utf-8")
        (d / "bin" / "fake_tool.py").write_text(FAKE_TOOL, encoding="utf-8")
        if os.name == "nt":
            (d / "bin" / f"{TOOL}.cmd").write_text(f'@"{sys.executable}" "%~dp0fake_tool.py"\r\n', encoding="utf-8")
        else:
            exe = d / "bin" / TOOL
            exe.write_text(f'#!/bin/sh\nexec "{sys.executable}" "$(dirname "$0")/fake_tool.py"\n', encoding="utf-8")
            exe.chmod(0o755)

        phone = FakePhone()
        self.addCleanup(phone.close)
        cfg = d / "生理資料" / "手錶橋接"
        cfg.mkdir(parents=True)
        (cfg / "puller_config.json").write_text(json.dumps({"ip": "127.0.0.1", "token": "made-up-key"}), encoding="utf-8")
        (d / "run.py").write_text(RUNNER.format(port=phone.server.server_port), encoding="utf-8")

        env = {**os.environ, "PATH": str(d / "bin") + os.pathsep + os.environ.get("PATH", ""), "PYTHONUTF8": "1", "PYTHONUNBUFFERED": "1"}
        log = (d / "out.txt").open("wb")
        p = subprocess.Popen([sys.executable, "-X", "utf8", "run.py"], cwd=d, env=env, stdout=log, stderr=subprocess.STDOUT)
        try:
            end = time.time() + 90
            while time.time() < end and not phone.said_to_watch and p.poll() is None:
                time.sleep(0.2)
        finally:
            p.kill(); p.wait(10); log.close()
        out = (d / "out.txt").read_text(encoding="utf-8", errors="replace")
        self.assertEqual(phone.said_to_watch, [{"text": "聽到了"}], out)
        self.assertEqual(phone.asked[:2], [2 ** 53, 1000], "先問現在的時間、只聽之後講的")
        self.assertIn("你： 你在嗎", out)

    def test_the_grid_step_sample_survives_one_stray_beat(self):
        """踩坑筆記 S8 的範例以前用最大公因數求刻度：只要一拍不在格子上就被打回 1，粗的時段全部會被看成細的。
        這裡把那段範例原封不動拿出來跑，數字是編的；答案也要跟程式裡真的在用的那支一樣。"""
        text = (ROOT / "docs" / "PITFALLS.md").read_text(encoding="utf-8")
        s8 = text.split('<a id="s8"></a>', 1)[1].split("\n### ", 1)[0]
        sample = re.search(r"^[ ]*```python\n(.*?)^[ ]*```", s8, re.M | re.S)[1]
        ns: dict = {}
        exec(compile(textwrap.dedent(sample), "PITFALLS.md:S8", "exec"), ns)
        on_grid = [800 + 32 * (i % 5 - 2) for i in range(60)]              # 32 一格，平均 800
        k, step, got = ns["check_ibi"](on_grid + [801], avg_hr=75, minutes=61 / 75)
        self.assertEqual(step, 32, "一拍例外就看不出刻度的寫法不能放在說明書裡")
        self.assertAlmostEqual(k, 1.0, delta=0.05)
        self.assertAlmostEqual(got, 1.0, delta=0.05)
        sys.path.insert(0, str(ROOT / "bridge"))
        import ibi_windows
        for raws in (on_grid, on_grid + [801], [801, 803, 810, 812, 799, 805, 806, 811] * 3, [800 + 4 * (i % 9) for i in range(40)]):
            self.assertEqual(ns["check_ibi"](raws, 75, 1)[1], ibi_windows.grid_step(raws), raws[:6])

    def test_the_brain_self_check_says_when_the_tool_is_not_installed(self):
        """README 叫人跑 python bridge/watch_brain.py 試回話。沒裝那支工具時，以前是亂碼、三行「→ None」、結束碼 0。"""
        system = Path(os.environ.get("SystemRoot", "/usr")) / "System32"
        env = {**os.environ, "PATH": os.pathsep.join([str(Path(sys.executable).parent), str(system)]), "PYTHONUTF8": "1"}
        if shutil.which(TOOL, path=env["PATH"]):
            self.skipTest("這台電腦把那支工具裝在 Python 旁邊，拿不掉")
        r = subprocess.run([sys.executable, "-X", "utf8", str(ROOT / "bridge" / "watch_brain.py")], capture_output=True, env=env,
                           timeout=60, cwd=tempfile.gettempdir())
        out = (r.stdout + r.stderr).decode("utf-8", "replace")
        self.assertNotEqual(r.returncode, 0, out)
        self.assertIn("命令列工具", out)
        self.assertNotIn("→ None", out)


if __name__ == "__main__":
    unittest.main()
