#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""找裝置、跟裝置說話。**共用的，因為同一個 bug 在八支程式裡各寫了一次。**

那一次是這樣發現的：錶上明明有兩段錄音，程式卻印「手錶上目前沒有任何錄音檔」。
去查才發現兩個疊在一起的 bug：

```
① adb devices -l 的序號長這樣：
       adb-XXXXXXXXXXX-xxxxxx (2)._adb-tls-connect._tcp device product:... model:SM_R...
   **序號裡面有空格**（那個 "(2)" 是 mDNS 撞名時加的）。
   而八支程式都寫 line.split()[0]，只切到第一個空格 → 之後每一條 adb 指令都失敗。

② 失敗之後 sh() 回空字串，呼叫端又把空字串當成「找不到東西」，
   於是印出一句假的、而且很肯定的話。
```

> 🔴 第二個才是真正嚴重的：**「我沒辦法看」跟「我看了，沒有」長得一模一樣。**
>
> 這條在這個專案已經咬過很多次（三星沒送 vs 我們濾光了、
> 手錶斷線 vs 沒有震動記錄）。所以這裡的 sh() **失敗一定要炸出來**，不准回空字串。

adb 在哪、跑 .sh 用的 sh 在哪，也只在這裡決定（find_adb、find_sh），每一支都來問同一個答案。.sh 自己要找 adb，走的是 adb_path.sh，順序一樣。"""

from __future__ import annotations

import os
import shutil
import signal
import subprocess
_NO_WINDOW = subprocess.CREATE_NO_WINDOW if hasattr(subprocess, "CREATE_NO_WINDOW") else 0
from pathlib import Path


def find_adb() -> str:
    """adb 在哪。環境變數 ADB 有指定就只用那一支（完整路徑、或 PATH 裡的名字都可以），找不到也不偷偷換成別支。
    沒指定才自己找：先看 Android Studio 裝的那一支，再看 PATH。"""
    told = os.environ.get("ADB")
    if told:
        return shutil.which(told) or told
    studio = Path(os.environ.get("LOCALAPPDATA", "")) / "Android" / "Sdk" / "platform-tools" / "adb.exe"
    return str(studio) if studio.exists() else shutil.which("adb") or str(studio)


ADB = find_adb()


def find_sh() -> str | None:
    """跑 .sh 用的 sh 在哪，沒有就回 None。
    Windows 的 Git 平常只把 git 放進 PATH，不放 sh。從 Git Bash 開的程式找得到，從工作排程器或 PowerShell 開的就找不到：
    自己坐在前面試都是好的，掛著跑的那一份卻叫不起來。所以從 git 的位置找回去。
    也不要改找 bash：裝了 WSL 的電腦上，找到的會是 Linux 那一個，它看不懂這台電腦的路徑。"""
    if os.name == "nt":
        git = shutil.which("git")
        for up in Path(git).resolve().parents if git else []:
            if (up / "bin" / "sh.exe").exists():
                return str(up / "bin" / "sh.exe")
    return shutil.which("sh")


def run_sh(script: Path, *args: str, timeout: float = 600) -> subprocess.CompletedProcess:
    """跑一支 .sh。這台沒有 sh、或跑太久，也照樣回一個結束碼不是 0 的結果，原因放在 stderr，不丟例外：
    叫它的程式後面都還有事要做（叫人、接著收資料），不能停在這裡。"""
    sh, cmd = find_sh(), [str(script), *args]
    if not sh:
        return subprocess.CompletedProcess(cmd, 127, "", "這台電腦沒有 sh，跑不動 .sh。Windows 請裝 Git for Windows。")
    try:
        p = subprocess.Popen([sh, *cmd], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace",
                             cwd=str(script.parent), creationflags=_NO_WINDOW, start_new_session=os.name != "nt")
    except OSError as e:
        return subprocess.CompletedProcess(cmd, 126, "", f"叫不動 {sh}：{e}")
    try:
        out, err = p.communicate(timeout=timeout)
        return subprocess.CompletedProcess(cmd, p.returncode, out, err)
    except subprocess.TimeoutExpired:
        # 只停 sh 不夠：卡住的通常是它開出去的 adb，那支還握著輸出，這裡會陪著一直等
        if os.name == "nt":
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True, creationflags=_NO_WINDOW)
        else:
            os.killpg(p.pid, signal.SIGKILL)
        try:
            p.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            pass
        return subprocess.CompletedProcess(cmd, 124, "", f"{script.name} 跑了 {timeout:.0f} 秒還沒結束，先不等了。")


# 用型號分手錶和手機。同一台有時候回底線、有時候回連字號，兩種都要認。
WATCH_MODELS = tuple(f"model:SM{x}{c}" for x in "_-" for c in "RL")        # Galaxy Watch
PHONE_MODELS = tuple(f"model:SM{x}{c}" for x in "_-" for c in "SFAGN")     # Galaxy 手機


class 裝置不見了(Exception):
    """找不到裝置。**跟「裝置上沒有那個東西」是兩件事，不要混。**"""


class 沒有adb(裝置不見了):
    """這台電腦找不到 adb。去檢查線有沒有插好是沒用的，要分開講。"""


class 指令失敗(Exception):
    """adb 指令沒跑成功。**不准把它當成「結果是空的」。**"""


def serial_of(line: str) -> str:
    """從 `adb devices -l` 的一行取出序號。

    ⚠ 不可以用 `line.split()[0]` —— mDNS 的序號含空格（見檔頭）。
    ⚠ 也不可以用 tab 切：`devices -l` 是用空白對齊的，沒有 tab，整行都會被當成序號。
    序號是「` device `（或其他狀態）之前的全部」。"""
    for state in (" device ", " offline ", " unauthorized ", " authorizing "):
        if state in line:
            return line.split(state)[0].strip()
    return line.split()[0]


def 找(kind: str = "watch") -> str:
    """kind：watch 或 phone。回它的序號；找不到就丟例外，不回 None（免得拿著 None 繼續往下做）。"""
    want = WATCH_MODELS if kind == "watch" else PHONE_MODELS
    try:
        r = subprocess.run([ADB, "devices", "-l"], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", creationflags=_NO_WINDOW)
    except FileNotFoundError:
        raise 沒有adb(f"這台電腦找不到 adb（{ADB}）。裝 Android platform-tools，或用環境變數 ADB 說它在哪。") from None
    for line in r.stdout.splitlines()[1:]:
        if not line.strip() or " device " not in line:
            continue
        if any(w in line for w in want):
            return serial_of(line)
    raise 裝置不見了(
        f"找不到{'手錶' if kind == 'watch' else '手機'}。"
        + ("手錶要開無線偵錯；如果 mDNS 有廣播卻連不上，多半是配對記錄掉了，"
           "要用 `sh 配對並裝新版.sh <六位數>` 重新配對。" if kind == "watch"
           else "手機要用 USB 接上並允許偵錯。")
    )


def sh(serial: str, cmd: str, 容許失敗: bool = False) -> str:
    """在裝置上跑一行 shell。

    ⚠ **預設失敗就丟例外。** 這是刻意的 ——
      回空字串會讓呼叫端把「我沒辦法看」寫成「我看了，沒有」。
      真的想要「失敗當空的」，再明確傳 容許失敗=True。"""
    r = subprocess.run([ADB, "-s", serial, "shell", cmd],
                       capture_output=True, text=True, encoding="utf-8",
                       errors="replace", stdin=subprocess.DEVNULL, creationflags=_NO_WINDOW)
    out = (r.stdout or "").replace("\r", "")
    if r.returncode != 0:
        if 容許失敗:
            return out
        raise 指令失敗(f"adb -s {serial} shell {cmd[:60]}…\n"
                       f"  離開碼 {r.returncode}\n  stderr: {(r.stderr or '').strip()[:200]}")
    return out
