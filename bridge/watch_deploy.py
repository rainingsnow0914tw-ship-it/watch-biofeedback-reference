#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""watch_deploy.py —— 手錶一上線就立刻裝好、授權、啟動，全部一氣呵成

為什麼要一氣呵成：
    手錶的無線偵錯**非常短命**。實測過連上之後不到十秒就掉，
    以至於「先 connect、再 install」兩個指令中間那幾秒就足以失敗：

        第 0 秒  ✅ 手錶已連上
        第 7 秒  adb install → device not found

    所以不能分兩步。這支把「等待 → 連線 → 安裝 → 授權 → 啟動」
    全部綁在一起，抓到連線的那一刻就把事情做完。

用法：
    python watch_deploy.py                       # 裝預設的 APK
    python watch_deploy.py --apk <路徑>
    python watch_deploy.py --no-launch           # 只裝不啟動

手錶那邊要做的（做完就可以走人）：
    手錶關藍牙 → 設定 → 開發人員選項 → ADB 偵錯 + 無線偵錯 都打開"""

from __future__ import annotations

import argparse
import re
import subprocess
_NO_WINDOW = subprocess.CREATE_NO_WINDOW if hasattr(subprocess, "CREATE_NO_WINDOW") else 0
import sys
import time
from datetime import datetime
from pathlib import Path

import 裝置
import utf8_output

ADB = 裝置.ADB
PKG = "com.example.watchbridge"
DEFAULT_APK = (Path(__file__).resolve().parent.parent /
               "watch-app" / "wear" / "build" / "outputs" / "apk" / "debug" /
               "wear-debug.apk")
PERMS = ["android.permission.BODY_SENSORS",
         "android.permission.BODY_SENSORS_BACKGROUND"]


def adb(*args: str, timeout: int = 120) -> tuple[int, str]:
    try:
        r = subprocess.run([ADB, *args], capture_output=True, text=True,
                           timeout=timeout, encoding="utf-8", errors="replace", creationflags=_NO_WINDOW)
        return r.returncode, (r.stdout or "") + (r.stderr or "")
    except Exception as e:
        return 1, str(e)


def stamp() -> str:
    return datetime.now().strftime("%H:%M:%S")


def watch_serial() -> str | None:
    """已連上的手錶。用型號認，不用序號的長相猜：
    自動連上的錶，序號是一個名字；用下面 connect 連上的，序號是 IP:埠。"""
    try:
        return 裝置.找("watch")
    except 裝置.裝置不見了:
        return None


def discover() -> list[str]:
    _, out = adb("mdns", "services")
    return re.findall(r"_adb-tls-connect\._tcp\s+(\d+\.\d+\.\d+\.\d+:\d+)", out)


def deploy(serial: str, apk: Path, launch: bool) -> bool:
    """連上的當下立刻做完所有事。中間不留空窗。"""
    print(f"[{stamp()}] 安裝中…")
    code, out = adb("-s", serial, "install", "-r", str(apk), timeout=180)
    if "Success" not in out:
        print(f"[{stamp()}] ✗ 安裝失敗：{out.strip()[:160]}")
        return False
    print(f"[{stamp()}] ✅ 安裝成功")

    for p in PERMS:
        adb("-s", serial, "shell", "pm", "grant", PKG, p, timeout=20)
    _, out = adb("-s", serial, "shell", "dumpsys", "package", PKG, timeout=30)
    for line in out.splitlines():
        if "BODY_SENSORS" in line and "granted" in line:
            print(f"[{stamp()}]    {line.strip()[:70]}")

    if launch:
        adb("-s", serial, "shell", "am", "start", "-n",
            f"{PKG}/.MainActivity", timeout=20)
        print(f"[{stamp()}] ✅ 已啟動")
    return True


def main() -> None:
    ap = argparse.ArgumentParser(description="手錶一上線就立刻部署")
    ap.add_argument("--apk", default=str(DEFAULT_APK))
    ap.add_argument("--timeout", type=int, default=300)
    ap.add_argument("--no-launch", action="store_true")
    args = ap.parse_args()

    apk = Path(args.apk)
    if not apk.exists():
        print(f"找不到 APK：{apk}")
        sys.exit(1)

    print(f"\n  APK　{apk.name}（{apk.stat().st_size/1_048_576:.1f} MB）")
    print("  在等手錶。手錶上：關藍牙 → 開發人員選項 → ADB 偵錯 + 無線偵錯\n")

    start = time.time()
    while time.time() - start < args.timeout:
        s = watch_serial()
        if s:
            if deploy(s, apk, not args.no_launch):
                return
            time.sleep(3)
            continue

        for addr in discover():
            adb("connect", addr, timeout=15)
            # 連上之後**不等**、不印訊息，直接做事 —— 空窗就是失敗
            s = watch_serial()
            if s:
                print(f"[{stamp()}] 抓到 {s}")
                if deploy(s, apk, not args.no_launch):
                    return
        time.sleep(2)

    print(f"[{stamp()}] 等了 {args.timeout} 秒還沒成功。"
          f"手錶的無線偵錯可能又自己關掉了。")


if __name__ == "__main__":
    utf8_output.on()
    main()
