#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""設定差異 —— 在畫面上改一個設定，這支就學會那個設定**正確的 key 和正確的格式**。

為什麼要有這支：
    很多設定可以用 adb 直接改，但值要寫成什麼樣子，沒有文件可查。
    有一次照另一個鍵的樣子推格式，寫成：
```
app/com.samsung.android.wear.voicerecorder/...MainActivity     ← 推出來的
   com.samsung.android.wear.voicerecorder/...MainActivity      ← 在畫面上改、系統自己寫下的
```
    多了一個 `app/`。系統沒有報錯，只是**安靜地退回去開套件的預設畫面**，
    於是那個手勢開出來的是別的 app，當下還以為是這支錶不支援。

    **推格式是猜；讀畫面寫下的值是量。** 這支把「量」變成兩個指令。

用法：
    python 設定差異.py 前     # 改設定**之前**先拍一張
    （在手錶或 Galaxy Wearable 上改那個設定）
    python 設定差異.py 後     # 拍第二張，印出差在哪"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import 裝置
import utf8_output

HERE = Path(__file__).resolve().parent
SNAP = HERE.parent / "生理資料" / "設定快照"
# ⚠ 三個命名空間都拍。Samsung 把設定散在三處，只拍一個會漏掉，
#   而漏掉的症狀是「明明改了卻看不到差異」—— 比沒拍更誤導。
NS = ("global", "system", "secure")


def snap(w: str) -> dict:
    out = {}
    for ns in NS:
        for line in 裝置.sh(w, f"settings list {ns}").splitlines():      # 讀失敗會丟例外，不會存成一張空的快照
            if "=" in line:
                k, v = line.split("=", 1)
                # Phenotype_flags 是一坨幾千字的旗標，每次都在變，純噪音
                if k.strip() == "Phenotype_flags":
                    continue
                out[f"{ns}.{k.strip()}"] = v
    return out


def main() -> None:
    utf8_output.on()
    which = sys.argv[1] if len(sys.argv) > 1 else "前"
    try:
        w = 裝置.找("watch")
    except 裝置.裝置不見了 as e:
        sys.exit(str(e))

    SNAP.mkdir(parents=True, exist_ok=True)
    cur = snap(w)
    f = SNAP / f"{which}.json"
    f.write_text(json.dumps(cur, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"拍好了：{len(cur)} 個設定 → {f.name}")

    if which != "後":
        print("現在去手錶／Galaxy Wearable 上把那個設定改好，改完跑：")
        print("    python 設定差異.py 後")
        return

    before_f = SNAP / "前.json"
    if not before_f.exists():
        print("找不到「前」那張快照 —— 要先跑一次 `python 設定差異.py 前`")
        return
    before = json.loads(before_f.read_text(encoding="utf-8"))

    changed = [(k, before.get(k), v) for k, v in cur.items() if before.get(k) != v]
    gone = [k for k in before if k not in cur]

    if not changed and not gone:
        # ⚠ 這不代表設定沒有改：有些設定不在這三個命名空間裡
        #   （存在 app 自己的 SharedPreferences 或雲端）。要講清楚。
        print("\n這三個命名空間裡沒有任何變化。")
        print("**這不代表設定沒有改** —— 有些設定存在 app 自己的偏好檔或雲端，")
        print("`settings list` 看不到。那種就只能走 UI，adb 幫不上。")
        return

    print(f"\n=== 變了 {len(changed)} 個 ===")
    for k, old, new in changed:
        print(f"\n  {k}")
        print(f"     舊：{old}")
        print(f"     新：{new}")
        ns, key = k.split(".", 1)
        print(f"     → 以後要設就用："
              f"adb shell settings put {ns} {key} '{new}'")
    for k in gone:
        print(f"\n  {k}　（不見了）")


if __name__ == "__main__":
    main()
