#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""一行指令，把手機 App、錶 App 的測試真的全部跑過。不用手機、不用手錶、不連網路。

    python tools/run_app_tests.py                 跑全部（要先編好）
    python tools/run_app_tests.py --build         先編測試要的東西再跑
    python tools/run_app_tests.py --only Walk     只跑名字裡有這個字的
    python tools/run_app_tests.py --selftest      檢查這支自己會不會判錯
    python tools/run_app_tests.py --build -- --offline --max-workers=4      「--」後面的原樣交給 gradle

為什麼需要這支：這裡的 Kotlin 測試是「自帶 main、不用 JUnit」的寫法，`gradlew test` 不會跑它們，
還會很開心地回報成功 —— 綠燈，而一條都沒有跑。所以這支從原始碼找出每一支測試，一支一支真的執行：

    watch-app/<模組>/src/test/ 底下的 *Test.kt、*Test.java   用 java 跑
    watch-app/<模組>/src/test/ 底下的 *.test.js               用 node 跑（手機 App 的首頁是網頁；有的是讀原始碼對名字）

下面這些都算沒過，不會安靜放行：一條都沒跑到；印了 FAIL 但結束碼是 0；跑太久；
沒有自己的 main；還沒編好；原始碼改過卻還沒重編（跑到的會是舊的）。

需要：JDK 17～24（例如 21；25 太新，gradle 編不動）、Node.js。錶端另外要三星的 .aar 才編得過，見 docs/BUILD.md；
沒有的話，照 FOR-AI.md 的 3e 放兩個頂替的小檔也可以。
結束碼：0＝全過。1＝有測試沒過。2＝沒有測試沒過，但缺東西、有的跑不起來。
"""
from __future__ import annotations

import argparse
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

APP = Path(__file__).resolve().parent.parent / "watch-app"
TIMEOUT_S = 120
MIN_JAVA, MAX_JAVA = 17, 24         # 上限是 gradle 的：這個專案用的 8.14 最高吃到 24。已經編好的，用更新的 java 跑沒問題
GET_JAVA = f"要 {MIN_JAVA}～{MAX_JAVA} 的 JDK（例如 21），裝好把 JAVA_HOME 指過去，見 docs/BUILD.md。"
STAND_IN = "wear/src/main/java/com/samsung/android/service/health/tracking/data/TrackerUserProfile.kt"      # 沒有三星套件時的頂替檔
STAMP = "app_tests_stamp.txt"      # 記在 <模組>/build/ 裡：上次編的是哪一版原始碼


@dataclass
class Result:
    name: str
    passed: int = 0
    failed: int = 0
    why: str = ""                  # 空的＝過了
    missing: bool = False          # True＝缺東西所以沒跑，不是測試沒過
    note: str = ""
    seconds: float = 0.0


# ── 判斷一支測試的輸出 ──────────────────────────────────────────
def judge(name: str, out: str, code: int | None) -> Result:
    """只看它印了什麼、結束碼是多少。code=None 代表跑太久被停掉。"""
    lines = out.splitlines()
    r = Result(name, sum(bool(re.match(r"PASS\b", l)) for l in lines), sum(bool(re.match(r"FAIL\b", l)) for l in lines))
    r.note = next((l.strip() for l in lines if l.startswith("SKIP")), "")
    total = re.search(r"(\d+)/(\d+) passed", out)
    if total and not r.passed:                                   # 有的測試只印最後一行「8/8 passed」
        r.passed = int(total.group(1))
    if total and int(total.group(1)) < int(total.group(2)):
        r.failed = max(r.failed, int(total.group(2)) - int(total.group(1)))
    if code is None:
        r.why = f"跑超過 {TIMEOUT_S} 秒，停掉了"
    elif r.failed:
        first = next((l for l in lines if re.match(r"FAIL\b", l)), "")
        r.why = f"{r.failed} 條沒過" + (f"，第一條：{first[4:].strip()[:120]}" if first else "")
    elif code != 0:
        last = next((l.strip() for l in lines if "Exception" in l or "Error" in l), "")
        r.why = f"過了 {r.passed} 條之後停住（結束碼 {code}）" + (f"：{last[:200]}" if last else "")
    elif r.passed == 0:
        r.why = "一條都沒有跑到"
    return r


# ── 找測試、找工具 ──────────────────────────────────────────────
def find_tests() -> tuple[list[Path], list[Path]]:
    jvm = sorted(p for ext in ("kt", "java") for p in APP.glob(f"*/src/test/**/*Test.{ext}"))
    return jvm, sorted(APP.glob("*/src/test/**/*.test.js"))


def module_of(src: Path) -> str:
    return src.relative_to(APP).parts[0]


def main_class(src: Path) -> str | None:
    """這支測試的完整類別名稱；沒有自己的 main 就回 None。"""
    text = src.read_text(encoding="utf-8")
    if not re.search(r"\bfun main\s*\(|static void main\s*\(", text):
        return None
    pkg = re.search(r"^\s*package\s+([\w.]+)", text, re.M)
    name = src.stem if re.search(rf"\b(?:object|class)\s+{re.escape(src.stem)}\b", text) else src.stem + "Kt"
    return f"{pkg.group(1)}.{name}" if pkg else name


def java_major(java: Path) -> int:
    try:
        out = subprocess.run([str(java), "-version"], capture_output=True, text=True, errors="replace", timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return 0
    m = re.search(r'version "(\d+)(?:\.(\d+))?', out.stderr + out.stdout)
    return 0 if not m else int(m.group(2) or 0) if m.group(1) == "1" else int(m.group(1))


def pick_java(found: list[tuple[Path, int]]) -> tuple[Path | None, str]:
    """照順序挑第一個版本剛好的；都太新就先拿來跑（要編的時候 build() 會講）。回 (java, 挑不到時的說明)。"""
    for fits in (lambda v: MIN_JAVA <= v <= MAX_JAVA, lambda v: v > MAX_JAVA):
        for java, ver in found:
            if fits(ver):
                return java, ""
    old = "、".join(f"{j}（{v or '看不出版本'}）" for j, v in found)
    return None, (f"找到的 java 太舊：{old}。" if found else "找不到 java。") + GET_JAVA


def find_java() -> tuple[Path | None, str]:
    """先看 JAVA_HOME，再看 PATH，再看 Android Studio 自己帶的。"""
    exe = "java.exe" if os.name == "nt" else "java"
    homes = [os.environ.get("JAVA_HOME")]
    for var in ("ProgramFiles", "LOCALAPPDATA"):
        if os.environ.get(var):
            homes += [os.path.join(os.environ[var], *p) for p in (("Android", "Android Studio", "jbr"), ("Programs", "Android Studio", "jbr"))]
    homes += ["/Applications/Android Studio.app/Contents/jbr/Contents/Home", "/opt/android-studio/jbr", "/usr/local/android-studio/jbr",
              str(Path.home() / "android-studio" / "jbr")]
    cands = [Path(h) / "bin" / exe for h in homes if h]
    if shutil.which("java"):
        cands.insert(1 if os.environ.get("JAVA_HOME") else 0, Path(shutil.which("java")))
    return pick_java([(c, java_major(c)) for c in cands if c.is_file()])


def find_stdlib() -> tuple[Path | None, str]:
    """Kotlin 的標準函式庫：gradle 編過一次就會在它的快取裡。"""
    root = Path(os.environ.get("GRADLE_USER_HOME") or Path.home() / ".gradle") / "caches/modules-2/files-2.1/org.jetbrains.kotlin/kotlin-stdlib"
    want = re.search(r'org\.jetbrains\.kotlin\.android"\)\s+version\s+"([\d.]+)"', (APP / "build.gradle.kts").read_text(encoding="utf-8"))
    for ver in ([want.group(1)] if want else []) + ["*"]:
        hits = sorted(p for p in root.glob(f"{ver}/*/kotlin-stdlib-*.jar") if "sources" not in p.name)
        if hits:
            return hits[-1], ""
    return None, f"找不到 kotlin-stdlib（找過 {root}）。先編一次就會有：加 --build。"


# ── 編好了沒 ────────────────────────────────────────────────────
def far(p: Path) -> str:
    """Windows 上超過 260 字的路徑要這樣寫才摸得到。Kotlin 編出來的檔名很長，專案放深一點就會碰到。"""
    return "\\\\?\\" + str(p.resolve()) if os.name == "nt" else str(p)


def class_dirs(mod: str) -> list[Path]:
    b = APP / mod / "build"
    dirs = [b / "tmp/kotlin-classes/debug", b / "tmp/kotlin-classes/debugUnitTest"]
    for v in ("debug", "debugUnitTest"):
        dirs += sorted((b / "intermediates/javac" / v).glob("**/classes"))
    return [d for d in dirs if d.is_dir()]


def sources(mod: str) -> list[Path]:
    return sorted(p for ext in ("kt", "java") for p in (APP / mod / "src").glob(f"**/*.{ext}"))


def fingerprint(mod: str) -> str:
    h = hashlib.sha256()
    for p in sources(mod):
        h.update(p.relative_to(APP).as_posix().encode() + b"\0" + p.read_bytes().replace(b"\r\n", b"\n") + b"\0")
    return h.hexdigest()


def is_stale(mod: str) -> bool:
    """原始碼是不是比編好的新。切換分支只動到檔案時間、內容沒變的，靠上次 --build 記的指紋認出來。"""
    stamp = APP / mod / "build" / STAMP
    if stamp.is_file() and stamp.read_text(encoding="utf-8").strip() == fingerprint(mod):
        return False
    built = max((os.stat(far(c)).st_mtime for d in class_dirs(mod) for c in d.rglob("*.class")), default=0)
    return max((s.stat().st_mtime for s in sources(mod)), default=0) > built


def why_not_built(said: str) -> str:
    """從 gradle 印的一大篇裡，挑出人看得懂的那一句。"""
    if "SDK location not found" in said:
        return "找不到 Android SDK。裝好 Android Studio 之後，照 docs/BUILD.md 的「告訴它 SDK 在哪裡」建一個 watch-app/local.properties，或設環境變數 ANDROID_HOME"
    lines = [l.strip() for l in said.splitlines() if l.strip()]
    bad = [l for i, l in enumerate(lines) if re.match(r"e: |.*error:", l) or lines[i - 1:i] == ["* What went wrong:"]]
    return "編不過：" + " ／ ".join(b[:200] for b in bad[:3] or lines[-2:] or ["gradle 什麼都沒說"])


def no_samsung(app: Path) -> str:
    """錶端編得過嗎：要有三星的 .aar，或照 FOR-AI.md 的 3e 放了頂替的小檔。回空字串＝可以編，不然回原因。"""
    if list((app / "wear/libs").glob("*.aar")) or (app / STAND_IN).is_file():
        return ""
    return ("watch-app/wear/libs/ 裡沒有三星的 .aar，錶端編不過。要自己到三星的開發者網站下載，見 docs/BUILD.md；"
            "只想先編得過，照 FOR-AI.md 的 3e 放兩個小檔")


def build(mod: str, java: Path, extra: list[str]) -> str:
    """用專案自己的 gradlew 編這個模組的測試。回空字串＝成功，不然回原因。"""
    if mod == "wear" and (why := no_samsung(APP)):
        return why
    ver = java_major(java)
    if ver > MAX_JAVA:
        return f"{java} 是 java {ver}，太新了，這個專案的 gradle 編不動。{GET_JAVA}"
    gradlew = APP / ("gradlew.bat" if os.name == "nt" else "gradlew")
    cmd = [str(gradlew), "--console=plain", *extra, f":{mod}:compileDebugUnitTestKotlin", f":{mod}:compileDebugUnitTestJavaWithJavac"]
    before = fingerprint(mod)
    try:
        p = subprocess.run(cmd if os.name == "nt" else ["sh", *cmd], cwd=APP, env={**os.environ, "JAVA_HOME": str(java.parent.parent)},
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
    except OSError as e:
        return f"叫不動 {gradlew.name}：{e}"
    if p.returncode:
        return why_not_built(p.stdout + "\n" + p.stderr)
    (APP / mod / "build" / STAMP).write_text(before, encoding="utf-8")
    return ""


# ── 真的跑 ──────────────────────────────────────────────────────
def execute(name: str, cmd: list[str]) -> Result:
    t0 = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="app_tests_") as tmp:      # 在暫存資料夾跑，測試就算寫檔也不會弄到專案
        try:
            p = subprocess.run(cmd, cwd=tmp, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=TIMEOUT_S)
            out, code = p.stdout + "\n" + p.stderr, p.returncode
        except subprocess.TimeoutExpired as e:
            out, code = (e.stdout or b"").decode("utf-8", "replace") if isinstance(e.stdout, bytes) else e.stdout or "", None
        except OSError as e:
            return Result(name, why=f"叫不起來：{e}", missing=True)
    r = judge(name, out, code)
    r.seconds = time.monotonic() - t0
    return r


def run_all(only: str, do_build: bool, gradle_args: list[str]) -> list[Result]:
    jvm, js = find_tests()
    jvm, js = ([p for p in g if only.lower() in p.name.lower()] for g in (jvm, js))
    results: list[Result] = []
    show = lambda r: (results.append(r), print_line(r))

    java, why_java = find_java() if jvm else (None, "")
    build_errors: dict[str, str] = {}
    if do_build and java:
        for mod in sorted({module_of(p) for p in jvm}):
            print(f"編 {mod}…", flush=True)
            build_errors[mod] = build(mod, java, gradle_args)
            if build_errors[mod]:
                print(f"  {build_errors[mod]}")
    std, why_std = find_stdlib() if jvm else (None, "")

    for mod in sorted({module_of(p) for p in jvm}):
        print(f"\n{mod}（Kotlin／Java）")
        dirs = class_dirs(mod)
        stale = not do_build and bool(dirs) and is_stale(mod)
        for src in (p for p in jvm if module_of(p) == mod):
            name, cls = src.stem, main_class(src)
            if cls is None:
                show(Result(name, why="沒有自己的 main，誰都不會跑到它"))
            elif not java or not std:
                show(Result(name, why=why_java or why_std, missing=True))
            elif build_errors.get(mod):
                show(Result(name, why="這個模組沒編成功，見上面", missing=True))
            elif not any(os.path.isfile(far(d / (cls.replace(".", "/") + ".class"))) for d in dirs):
                show(Result(name, why=f"還沒編好（找不到 {cls}）。加 --build", missing=True))
            elif stale:
                show(Result(name, why="原始碼改過、還沒重編，現在跑到的會是舊的。加 --build", missing=True))
            else:
                show(execute(name, [str(java), "-Dfile.encoding=UTF-8", "-Dstdout.encoding=UTF-8", "-Dstderr.encoding=UTF-8",
                                    "-cp", os.pathsep.join(map(str, [*dirs, std])), cls]))
    node = shutil.which("node")
    for mod in sorted({module_of(p) for p in js}):
        print(f"\n{mod}（node）")
        for src in (p for p in js if module_of(p) == mod):
            show(execute(src.name, [node, str(src)]) if node else Result(src.name, why="找不到 node。裝 Node.js（https://nodejs.org）", missing=True))
    return results


def print_line(r: Result) -> None:
    if r.why:
        print(f"  {'缺' if r.missing else '沒過'}  {r.name:<28} {r.why}", flush=True)
    else:
        print(f"  過    {r.name:<28} {r.passed:>3} 條  {r.seconds:4.1f} 秒" + (f"　{r.note}" if r.note else ""), flush=True)


# ── 檢查自己 ────────────────────────────────────────────────────
def selftest() -> int:
    """這支最怕的是「把沒跑的說成過了」。每一種該抓的情況都假裝一次。"""
    total = bad = 0

    def say(good: bool, name: str, got: object = "") -> None:
        nonlocal total, bad
        total, bad = total + 1, bad + (not good)
        print(f"PASS {name}" if good else f"FAIL {name} → {got}")

    for name, out, code, ok, n in [
        ("全部都過", "PASS a\nPASS b\nALL 2 PASSED", 0, True, 2),
        ("只印最後一行 8/8", "XTest 8/8 passed", 0, True, 8),
        ("總結裡寫 0 FAIL 不算有一條沒過", "PASS a\n1 PASS / 0 FAIL", 0, True, 1),
        ("什麼都沒印、結束碼 0", "", 0, False, 0),
        ("只有標題、一條都沒跑", "XTest\n0/0 passed", 0, False, 0),
        ("印了 FAIL、結束碼卻是 0", "PASS a\nFAIL b\n1 PASS / 1 FAIL", 0, False, 1),
        ("7/8 passed、結束碼卻是 0", "7/8 passed", 0, False, 7),
        ("跑到一半丟例外", 'PASS a\nException in thread "main" java.lang.IllegalStateException: got 3', 1, False, 1),
        ("跑太久", "PASS a", None, False, 1),
    ]:
        r = judge("x", out, code)
        say((not r.why) == ok and r.passed == n, name, r)
    for name, vers, want in [
        ("java：太舊的跳過，挑到合用的", (8, 21), 21),
        ("java：太新的先不挑，後面有剛好的", (25, 21), 21),
        ("java：只有太新的 → 還是拿來跑編好的", (8, 25), 25),
        ("java：只有太舊的 → 講清楚要哪一版", (8, 0), None),
        ("java：一個都沒有 → 也講清楚", (), None),
    ]:
        java, why = pick_java([(Path(f"java{v}"), v) for v in vers])
        say(java == Path(f"java{want}") and not why if want else java is None and GET_JAVA in why, name, (java, why))
    for name, said, want in [
        ("編不過：沒有 Android SDK，要說去哪裡設", "* What went wrong:\nA problem occurred\n> SDK location not found. Define a valid…", "docs/BUILD.md"),
        ("編不過：程式寫錯，印出是哪一行", "> Task x\ne: file:///a/B.kt:3:7 Unresolved reference 'foo'\n\n* What went wrong:\nExecution failed for task ':mobile:x'", "B.kt:3:7"),
        ("編不過：別的原因，印出 gradle 說哪裡錯", "FAILURE: Build failed with an exception.\n\n* What went wrong:\nCould not resolve all files\n\n* Try:\n> Run with --info", "Could not resolve all files"),
        ("編不過：認不得的，至少印最後兩行", "aaa\nbbb", "aaa ／ bbb"),
        ("編不過：什麼都沒印", "", "什麼都沒說"),
    ]:
        say(want in why_not_built(said), name, why_not_built(said))
    for name, put, ok in [
        ("錶端：三星套件和頂替檔都沒有，要說去哪裡拿", "", False),
        ("錶端：有三星套件，可以編", "wear/libs/made-up.aar", True),
        ("錶端：沒有套件，但放了頂替的小檔，可以編", STAND_IN, True),
    ]:
        with tempfile.TemporaryDirectory(prefix="app_tests_") as tmp:
            if put:
                (Path(tmp) / put).parent.mkdir(parents=True)
                (Path(tmp) / put).touch()
            why = no_samsung(Path(tmp))
        say(why == "" if ok else "docs/BUILD.md" in why and "FOR-AI.md" in why, name, why)
    jvm, js = find_tests()
    say(bool(jvm) and bool(js) and all(main_class(p) for p in jvm), f"找得到測試，而且每一支都有自己的 main（Kotlin／Java {len(jvm)} 支、node {len(js)} 支）")
    print(f"{total - bad}/{total} passed")
    return 1 if bad else 0


def main() -> int:
    for s in (sys.stdout, sys.stderr):
        s.reconfigure(encoding="utf-8", errors="replace")
    argv, gradle_args = sys.argv[1:], []
    if "--" in argv:
        gradle_args, argv = argv[argv.index("--") + 1:], argv[:argv.index("--")]
    ap = argparse.ArgumentParser(description="跑手機 App 和錶 App 的全部測試", formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    ap.add_argument("--build", action="store_true", help="先用 gradlew 編好測試再跑")
    ap.add_argument("--only", default="", metavar="字", help="只跑檔名裡有這個字的")
    ap.add_argument("--selftest", action="store_true", help="檢查這支自己會不會判錯")
    a = ap.parse_args(argv)
    if a.selftest:
        return selftest()
    results = run_all(a.only, a.build, gradle_args)
    failed = [r for r in results if r.why and not r.missing]
    missing = [r for r in results if r.missing]
    print(f"\n{len(results)} 支，過了 {sum(r.passed for r in results)} 條。", end="")
    if not results:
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
