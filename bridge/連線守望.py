#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""連線守望 —— 定時檢查手錶和手機之間的連線，斷了先自己救，救不回來才出聲。

為什麼要有這支：
    **斷線的樣子跟正常一模一樣。** 有一次錶面正常、心率照收、電量正常、藍牙圖示亮著，
    而資料六個小時沒進手機。Galaxy Wearable 不會自己重連，也不會通知，
    它只是安靜地停在「未連接」的畫面等人去按。

## 設計：先自己修，修不好才出聲

```
每 10 分鐘 → 連著？ → 是 → 什麼都不做（不出聲就是好消息）
                    → 否 → 自己跑一次「手錶失聯救回來.sh」
                            → 成功 → 只寫日誌，不出聲
                            → 失敗 → **跳通知**
```

⚠ 為什麼「成功就不出聲」：一個一直在講話的監看，跟沒有監看一樣，
   人會學會忽略它。

⚠ 為什麼「失敗才出聲」而不是「一斷就出聲」：斷線很常見（走遠了、手機重開），
   多數會自己好。一斷就叫，等於訓練人忽略警報。

## 要先設定的（放環境變數，見 config/environment.example）

    WATCH_BLUETOOTH_MATCH   你的錶在 `adb shell dumpsys bluetooth_manager` 裡那一行的片段，
                            例如 XX:XX(Public。沒設就不跑：猜錯一支錶，會一直說沒事。
    WATCH_NOTICE_HOOK       救不回來時要跑的程式，會收到什麼見 notice.py。沒設就只印在畫面上。

用法：  python 連線守望.py           # 一直跑
        python 連線守望.py --once    # 檢查一次"""

from __future__ import annotations

import json
import os
import subprocess
_NO_WINDOW = subprocess.CREATE_NO_WINDOW if hasattr(subprocess, "CREATE_NO_WINDOW") else 0
import sys
import time
from datetime import datetime
from pathlib import Path

import notice
import 裝置
import utf8_output

HERE = Path(__file__).resolve().parent
LOG = HERE.parent / "生理資料" / "連線日誌.jsonl"
EVERY_MIN = 10
WATCH_BT = os.environ.get("WATCH_BLUETOOTH_MATCH", "")


def phone() -> str | None:
    try:
        return 裝置.找("phone")
    except 裝置.裝置不見了:
        return None


def linked(p: str) -> bool | None:
    """True=連著 False=斷了 None=問不到（手機的藍牙清單裡沒有這支錶）"""
    r = subprocess.run(
        [裝置.ADB, "-s", p, "shell", f"dumpsys bluetooth_manager | grep -m1 '{WATCH_BT}'"],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        stdin=subprocess.DEVNULL, creationflags=_NO_WINDOW)
    if "ACL BR/EDR:Y" in r.stdout:
        return True
    if "ACL BR/EDR:N" in r.stdout:
        return False
    return None


def note(**kw) -> None:
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"t": datetime.now().isoformat(timespec="seconds"), **kw},
                           ensure_ascii=False) + "\n")


def check() -> None:
    stamp = datetime.now().strftime("%H:%M:%S")
    p = phone()
    if not p:
        print(f"{stamp}  手機沒接上電腦，這次跳過")
        note(state="no_phone")
        return

    st = linked(p)
    if st is True:
        print(f"{stamp}  連著")
        note(state="ok")
        return
    if st is None:
        print(f"{stamp}  問不到狀態（手機的藍牙清單裡沒有「{WATCH_BT}」這一行）")
        note(state="unknown")
        return

    print(f"{stamp}  ⚠ 斷了 —— 自己救救看")
    r = 裝置.run_sh(HERE / "手錶失聯救回來.sh")
    if r.returncode == 0:
        note(state="recovered", out=(r.stdout or "")[-400:])
        print(f"{stamp}  救回來了（不出聲）")
        return
    why = next((line for line in reversed((r.stderr or r.stdout or "").splitlines()) if line.strip()), "").strip()
    print(f"{stamp}  ✗ 救不回來 —— 跳通知（{why or '沒說原因'}）")
    told = notice.send("手錶跟手機斷線了",
                       "自動重連失敗。手錶還在自己記錄、資料沒有丟，"
                       "但要有人去手機的 Galaxy Wearable 按「連接」。")
    note(state="failed", told=told, out=((r.stdout or "") + (r.stderr or ""))[-400:])


def main() -> None:
    utf8_output.on()
    if not WATCH_BT:
        sys.exit("請先設定環境變數 WATCH_BLUETOOTH_MATCH（說明在這支的檔頭和 config/environment.example）")
    once = "--once" in sys.argv
    while True:
        try:
            check()
        except Exception as e:
            print(f"  守望自己出錯了：{e}")
            note(state="watcher_error", err=str(e))
        if once:
            break
        time.sleep(EVERY_MIN * 60)


if __name__ == "__main__":
    main()
