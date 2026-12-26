# -*- coding: utf-8 -*-
"""notice.py —— 程式自己救不回來的時候，叫人。

用什麼聲音、怎麼跳，交給使用者自己的程式：把它的路徑放在環境變數 WATCH_NOTICE_HOOK。
    .ps1 會收到 -Title 和 -Body
    其他可以直接執行的程式，會收到標題、內文兩個參數
每一支要叫人的程式都從這裡叫，收到的東西才會一樣。以前兩支各叫各的，照其中一支寫好的腳本，另一支叫它就報錯。

沒設定就只印在畫面上，並且回 False。「沒有人被叫到」要讓叫它的程式知道，不能記成已經通知了。

為什麼不在這裡直接跳 Windows 的通知：程式的識別碼（AUMID）沒註冊的話，Windows 會收下呼叫、不報錯、
螢幕上什麼都沒有，日誌卻寫著已送出。所以交給一支你親眼看過它會跳的程式。"""
import os
import subprocess

_NO_WINDOW = subprocess.CREATE_NO_WINDOW if hasattr(subprocess, "CREATE_NO_WINDOW") else 0


def send(title: str, body: str, timeout: float = 30) -> bool:
    """回有沒有真的叫到（那支程式跑完，而且結束碼是 0）。"""
    hook = os.environ.get("WATCH_NOTICE_HOOK", "").strip()
    if not hook:
        print(f"  ⚠ 沒有設定 WATCH_NOTICE_HOOK，通知送不出去。要說的是：{title}。{body}")
        return False
    cmd = (["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", hook, "-Title", title, "-Body", body]
           if hook.lower().endswith(".ps1") else [hook, title, body])
    try:
        code: object = subprocess.run(cmd, capture_output=True, stdin=subprocess.DEVNULL, timeout=timeout, creationflags=_NO_WINDOW).returncode
    except (OSError, subprocess.TimeoutExpired) as e:
        code = type(e).__name__
    if code != 0:
        print(f"  ⚠ 通知程式沒跑成功（{code}）。要說的是：{title}。{body}")
    return code == 0
