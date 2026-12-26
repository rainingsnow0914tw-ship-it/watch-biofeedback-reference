#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""改手機位址 —— 手機的位址記在兩個設定檔裡，這支一次改兩個，而且只改那一格。

    python 改手機位址.py                 # 看現在是什麼
    python 改手機位址.py 192.168.x.x     # 改成這個位址（換路由器、或改走 VPN 位址的時候用）

為什麼只改一格：有一次設定檔被整份覆蓋，把同一個檔裡的 token 也洗掉了，那條管路就此連不上。
    現在走 safe_settings：排隊、重讀一次、只換這一格。剛好讀不到就一個字都不寫，並且說「沒改成」。

改完不用重啟：兩支收集器每一輪都會重讀設定。平常也不用跑這支，它們找到手機會自己記；
掃不到的網路（例如手機走 VPN 的位址）才需要自己填。"""
import ipaddress
import sys
from pathlib import Path

import safe_settings
import utf8_output

ROOT = Path(__file__).resolve().parent.parent
FILES = [
    (ROOT / "生理資料" / "手錶橋接" / "puller_config.json", "ip",   "橋接 8788（原始資料、對講機、卡片）"),
    (ROOT / "生理資料" / "puller_config.json",               "host", "HC Webhook 8787（三星健康）"),
]


def main(argv: list[str]) -> int:
    new = argv[0].strip() if argv else None
    if new:
        try:
            ipaddress.ip_address(new)
        except ValueError:
            print(f"「{new}」不是一個位址。手機的 設定 → Wi-Fi → 目前連的那一個，裡面看得到，像 192.168 開頭的四段數字。")
            return 1
    failed = False
    for f, key, what in FILES:
        try:
            old = safe_settings.load(f).get(key)
            if new is None or new == old:
                print(f"  {what}：{key}={old or '（空的）'}")
                continue
            safe_settings.update(f, {key: new})
            print(f"✓ {what}：{key} {old or '（空的）'} → {new}")
        except FileNotFoundError:
            print(f"  {what}：還沒有設定檔（照 docs/BUILD.md 從 config/ 的範例複製一份），跳過")
        except (safe_settings.Unreadable, safe_settings.NotChanged) as e:
            print(f"✗ {what}：這次沒改成，{e}")
            failed = True
    return 1 if failed else 0


if __name__ == "__main__":
    utf8_output.on()
    sys.exit(main(sys.argv[1:]))
