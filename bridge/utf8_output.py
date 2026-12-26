# -*- coding: utf-8 -*-
"""utf8_output.py —— 讓中文印得出來，也讓接走輸出的那一支讀得懂。

為什麼每一支都要做
    直接在視窗裡跑，中文是好的。輸出一接到別的程式或檔案（排程、AI 助手、`> 紀錄.txt`），Windows 就改用系統的編碼：
      · 繁體中文的 Windows 是 cp950。接走的人照 UTF-8 讀，整段是亂碼；印到 ✅ 這種 cp950 沒有的字，整支當場停掉。
      · 英文的 Windows，第一個中文字就停掉，連 --help 都印不出來。
    所以自己在視窗裡試永遠是好的，壞掉的都是別人接走的時候。
    stdout 和 stderr 要一起換。失敗的訊息走 stderr，只換前面那個的話，偏偏是出錯的時候看不懂。

用法（每一支可以單獨跑的程式，一開始叫一次）：
    import utf8_output
    utf8_output.on()"""
import sys


def on() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass          # 用 pythonw 跑的時候沒有視窗，stdout 是空的
