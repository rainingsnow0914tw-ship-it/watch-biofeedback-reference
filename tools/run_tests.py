#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""一行指令，把電腦端的 Python 測試全部跑過。不碰手機、手錶，不連外面的網路，不打會花錢的 API。

    python tools/run_tests.py                 跑全部（兩到四分鐘，看電腦忙不忙）
    python tools/run_tests.py --only steps    只跑名字裡有這個字的
    python tools/run_tests.py --jobs 1        一支一支跑（平常同時三支）
    python tools/run_tests.py --selftest      檢查這支自己會不會判錯

跑的是 bridge/、chores-helper/、tools/ 底下每一支 test_*.py，一支一個程序。
為什麼不放在一起跑：有的會換掉設定、有的會搶檔案鎖、有的會開一台假的手機。擠在同一個程序裡會互相影響，一支當掉後面就全部沒跑。

下面這些都算沒過，不會安靜放行：一條都沒跑到；印了 FAIL 但結束碼是 0；跑太久；印出來的看不出跑了幾條；
測試跑完，專案資料夾裡多了檔案（測試只准寫暫存資料夾）。

需要：Python 3.11 以上。有幾支要另外裝套件才跑得到（見 requirements.txt），有幾支要 Git Bash；缺什麼會講。
手機和手錶的 App 是另一支：tools/run_app_tests.py，用法和結束碼一樣。
結束碼：0＝全過。1＝有測試沒過。2＝沒有測試沒過，但缺東西、有的跑不起來。
"""
from __future__ import annotations

import argparse
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FOLDERS = ("bridge", "chores-helper", "tools")
TIMEOUT_S = 300
JOBS = 3
SLOW = ("test_shell_scripts", "test_install_watch", "test_two_windows", "test_watch", "test_safe_settings")      # 先開跑，不然最後只剩它們在等
PACKAGES = {"flask": "flask", "werkzeug": "flask", "websockets": "websockets", "numpy": "numpy", "sklearn": "scikit-learn",
            "bleak": "bleak", "anthropic": "anthropic", "keyring": "keyring"}                                   # import 的名字 → pip 的名字
# 這些是程式會讀的設定。使用者自己設過的話，同一支測試在他那裡的結果會不一樣，所以先拿掉
SETTINGS = re.compile(r"^(ADB|PHONE_SERIAL|WATCH_.*|WEARABLE_.*|WHISPER_PYTHON|PKG|PYTHON|WAIT_SECONDS|POLL_SECONDS|SETTLE_SECONDS"
                      r"|OPENAI_API_KEY|ANTHROPIC_.*|BOSS_TOKEN|WORKER_TOKEN|DROP_TOKEN|PORT|PYTHONUTF8|PYTHONIOENCODING)$")


@dataclass
class Result:
    name: str
    passed: int = 0
    failed: int = 0
    skipped: int = 0
    why: str = ""                  # 空的＝過了
    missing: bool = False          # True＝缺東西所以沒跑，不是測試沒過
    other_os: bool = False         # True＝整支測的是別的作業系統才有的東西
    note: str = ""
    seconds: float = 0.0
    out: str = ""


# ── 判斷一支測試的輸出 ──────────────────────────────────────────
def judge(name: str, out: str, code: int | None, windows: bool = os.name == "nt") -> Result:
    """只看它印了什麼、結束碼是多少。code=None 代表跑太久被停掉。"""
    r = Result(name, out=out)
    counted = True
    # 都看最後一個：沒過的那一支，常常把別支的整份結果也印出來，前面那些數字不是它的
    if ran := re.findall(r"^Ran (\d+) tests? in", out, re.M):                         # unittest
        bad = {k: int(v) for k, v in re.findall(r"(failures|errors|skipped|unexpected successes)=(\d+)", _last_line(out, r"(OK|FAILED|NO TESTS RAN)\b"))}
        r.skipped = bad.pop("skipped", 0)
        r.failed = sum(bad.values())
        r.passed = max(0, int(ran[-1]) - r.failed - r.skipped)
    elif own := re.findall(r"^(\d+) (?:PASS / |過、)(\d+) (?:FAIL|沒過)", out, re.M):   # 自己數的那幾支
        r.passed, r.failed = map(int, own[-1])
    else:
        counted = False
    said_fail = re.findall(r"^\s*(?:\[?FAIL\b|ERROR:).*", out, re.M)
    reasons = list(dict.fromkeys(re.findall(r"skipped [\"'](.+?)[\"']$|^SKIP\s+(.+)$", out, re.M)))
    r.note = "跳過" + (f" {r.skipped} 條" if r.skipped else "一部分") + "：" + "；".join(a or b for a, b in reasons) if reasons else ""

    lacking = re.search(r"^ModuleNotFoundError: (?:No module named '(\w+)|要先裝 ([\w-]+))", out, re.M)
    package = lacking and (PACKAGES.get(lacking[1]) if lacking[1] else lacking[2])
    if code is None:
        r.why = f"跑超過 {TIMEOUT_S} 秒，停掉了"
    elif package and not counted:
        r.why, r.missing = f"少了套件 {package}：python -m pip install {package}", True
    elif r.failed or said_fail:
        r.failed = r.failed or len(said_fail)
        r.why = f"{r.failed} 條沒過" + (f"，第一條：{said_fail[0].strip()[:100]}" if said_fail else "")
    elif code != 0 and not re.search(r"^NO TESTS RAN", out, re.M):
        r.why = f"結束碼 {code}：{(_last_line(out, '.*') or '什麼都沒印')[:140]}"
    elif not counted:
        r.why = "看不出它跑了幾條，不能當成過了"
    elif r.passed == 0 and r.skipped and reasons:
        r.why = r.note
        r.other_os = not windows and all("Windows 的東西" in (a or b) for a, b in reasons)
        r.missing = not r.other_os
    elif r.passed == 0:
        r.why = "一條都沒有跑到"
    return r


def _last_line(out: str, pattern: str) -> str:
    return next((l.strip() for l in reversed(out.splitlines()) if l.strip() and re.match(pattern, l)), "")


# ── 真的跑 ──────────────────────────────────────────────────────
def find_tests(only: str = "") -> list[Path]:
    found = [p for d in FOLDERS for p in sorted((ROOT / d).glob("test_*.py"))]
    return [p for p in found if only.lower() in f"{p.parent.name}/{p.name}".lower()]


def run_one(path: Path, timeout: float = TIMEOUT_S) -> Result:
    name = f"{path.parent.name}/{path.name}"
    env = {k: v for k, v in os.environ.items() if not SETTINGS.match(k.upper())}
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["ADB"] = str(ROOT / "tests-must-not-touch-a-real-device")          # 哪一支忘了換成假的 adb，就會找不到檔案，而不是真的連上手機
    verbose = ["-v"] if "unittest.main(" in path.read_text(encoding="utf-8") else []      # 這樣才會印出跳過的原因
    t0 = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="run_tests_", ignore_cleanup_errors=True) as tmp:
        # 輸出寫進檔案，不接管子：測試開出去的程式要是沒收掉，會一直握著管子，這裡就會跟著等下去
        log = Path(tmp) / "output.txt"
        with log.open("wb") as f:
            p = subprocess.Popen([sys.executable, "-X", "utf8", str(path), *verbose], cwd=tmp, env=env, stdin=subprocess.DEVNULL, stdout=f, stderr=subprocess.STDOUT,
                                 start_new_session=os.name != "nt")
            try:
                code = p.wait(timeout)
            except subprocess.TimeoutExpired:
                stop(p)
                code = None
        r = judge(name, log.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n"), code)
    r.seconds = time.monotonic() - t0
    return r


def stop(p: subprocess.Popen) -> None:
    """連它開出去的那幾支一起停。只停自己開的這一串，不照名字找。"""
    if os.name == "nt":
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True)
    else:
        os.killpg(p.pid, signal.SIGKILL)
    p.wait(10)


def project_files() -> set[str]:
    """專案資料夾裡有哪些檔。生理資料只看資料夾在不在：正在用的人，收集器隨時會寫進去，那不是測試寫的。"""
    seen = {str(p.relative_to(ROOT)) for d in (*FOLDERS, "config") for p in (ROOT / d).rglob("*") if "__pycache__" not in p.parts and "app" not in p.relative_to(ROOT).parts}
    return seen | {n for n in ("生理資料", "outputs") if (ROOT / n).exists()}


def run_all(tests: list[Path], jobs: int) -> list[Result]:
    before, results = project_files(), []
    order = sorted(tests, key=lambda p: (SLOW.index(p.stem) if p.stem in SLOW else len(SLOW)))
    here = sys.stdout.isatty()          # 在視窗裡才印「跑到第幾支」，輸出被別的程式接走時就不洗版
    with ThreadPoolExecutor(max(1, jobs)) as pool:
        for job in as_completed([pool.submit(run_one, p) for p in order]):
            r = job.result()
            results.append(r)
            if here:
                print("\r" + pad(f"  {len(results)}/{len(order)}  {r.name}", 70), end="\n" if r.why else "", flush=True)
            if r.why:
                print(f"  {mark(r)}  {r.name}　{r.why}", flush=True)
    if here:
        print("\r" + " " * 70 + "\r", end="")
    left = sorted(project_files() - before)
    if left:
        results.append(Result("（跑完之後）", failed=1, why=f"專案資料夾裡多了 {len(left)} 個檔，測試只准寫暫存資料夾：{'、'.join(left[:4])}"))
    names = [f"{p.parent.name}/{p.name}" for p in tests]
    return sorted(results, key=lambda r: names.index(r.name) if r.name in names else len(names))


# ── 印出來 ──────────────────────────────────────────────────────
def mark(r: Result) -> str:
    return "過  " if not r.why else "不適用" if r.other_os else "缺  " if r.missing else "沒過"


def pad(text: str, width: int) -> str:
    """中文字佔兩格，照格數補空白，表才對得齊。"""
    return text + " " * max(0, width - sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in text))


def table(results: list[Result]) -> None:
    folder = ""
    for r in results:
        where, _, name = r.name.rpartition("/")
        if where != folder:
            folder = where
            print(f"\n{folder or '其他'}")
        if r.why:
            print(f"  {pad(mark(r), 6)}  {pad(name, 36)} {r.why}")
        else:
            print(f"  {pad(mark(r), 6)}  {pad(name, 36)} {r.passed:>3} 條  {r.seconds:5.1f} 秒" + (f"　{r.note}" if r.note else ""))


def details(r: Result, lines: int = 40) -> None:
    text = r.out.strip().splitlines()
    first = next((i for i, l in enumerate(text) if re.match(r"(FAIL|ERROR)\b|Traceback", l)), max(0, len(text) - lines))
    print(f"\n──── {r.name} ────")
    print("\n".join(text[first:first + lines]) + ("\n……（後面還有，單獨跑這一支看全部）" if len(text) > first + lines else ""))


# ── 檢查自己 ────────────────────────────────────────────────────
def selftest() -> int:
    """這支最怕的是「把沒跑的說成過了」。每一種該抓的情況都假裝一次，會停不下來的那種真的跑一次。"""
    total = bad = 0

    def say(good: bool, name: str, got: object = "") -> None:
        nonlocal total, bad
        total, bad = total + 1, bad + (not good)
        print(f"PASS {name}" if good else f"FAIL {name} → {got}")

    ran = "Ran {} tests in 0.1s\n\n{}"
    for name, out, code, want, n in [
        ("unittest 全過", "....\n" + ran.format(4, "OK"), 0, "過  ", 4),
        ("unittest 跳過幾條，其他過", "test_a (x) ... skipped '這台沒有 sh'\n" + ran.format(4, "OK (skipped=1)"), 0, "過  ", 3),
        ("沒過，還把別支的結果也印出來", ran.format(208, "OK") + "\nFAIL: test_b (x)\n" + ran.format(4, "FAILED (failures=1)"), 1, "沒過", 3),
        ("自己數的：40 PASS / 0 FAIL", "PASS a\n40 PASS / 0 FAIL", 0, "過  ", 40),
        ("自己數的：36 過、0 沒過", "PASS a\n\n36 過、0 沒過（1 段跳過）", 0, "過  ", 36),
        ("總結裡寫 0 FAIL，不算有一條沒過", "PASS a\n1 PASS / 0 FAIL", 0, "過  ", 1),
        ("unittest 有失敗", "FAIL: test_a\n" + ran.format(4, "FAILED (failures=1, errors=1)"), 1, "沒過", 2),
        ("印了 FAIL、結束碼卻是 0", "PASS a\nFAIL b\n1 PASS / 1 FAIL", 0, "沒過", 1),
        ("總結說都過、中間卻印了 FAIL", "PASS a\nFAIL b\n2 PASS / 0 FAIL", 0, "沒過", 2),
        ("什麼都沒印、結束碼 0", "", 0, "沒過", 0),
        ("unittest 一條都沒有", ran.format(0, "OK"), 0, "沒過", 0),
        ("unittest 一條都沒有（Python 3.12 以後的寫法）", ran.format(0, "NO TESTS RAN"), 5, "沒過", 0),
        ("自己數的一條都沒有", "0 PASS / 0 FAIL", 0, "沒過", 0),
        ("有印東西，但看不出跑了幾條", "一切正常", 0, "沒過", 0),
        ("跑到一半丟例外", "PASS a\nTraceback (most recent call last):\nValueError: x", 1, "沒過", 0),
        ("總結說都過、結束碼不是 0", ran.format(4, "OK"), 3, "沒過", 4),
        ("跑太久", "PASS a", None, "沒過", 0),
        ("少了選用的套件", "Traceback (most recent call last):\nModuleNotFoundError: No module named 'websockets'", 1, "缺  ", 0),
        ("少了選用的套件，程式自己講了要裝什麼", "Traceback (most recent call last):\nModuleNotFoundError: 要先裝 bleak：python -m pip install bleak", 1, "缺  ", 0),
        ("少的是自己的模組（改了名字忘了改這裡）", "Traceback (most recent call last):\nModuleNotFoundError: No module named 'hc_pullr'", 1, "沒過", 0),
        ("整支跳過，因為缺工具", "test_a (x) ... skipped '這台沒有 sh（Windows 要裝 Git Bash）'\n" + ran.format(2, "OK (skipped=2)"), 0, "缺  ", 0),
    ]:
        r = judge("x", out, code)
        say(mark(r) == want and r.passed == n, name, (mark(r), r.passed, r.why))
    only_windows = "test_a (x) ... skipped '啟動檔是 Windows 的東西'\n" + ran.format(2, "OK (skipped=2)")
    say(mark(judge("x", only_windows, 0, windows=False)) == "不適用", "在 Mac、Linux 上，只有 Windows 才有的整支不適用，不算缺")

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        def real(text: str, timeout: float = 60) -> Result:
            f = Path(tmp) / "test_fake.py"
            f.write_text(text, encoding="utf-8")
            return run_one(f, timeout)
        r = real("import os\nprint('PASS 中文' if not os.path.exists(os.environ['ADB']) and 'PHONE_SERIAL' not in os.environ else 'FAIL')\nprint('1 PASS / 0 FAIL')")
        say(not r.why, "真的跑一支：讀得到中文，而且拿不到真的 adb 和使用者的設定", (r.why, r.out))
        r = real("import unittest\nclass T(unittest.TestCase):\n    @unittest.skip('原因寫在這裡')\n    def test_a(self): pass\n    def test_b(self): pass\nunittest.main()")
        say(not r.why and "原因寫在這裡" in r.note, "跳過的原因會印出來", (r.why, r.note))
        beat = Path(tmp) / "beat"
        child = f"import pathlib, time\nfor i in range(600): pathlib.Path({str(beat)!r}).write_text(str(i)); time.sleep(0.1)"
        t0 = time.monotonic()
        r = real(f"import subprocess, sys, time\nsubprocess.Popen([sys.executable, '-c', {child!r}])\ntime.sleep(60)", 4)
        say(mark(r) == "沒過" and time.monotonic() - t0 < 25, "停不下來的真的會被停掉", (r.why, time.monotonic() - t0))
        last = beat.read_text() if beat.exists() else ""
        time.sleep(1)
        say(bool(last) and beat.read_text() == last, "它開出去的那支也一起停了，不會留在背景一直跑", (last, beat.exists()))
        t0 = time.monotonic()
        r = real("import subprocess, sys\nsubprocess.Popen([sys.executable, '-c', 'import time; time.sleep(8)'])\nprint('1 PASS / 0 FAIL')")
        say(not r.why and time.monotonic() - t0 < 7, "測試跑完了，還有一支背景程式沒收：不用等它", (r.why, time.monotonic() - t0))
    say(len(find_tests()) > 40, f"找得到測試（{len(find_tests())} 支）")
    print(f"{total - bad} PASS / {bad} FAIL")
    return 1 if bad else 0


def main() -> int:
    for s in (sys.stdout, sys.stderr):
        s.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description="跑電腦端的全部測試", formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    ap.add_argument("--only", default="", metavar="字", help="只跑名字裡有這個字的")
    ap.add_argument("--jobs", type=int, default=min(JOBS, os.cpu_count() or 1), metavar="N", help="同時跑幾支，平常三支")
    ap.add_argument("--selftest", action="store_true", help="檢查這支自己會不會判錯")
    a = ap.parse_args()
    if sys.version_info < (3, 11):
        print(f"要 Python 3.11 以上，現在這個是 {sys.version.split()[0]}（{sys.executable}）。")
        return 2
    if a.selftest:
        return selftest()

    tests = find_tests(a.only)
    print(f"{len(tests)} 支，同時跑 {a.jobs} 支。Python {sys.version.split()[0]}", flush=True)
    t0 = time.monotonic()
    results = run_all(tests, a.jobs)
    failed = [r for r in results if r.why and not r.missing and not r.other_os]
    missing = [r for r in results if r.missing]
    for r in failed:
        details(r)
    table(results)
    print(f"\n{len(tests)} 支，過了 {sum(r.passed for r in results)} 條，花了 {time.monotonic() - t0:.0f} 秒。", end="")
    if not tests:
        print("一支測試都沒有找到，這不算過。")
        return 1
    if failed:
        print(f"沒過 {len(failed)} 支：{'、'.join(r.name for r in failed)}。", end="")
    if missing:
        print(f"沒跑成 {len(missing)} 支（缺東西，上面有寫缺什麼）。", end="")
    print("" if failed or missing else "全部都過。")
    return 1 if failed else 2 if missing else 0


if __name__ == "__main__":
    sys.exit(main())
