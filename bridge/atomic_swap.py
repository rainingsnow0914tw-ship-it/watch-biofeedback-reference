# -*- coding: utf-8 -*-
"""atomic_swap.py —— 存檔先寫在旁邊，寫完了再整個換過去。

為什麼不直接寫在正本上
    直接寫等於先把正本清空，再一點一點填回去。這段時間裡：
      · 別的程式剛好來讀 → 讀到半個檔。JSON 少一個括號就整份解不開。
      · 寫到一半程式被關掉或停電 → 正本停在半個檔，原來的內容也沒了。
    先寫在旁邊、內容齊了才換名字，任何時候來看都是「舊的整份」或「新的整份」，沒有中間那種。

為什麼換名字還要重試（Windows 才有的坑）
    只要有別的程式正開著那個檔（防毒在掃、備份在抄、另一支工具在讀），Windows 會拒絕換檔，
    丟 PermissionError（WinError 5 或 32）。平常很少撞上，撞上也多半零點幾秒就過去，
    所以症狀是「偶爾有一筆沒存到」：同一支測試跑三次紅一次，再跑又綠了，很難抓。
    做法：被拒絕就等一下再試，一次比一次等久一點（0.03、0.06、0.09 秒……），最多 8 次、合起來不到一秒。
    真的一直換不過去就把例外丟出去。不能安靜吞掉：叫它的人要知道這次沒存成。這時正本一個字都沒動過。

用法：
    import atomic_swap
    atomic_swap.write_text(path, text)       # 平常用這個
    atomic_swap.write_bytes(path, data)
    atomic_swap.swap(tmp, path)              # 暫存檔已經自己寫好、只差換過去
"""
from __future__ import annotations

import os
import threading
import time
from pathlib import Path

TRIES = 8
STEP_S = 0.03


def swap(tmp, target, tries: int = TRIES) -> None:
    """把寫好的 tmp 換成 target。被拒絕就等一下再試，最後一次還不行就照原樣丟出 PermissionError。"""
    for i in range(tries):
        try:
            os.replace(tmp, target)
            return
        except PermissionError:
            if i == tries - 1:
                raise
            time.sleep(STEP_S * (i + 1))


def write_bytes(target, data: bytes, tries: int = TRIES) -> None:
    """整份換成 data。失敗會丟例外，正本不動，旁邊也不留垃圾。"""
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    # 暫存檔名帶程序和執行緒編號：兩支程式（或兩條執行緒）同時存同一個檔時，不能寫進同一份暫存檔，
    # 不然會你寫一半、我換過去，換出一份混在一起的東西。
    tmp = target.with_name(f"{target.name}.{os.getpid()}-{threading.get_ident()}.tmp")
    try:
        with open(tmp, "wb") as f:
            f.write(data)
            f.flush()
            # 先確定內容真的進了硬碟才換名字。少了這一步，停電後可能只剩一個「名字對、內容是空的」檔。
            os.fsync(f.fileno())
        swap(tmp, target, tries)
    except BaseException:            # 連 Ctrl+C 也要收拾，不留半個暫存檔
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def write_text(target, text: str, encoding: str = "utf-8", tries: int = TRIES) -> None:
    write_bytes(target, text.encode(encoding), tries)
