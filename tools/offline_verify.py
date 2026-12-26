# -*- coding: utf-8 -*-
"""把「碰不到外面」這件事鎖起來，再跑一遍電腦端的測試。

    python tools/offline_verify.py

跟 tools/run_tests.py 差在哪：那支看測試過不過，這支看測試**老不老實**。
它先把門關上：不准開別的程序（adb 就是這樣叫的）、不准連線或開埠、不准寫專案資料夾、不准讀專案外面的生理資料。
有誰偷碰，那一條就會紅，並且說是哪一條。順便檢查每一支 .py 和 .xml 的語法。

本來就要開程序或開埠才測得到的那幾支，列在 NEEDS_A_DOOR，不在這裡跑。
新加的測試不用登記，會自動算進來；它真的需要開門的話，這裡會先紅，再決定要改測試、還是寫進那張單子。

需要 Python 3.11 以上。結束碼：0＝都過，1＝有沒過的。"""
from __future__ import annotations

import ast
import contextlib
import io
import json
import os
import sys
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BRIDGE = ROOT / "bridge"
NEEDS_A_DOOR = {
    "test_atomic_swap": "真的開好幾個程序搶同一個檔",
    "test_safe_settings": "真的開好幾個程序搶同一個檔",
    "test_hc_receiver_state": "開一個假的收件伺服器和另一個在讀的程序",
    "test_voice_note_retry": "同時開兩支，看會不會轉兩次",
    "test_devices": "真的開第二份程式，看它會不會讓開",
    "test_local_timezone": "另外開程序，才能換成別的時區",
    "test_my_network": "用真的 socket 問一次路",
    "test_subprocess_encoding": "真的開程序，看中文讀不讀得回來",
    "test_launchers": "真的跑啟動檔",
    "test_shell_scripts": "真的用 sh 跑腳本",
    "test_install_watch": "真的用 bash 跑腳本",
    "test_notice": "真的叫 PowerShell 跑一支通知腳本",
    "test_care": "在 127.0.0.1 開一座通知橋",
    "test_notify": "在 127.0.0.1 開一座通知橋",
}


def modules() -> list[str]:
    """bridge/ 裡用 unittest 寫的測試，扣掉一定要開門的。自己數條數的那幾支沒辦法這樣載入，run_tests.py 會跑。"""
    found = {p.stem for p in BRIDGE.glob("test_*.py") if "unittest.main(" in p.read_text(encoding="utf-8")}
    gone = sorted(set(NEEDS_A_DOOR) - found)
    if gone:
        raise SystemExit(f"NEEDS_A_DOOR 裡有已經不在的測試：{'、'.join(gone)}")
    return sorted(found - set(NEEDS_A_DOOR))


def guard(event, args):
    if event in {"subprocess.Popen", "os.system", "socket.connect", "socket.connect_ex", "socket.bind"}:
        raise RuntimeError("Offline verification forbids device processes and networking")
    if event == "open":
        filename, mode, flags = args
        if isinstance(filename, (str, bytes)):
            p = Path(os.fsdecode(filename)).resolve()
            write = (isinstance(mode, str) and any(c in mode for c in "wax+")) or (isinstance(flags, int) and flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC))
            if write and p.is_relative_to(ROOT):
                raise RuntimeError("Offline verification does not write project data")
            if "生理資料" in p.parts and not p.is_relative_to(ROOT):
                raise RuntimeError("Offline verification forbids external physiological data")
    if event in {"os.mkdir", "os.remove", "os.rmdir", "os.rename"}:
        p = Path(os.fsdecode(args[0])).resolve()
        if p.is_relative_to(ROOT):
            raise RuntimeError("Offline verification does not mutate project files")


def main() -> int:
    for s in (sys.stdout, sys.stderr):
        s.reconfigure(encoding="utf-8", errors="replace")
    sources = [p for d in ("bridge", "chores-helper", "tools") for p in sorted((ROOT / d).rglob("*.py"))]
    for file in sources:
        ast.parse(file.read_text(encoding="utf-8-sig"), filename=str(file.relative_to(ROOT)))
    layouts = [p for d in ("watch-app", "chores-helper") for p in sorted((ROOT / d).rglob("*.xml")) if "build" not in p.parts]
    for file in layouts:
        ET.parse(file)

    names = modules()
    sys.dont_write_bytecode = True          # 載入測試會寫 __pycache__，那也算寫進專案
    sys.path.insert(0, str(BRIDGE))
    sys.addaudithook(guard)
    capture = io.StringIO()
    with contextlib.redirect_stdout(capture), contextlib.redirect_stderr(capture):
        suite = unittest.TestLoader().loadTestsFromNames(names)
        result = unittest.TextTestRunner(stream=capture, verbosity=2).run(suite)
    errors = [{"test": t.id(), "kind": kind} for kind, rows in (("error", result.errors), ("failure", result.failures)) for t, _ in rows]
    good = result.wasSuccessful() and result.testsRun > 0
    print(json.dumps({"python_syntax_files": len(sources), "xml_files": len(layouts),
                      "test_files": len(names), "tests_run": result.testsRun, "skipped": len(result.skipped), "success": good,
                      "errors": errors, "device_processes": "blocked",
                      "network": "blocked", "project_writes": "blocked"}, ensure_ascii=False, indent=2))
    if not good:
        print(capture.getvalue(), file=sys.stderr)
    return 0 if good else 1


if __name__ == "__main__":
    raise SystemExit(main())
