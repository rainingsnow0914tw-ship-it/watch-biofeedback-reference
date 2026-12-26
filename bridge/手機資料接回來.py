#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""手機資料接回來 —— 從手機拉三星判的睡眠（和 Health Connect 的其他資料），接不上時講清楚怎麼修。

為什麼要有這支：
    有一次手機那條管路從某一刻起一直回 401，
    連續三天一筆資料都沒進來，**而沒有任何地方紅燈**。

    第一個診斷是「手機上那支第三方 app 改版，重新產生了權杖」。**診斷錯了**，
    真正的原因在我們自己這邊：兩把鑰匙放在同一個欄位，換一把就把另一把蓋掉（見下面 CFG）。

為什麼三天沒人發現：
  · `每天對一下` 的第③步走的是**手錶那條管路**（我們自己的 app，8788），它一直好的
  · 所以「資料落後 3 分鐘」是真的 —— 只是那句話講的不是這條管路
  · puller.log 有寫 401，但沒有人在看 log

> 🔴 **教訓：一個系統有兩條管路，健康檢查只查了一條，就等於沒查。**
> `每天對一下` 現在會呼叫這支，把手機那條也一起驗。

## Health Connect 有什麼手錶沒有的

三星健康自己的**睡眠判讀**會同步到 Health Connect。
這套系統自己從心率推的睡眠只是猜的，**「昨晚到底睡了沒」只有這條管路答得出來。**

用法：
    python 手機資料接回來.py              # 拉最近 4 天並印睡眠摘要
    python 手機資料接回來.py --days 14
    python 手機資料接回來.py --只檢查      # 只回報通不通，不存檔

離開碼：睡眠讀得到回 0，讀不到回 1（第三方那條通不通不影響）。"""

from __future__ import annotations

import datetime
import json
import pathlib
import sys
import urllib.error
import urllib.request

import atomic_swap
import safe_settings
import utf8_output

BASE = pathlib.Path(__file__).resolve().parent.parent / "生理資料"
CFG = BASE / "puller_config.json"          # 第三方 HC Webhook（8787）
橋CFG = BASE / "手錶橋接" / "puller_config.json"   # 我們自己的 app（8788）
PORT = 8787
橋PORT = 8788


# ⚠ 兩把鑰匙**必須放在兩個檔案**：
#   本來兩支程式共用 `生理資料/puller_config.json` 的同一個 `token` 欄位。
#   換手錶那條的鑰匙、寫進那個欄位，Health Connect 那把當場就被蓋掉；
#   幾天後又反方向蓋回去一次，手錶那條立刻 401。
#   **同一個坑，三天內踩了兩次，方向相反。**


def 拉(days: int, timeout: int = 60) -> dict:
    token = safe_settings.read(CFG).get("token")
    # Wi-Fi 打不通會自己改走 USB（有些 VPN 的防火牆會擋掉區網）
    from 手機在哪 import 找手機
    base, how = 找手機(PORT)
    if base is None:
        raise SystemExit(f"🔴 兩條路都到不了手機：{how}")
    if how != "Wi-Fi":
        print(f"  （{how}）")
    url = f"{base}/?days={days}"
    req = urllib.request.Request(url)
    if token:          # 那支 App 裡沒有打開「Require auth token」的話，本來就沒有鑰匙
        req.add_header("Authorization", "Bearer " + token)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        if e.code == 401:
            # ⚠ 明講怎麼修，不要只丟一個 401：錯誤訊息看不懂，就會一直放著沒人修。
            raise SystemExit(
                "🔴 手機拒絕（401）—— app 的存取權杖換掉了。\n"
                "   修法：手機開 Health Connect Webhook → 設置 → 本地 HTTP 服務器\n"
                "   → 往下捲到 Examples，把 Bearer 後面那串貼進\n"
                f"   {CFG}\n"
                "   （app 每次改版都可能重新產生權杖。）"
            )
        raise


def 我們自己讀(days: int) -> dict | None:
    """走**我們自己的 app**（8788 的 /sleep）讀睡眠。優先走這條：
    中間少一個第三方 app，就少一種安靜壞掉的方式。"""
    try:
        token = safe_settings.read(橋CFG).get("token")
    except safe_settings.Unreadable as e:
        print(f"  ⚠ {e}，這一次沒辦法問")
        return None
    if not token:
        return None
    from 手機在哪 import 找手機
    base, _how = 找手機(橋PORT)
    if base is None:
        return None
    req = urllib.request.Request(f"{base}/sleep?days={days}")
    req.add_header("Authorization", "Bearer " + token)
    try:
        with urllib.request.urlopen(req, timeout=40) as r:
            return json.loads(r.read().decode("utf-8"))
    except Exception as e:
        print(f"  ⚠ 自己那條讀不到（{e}），退回第三方那條")
        return None


def 印睡眠(o: dict) -> None:
    """把 /sleep 的結果印出來。⚠ `ok=false` 要照原樣講出來，**不可以印成「沒睡」**。"""
    if not o.get("ok"):
        print(f"  ⚠ 讀不到：{o.get('why')}")
        if o.get("fix"):
            print(f"     修法：{o['fix']}")
        return
    ss = o.get("sessions") or []
    if not ss:
        print("  ○ 這幾天沒有睡眠記錄。**這是「沒記到」，不是「沒睡」。**")
        return
    by: dict[str, int] = {}
    for x in ss:
        a = int(x.get("asleep_seconds", 0))
        st = x.get("start", "")
        # 跨夜歸給「入睡那天」；中午以前入睡的，算前一晚的補眠。
        # 舊版手機 app 的時間尾巴會多黏一段 [時區名]，要先切掉。
        # 這裡留一道防線 —— 舊版 app 還沒更新的手機也要讀得動。
        d = datetime.datetime.fromisoformat(st.split("[")[0]) - datetime.timedelta(hours=12)
        by[d.strftime("%m-%d")] = by.get(d.strftime("%m-%d"), 0) + a
        print(f"    {st[5:16]} → {x.get('end','')[11:16]}　實睡 {a//3600}h{a%3600//60:02d}m")
    print(f"\n  每晚合計（含白天補的）：")
    for k in sorted(by):
        v = by[k]
        警 = "　⚠ 不足 5 小時" if v < 5 * 3600 else ""
        print(f"    {k} 晚　{v//3600}h{v%3600//60:02d}m{警}")


def main() -> None:
    """先問我們自己的 app，第三方只當加值。

    以前的順序是反的：先打第三方（8787），打不到就整支結束。有一天第三方 app 沒在跑，
    **整個第③.6 步就掛了，連我們自己讀得到的睡眠都沒印出來**。

    第三方只多給心率／步數／血氧那幾種。
    **選配的東西不該有能力讓必要的東西停擺。**"""
    utf8_output.on()
    days = 4
    if "--days" in sys.argv:
        days = int(sys.argv[sys.argv.index("--days") + 1])

    # ── 主力：我們自己的 app ────────────────────────────────
    print("═══ 三星判的睡眠（走我們自己的 app，8788 /sleep）═══")
    自己 = 我們自己讀(days)
    通 = 自己 is not None and bool(自己.get("ok"))
    只檢查 = "--只檢查" in sys.argv
    if 自己 is not None:
        印睡眠(自己)
        # 存一份給 今日報告.py 和 身體狀態.py，它們才不用拿心率去猜睡眠
        if 通 and not 只檢查:
            atomic_swap.write_text(BASE / "睡眠.json", json.dumps(自己, ensure_ascii=False))
    else:
        print("  🔴 我們自己那條也讀不到 —— 這條是主力，要查。")

    # ── 加值：第三方 HC Webhook（心率／步數／血氧）────────────
    print(chr(10) + "═══ 第三方 HC Webhook（多給心率／步數／血氧）═══")
    try:
        d = 拉(days)
    except (SystemExit, OSError, ValueError, KeyError) as e:
        # ⚠ 照實說它沒跑到，但**不要讓它拖垮上面那段**，也不要用警告的口氣：
        #   這條只是加值，沒在跑也不需要任何人去修。
        #   不需要動手的東西也印成「⚠」，真的警告就沒有人看了。
        print("  ○ 沒在跑（不影響任何事，睡眠是我們自己讀的）。原因：")
        print("    " + (str(e) or type(e).__name__).replace("\n", "\n    "))
        sys.exit(0 if 通 else 1)
    種類: dict[str, int] = {}
    def 數(o, path=""):
        if isinstance(o, dict):
            for k, v in o.items():
                if isinstance(v, list) and v and isinstance(v[0], dict):
                    種類[path + k] = len(v)
                elif isinstance(v, dict):
                    數(v, path + k + ".")
    數(d)
    print(f"  ✅ 拿到 {len(種類)} 種：" + "、".join(f"{k} {n}" for k, n in
          sorted(種類.items(), key=lambda x: -x[1])[:6]))
    if not 只檢查:
        atomic_swap.write_text(BASE / "hc_snapshot.json", json.dumps(d, ensure_ascii=False))
    sys.exit(0 if 通 else 1)      # 主力那條沒通就要回非零，不然 每天對一下.py 看不出來


if __name__ == "__main__":
    main()