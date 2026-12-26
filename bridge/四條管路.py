#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""四條管路 —— 一眼看出「今天是哪一段壞了」。

為什麼要有這支：
    每天會問的其實是同一件事：今天到底哪裡不對？而最早那幾次故障，答案有一個很清楚的形狀：

```
兩把鑰匙互相蓋掉        → 三星睡眠那條斷了三天，沒有任何紅燈
面板把「沒戴」畫成紅燈   → 喊狼來了，喊久了，真的紅也不會有人信
VPN 的防火牆擋掉區網     → 資料沒下來，訊息卻寫「找不到手機」
app 不在電池白名單       → 隨時可能被系統省電掉，而且不會報錯
```

**四次故障，沒有一次壞在手錶。** 同一段時間，手錶自己的紀錄是：
```
27 小時　84,658 筆　超過 3 分鐘的空檔：0 次
```

> **手錶是整條鏈裡最可靠的一環。所有的故障都發生在它後面的傳遞過程裡。**
> 而傳遞過程的每一段都是**安靜地壞** —— 沒有例外。

所以每天要看的不是「手錶好不好」，是**四條管路各自好不好**：
```
① 手錶 → 手機      Wearable Data Layer（藍牙）
② 手機 → 電腦      我們自己的 app，8788
③ 三星 → 手機      Health Connect（睡眠判讀）
④ 手錶 → 電腦      adb 無線偵錯（震動史、錄音）
```

⚠ **一條管路綠，不代表另一條綠。** 上面第一次故障就是這樣：
②④ 一直好的，所以每日檢查全程綠燈，而 ③ 躺了三天。

用法：
    python 四條管路.py"""

from __future__ import annotations

import datetime
import json
import pathlib
import subprocess
_NO_WINDOW = subprocess.CREATE_NO_WINDOW if hasattr(subprocess, "CREATE_NO_WINDOW") else 0
import urllib.error
import urllib.request

import safe_settings
import 裝置
import utf8_output

BASE = pathlib.Path(__file__).resolve().parent.parent / "生理資料"
橋 = BASE / "手錶橋接"
ADB = 裝置.ADB


def _談(base: str, path: str, token: str | None, t: float = 8.0) -> tuple[bool, str]:
    req = urllib.request.Request(base + path)
    if token:
        req.add_header("Authorization", "Bearer " + token)
    try:
        urllib.request.urlopen(req, timeout=t)
        return True, "通"
    except urllib.error.HTTPError as e:
        # ⚠ 401 是「有伺服器、鑰匙不對」，跟「沒人應」完全不同。
        #   混在一起就會把換鑰匙誤診成手機不見，往錯的方向查好幾天。
        return False, f"鑰匙不對（{e.code}）" if e.code in (401, 403) else f"有人應，但是回了 {e.code}"
    except Exception as e:
        return False, f"沒人應（{type(e).__name__}）"


def _鑰匙() -> str:
    """8788 那把鑰匙。設定檔剛好讀不到就丟例外，由 main() 印「查不到」：拿空的鑰匙去問，會被說成「鑰匙不對」。"""
    return safe_settings.read(橋 / "puller_config.json").get("token") or ""


def 手錶到手機() -> tuple[str, str]:
    """問**手機本人**：它最後一次寫入是什麼時候。

    第一版量錯了對象：它讀電腦上的副本，而副本只在 `watch_puller` 跑的時候才更新 ——
    所以它量的其實是②那條，不是①。當時顯示「最後一筆 42 分鐘前」，手機面板上明明是 1 分鐘前。

    **一個健康檢查量錯對象，比沒有檢查更危險** ——
    它會用綠燈或紅燈的權威，講一件它根本沒看的事。

    現在改成問手機的 `/status`：它回每個資料檔的 `modified`，
    那是**手機寫檔的時刻**，也就是藍牙那段真正的心跳。"""
    from 手機在哪 import 找手機
    day = datetime.datetime.now().strftime("%Y-%m-%d")
    token = _鑰匙()
    base, _ = 找手機(8788)
    if base is None:
        return "?", "連不到手機，所以問不到藍牙那段（這是「我沒看到」，不是「沒發生」）"
    req = urllib.request.Request(base + "/status")
    req.add_header("Authorization", "Bearer " + token)
    try:
        d = json.loads(urllib.request.urlopen(req, timeout=20).read().decode("utf-8"))
    except Exception as e:
        return "?", f"問不到：{e}"
    今 = [f for f in d.get("files", []) if f.get("day") == day]
    if not 今:
        return "⚠", f"手機上今天（{day}）還沒有檔案"
    f = 今[0]
    age = (d.get("now", 0) - f.get("modified", 0)) / 60000.0
    mb = f.get("bytes", 0) / 1_048_576
    if age <= 5:
        return "✅", f"手機 {age:.0f} 分鐘前還在寫（今天 {mb:.1f} MB）"
    if age <= 30:
        return "⚠", f"手機 {age:.0f} 分鐘前最後寫入（今天 {mb:.1f} MB）—— 手錶沒戴？"
    return "🔴", f"手機已經 {age/60:.1f} 小時沒寫東西了（今天 {mb:.1f} MB）—— 藍牙那段要查"


def 手機到電腦() -> tuple[str, str]:
    from 手機在哪 import 找手機
    token = _鑰匙()
    base, how = 找手機(8788)
    if base is None:
        return "🔴", how
    ok, why = _談(base, "/status", token)
    if not ok:
        return "🔴", why
    return ("✅" if how == "Wi-Fi" else "⚠"), (
        "Wi-Fi 直達" if how == "Wi-Fi" else f"{how}（線拔掉就斷）"
    )


def 三星到手機() -> tuple[str, str]:
    from 手機在哪 import 找手機
    token = _鑰匙()
    base, how = 找手機(8788)
    if base is None:
        return "🔴", "連不到手機，這條也就問不到"
    req = urllib.request.Request(base + "/sleep?days=2")
    req.add_header("Authorization", "Bearer " + token)
    try:
        d = json.loads(urllib.request.urlopen(req, timeout=30).read().decode("utf-8"))
    except Exception as e:
        return "🔴", f"問不到：{e}"
    if not d.get("ok"):
        return "🔴", str(d.get("why"))
    n = d.get("count", 0)
    if n == 0:
        # ⚠ 沒有睡眠記錄有好幾種原因（沒戴、沒同步、系統漏判），長得一模一樣，不可以說成「沒睡」
        return "⚠", "近兩天沒有睡眠記錄 —— 這是「沒記到」，不是「沒睡」"
    return "✅", f"近兩天 {n} 段睡眠"


def 手錶到電腦() -> tuple[str, str]:
    try:
        裝置.找("watch")
        return "✅", "無線偵錯連著（震動史、錄音靠這條）"
    except 裝置.沒有adb as e:
        return "🔴", str(e)
    except 裝置.裝置不見了:
        return "🔴", "手錶沒連上 —— 震動史跟錄音這次抓不到（它們過了就沒了）"
    except Exception as e:
        return "🔴", f"adb 叫不動：{e}"


def 電池白名單() -> tuple[str, str]:
    好 = []
    壞 = []
    try:
        r = subprocess.run([ADB, "devices"], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=25, creationflags=_NO_WINDOW)
        for line in (r.stdout or "").splitlines()[1:]:
            serial, _, state = line.partition("\t")
            if state.strip() != "device":      # 沒授權、離線的問不到，不能算成「不在白名單」
                continue
            # 問裝置本人是錶還是手機，不要用序號的長相猜：無線連著的錶，
            # 序號有時候是一個名字、有時候是 IP:5555，猜錯就會把錶的問題算到手機頭上
            ch = subprocess.run([ADB, "-s", serial, "shell", "getprop ro.build.characteristics"],
                                capture_output=True, text=True, encoding="utf-8", errors="replace",
                                timeout=20, creationflags=_NO_WINDOW)
            名 = "手錶" if "watch" in (ch.stdout or "") else "手機"
            g = subprocess.run([ADB, "-s", serial, "shell",
                                "dumpsys deviceidle whitelist"],
                               capture_output=True, text=True, encoding="utf-8",
                               errors="replace", timeout=30, creationflags=_NO_WINDOW)
            (好 if "watchbridge" in (g.stdout or "") else 壞).append(名)
    except Exception as e:
        return "?", f"查不到：{e}"
    if 壞:
        return "🔴", ("、".join(壞) + " 不在白名單 —— 系統可以在螢幕暗掉之後把橋接省電掉，"
                      "而且不會報錯。修：adb shell dumpsys deviceidle whitelist +com.example.watchbridge")
    if not 好:
        return "?", "沒有裝置連著，查不到"
    return "✅", "、".join(好) + " 都在白名單"


def main() -> None:
    utf8_output.on()
    print("═══ 四條管路 ═══")
    print("  ⚠ 一條綠不代表另一條綠：真的有過 ②④ 一直綠、而 ③ 躺了三天。\n")
    for 名, fn in (
        ("① 手錶 → 手機　藍牙", 手錶到手機),
        ("② 手機 → 電腦　8788", 手機到電腦),
        ("③ 三星 → 手機　睡眠", 三星到手機),
        ("④ 手錶 → 電腦　偵錯", 手錶到電腦),
    ):
        try:
            mark, why = fn()
        except Exception as e:      # 一條查不到，不能讓後面幾條也沒得看
            mark, why = "?", f"查不到：{type(e).__name__}：{e}"
        print(f"  {mark} {名}　{why}")
    mark, why = 電池白名單()
    print(f"\n  {mark} 電池白名單　{why}")
    print("\n  手錶通常是最可靠的一環，問題多半在它後面的傳遞過程 —— 而且每一段都是安靜地壞。")


if __name__ == "__main__":
    main()
