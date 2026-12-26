#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""watch_puller.py —— 把手錶橋接的資料拉回來，**而且真的去問 triage 該不該擔心**。

## 為什麼要有這支

判讀的規則寫在 `triage.assess()`。有一段時間，它的測試都過、規則也修了好幾輪，整個倉庫裡卻沒有任何一行去呼叫它：
警報器做好了，沒有接上電源。那時候去找，結果是這樣：

```
grep -rn "import triage|from triage|triage\." --include=*.py .   → 零筆
啟動收資料.bat 的全部內容 → 只有 hc_puller.py
```

每一塊單獨看都是好的，合起來卻沒有在動。這種壞法不會報錯，只能靠「真的去找有沒有人呼叫它」才看得到。

## ⚠ 不能接在 hc_puller 後面

最順手的接法是「hc_puller 本來就在拉資料，拉完順便問一下」。那樣接是錯的，而且跑過才看得出來：

```
hc_puller.py  → port 8787 → HC Webhook → Samsung Health → Health Connect
手錶橋接      → port 8788 → 我們自己的原始資料
```

**那是兩條不同的管線。** hc_puller 拿到的是三星整理過的心率／睡眠／步數，
而 `triage.assess()` 吃的是我們自己的格式（`on_body` 三態、`mv`、`trust`、
`motion`、`hr_ibi`）—— 那些欄位在 8787 那條裡根本不存在。

接錯的話不會報錯，只會**永遠回綠燈**，因為它找不到任何它認得的記錄。
所以缺的不是一條接線，是這整支。

## 它做什麼

```
每 N 分鐘：
  ① 找到手機（記住上次的 IP，換網段就掃）
  ② 先補中間缺的日子，再抓今天的 JSONL 回來存檔
  ③ **餵給 triage.assess()，把判斷寫進日誌**
  ④ 判斷變差（綠→黃／黃→紅）就出聲
```

## 影子模式（預設開著）

第 ④ 步預設**只寫日誌、不通知**。每個人的平常都不一樣，在別人身上剛好的門檻，換一個人戴可能天天亂叫，
而亂叫的警報很快就沒有人理。所以每換一個人戴，前兩週只記不叫，拿日誌跟那兩週真的發生的事對一遍，
確定不會亂叫才打開。

要開通知：`--notify`。**但在跑滿兩週之前不要開。**"""

from __future__ import annotations

import argparse
import json
import os
import re
import datetime as dt
import socket
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import atomic_swap  # noqa: E402
import safe_settings  # noqa: E402
import triage  # noqa: E402  —— 這一行就是那條線
import utf8_output  # noqa: E402

CANARY = Path(__file__).resolve().parent / "canary.py"
CANARY_EVERY_H = 6
"""多久跑一次金絲雀（故意餵一筆壞資料，看它會不會叫）。

## 為什麼影子模式**一定**要有這個

很少該叫的警報有個麻煩：判得準、和根本沒在判，兩週下來的日誌長得一樣，都是一片安靜。
這裡真的發生過：判讀把「最後一筆資料的時間」當成「現在」，資料斷再久都像剛剛才收到，
紅燈在邏輯上不可能亮，而那段時間的「零誤報」看起來很漂亮。

所以每 6 小時餵一次保證會觸發紅燈的假資料進 `assess()`，斷言它真的回紅。
沒有回紅，就在日誌裡寫明白：修好之前，這段期間的紀錄不能當數。"""

PORT = 8788
ROOT = Path(__file__).resolve().parent.parent / "生理資料" / "手錶橋接"
CONFIG = ROOT / "puller_config.json"


def _token() -> str:
    """存取權杖 —— **從設定檔讀，不寫在程式裡。**

    寫在程式裡的鑰匙會跟著 git 一起出去，之後就算刪掉，歷史裡還是找得到；想換一把，還得改程式。

    手機端第一次啟動時會隨機產生一串存進 SharedPreferences，
    並在 logcat 印一次。把那一串寫進：
        生理資料/手錶橋接/puller_config.json　→  {"token": "……"}
    （`生理資料/` 整個在 .gitignore 裡，不會進版控。）

    設定檔剛好讀不到時照上次讀到的；一次都沒讀到過就丟 Unreadable，這一輪先不拉、下一輪再來。
    不能當成「這個檔裡沒有鑰匙」往下找：第二個檔放的多半是另一支 App 的鑰匙，拿去敲門只會被拒絕。"""
    for f in (CONFIG,
              Path(__file__).resolve().parent.parent / "生理資料" / "puller_config.json"):
        t = safe_settings.read(f).get("token")
        if t:
            return t
    # ⚠ 找不到就**大聲說**，不要回一個猜的值。
    #   回猜的值，會讓「設定檔沒填好」看起來像「手機拒絕連線」，方向整個查錯。
    raise SystemExit(
        "找不到存取權杖。手機端第一次啟動時會在 logcat 印一次（只有那一次），\n"
        "  抓法：adb -s <手機> logcat -d -s WatchBridgePhone\n"
        "  剛好 32 個字（0-9、a-f）。中文版 Windows 的 PowerShell 會吃掉第一個字，先打這行再抓：\n"
        "        [Console]::OutputEncoding = [Text.Encoding]::UTF8\n"
        "  錯過了的話，手機 App 是自己編的 debug 版，可以從它的設定裡讀回來（還沒在真機上驗過）：\n"
        "        adb -s <手機> shell run-as com.example.watchbridge cat shared_prefs/bridge.xml\n"
        f"  然後寫進 {CONFIG}　格式：{{\"token\": \"……\"}}"
    )


VERDICT_LOG = ROOT / "判斷日誌.jsonl"

# 判斷的嚴重程度。只用來看「有沒有變差」：只有變差才值得出聲。
RANK = {"green": 0, "unknown": 1, "yellow": 2, "red": 3}


def _get(ip: str, path: str, timeout: float = 30.0) -> bytes:
    req = urllib.request.Request(
        # ip 可以是「192.168.x.x」這種位址，也可以是整段網址（走 USB 隧道時是 http://127.0.0.1:18788）
        (ip + path) if str(ip).startswith("http") else f"http://{ip}:{PORT}{path}",
        headers={"Authorization": f"Bearer {_token()}"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


SCAN_AT_ONCE = 64       # 同時敲幾個位址。跟 call_phone.py 一樣
SCAN_WAIT_S = 0.8       # 每個位址等多久。同時敲，所以整個網段也就是幾秒


def find_phone() -> str | None:
    """找手機。順序：上次成功的 IP → 掃這台電腦所在的每個網段。

    掃網段不是多此一舉：電腦會搬地方，手機會換網路，路由器重開也會重新發位址。
    位址寫死的話，換了位址那天整天都是「連不上」，看起來就像手機壞了。"""
    # 找手機一定要驗鑰匙，不能只問「8788 有沒有開」。
    #   同一個網路上要是有第二支手機也裝了這個橋接 App（兩個人各用一支、各自的鑰匙不同），
    #   只看連接埠會把別人的手機當成自己的：位址一寫進設定檔，之後每次「它還活著」就不再找，
    #   每個請求都回 401，資料靜靜地斷掉，而程式不會報錯。
    #   規則：帶我們的鑰匙敲 /said 回得出 JSON，才算我們的手機。
    _rejected.clear()
    last = safe_settings.read(CONFIG).get("ip")
    if last and _ours(last):
        return last

    # 「我在哪個網段」不能用常見的「假裝要連外網，看系統從哪個位址出去」來問。
    #   **那個寫法在 VPN 開著的時候是錯的** —— 它回的是 VPN 的位址，於是跑去掃 VPN 的網段：
    #   兩百五十四個位址敲完，零結果，也不會報錯。
    #   正解：把**所有**本機的私網位址都拿出來，每個網段都掃。
    #   多掃一個網段只多幾秒，掃錯網段的成本是整套系統靜靜失聯。
    #
    # 以前是一個位址一個位址依序敲，每個等 0.35 秒，一個網段要一分半鐘，中間一個字都不印。
    #   電腦有兩三張網卡（虛擬機、模擬器都會多一張）就是好幾分鐘，看的人和代裝的 AI 都會當成卡死。
    #   現在先講一聲，再一次敲完：第一輪只看 8788 有沒有開，**不帶鑰匙**；有開的才帶鑰匙去問。
    #   鑰匙是用沒加密的 HTTP 送的，少給一台是一台（docs/SECURITY.md 有寫這件事）。
    for prefix in _local_prefixes():
        print(f"    正在 {prefix}.x 這個網段找手機，大約幾秒鐘…", flush=True)
        hosts = [f"{prefix}.{i}" for i in range(1, 255)]
        with ThreadPoolExecutor(SCAN_AT_ONCE) as pool:
            opened = [h for h, up in zip(hosts, pool.map(lambda h: _alive(h, SCAN_WAIT_S), hosts)) if up]
        for ip in opened:
            if _accepts(ip):
                if last and ip != last:
                    print(f"    手機位址換了：{last} → {ip}（帶鑰匙驗過才記）")
                _remember_ip(ip)
                return ip
    return None


def _remember_ip(ip: str) -> None:
    """把驗過的位址記進設定檔。**只改 ip 這一格，其他的一個都不准動。**

    最早這裡寫的是「整份換成 {"ip": …}」，同一個檔裡的 token 就跟著不見了。之後每一條管線都被手機拒絕，
    訊息只說鑰匙不對，看不出來鑰匙是自己洗掉的。後來改成先讀再改，但讀失敗時當成空的，等於又洗一次。
    現在讀不到就不寫。位址晚一輪才記住沒關係，手機照樣回給叫它的人用；鑰匙沒了，整條線都斷。"""
    try:
        safe_settings.update(CONFIG, {"ip": ip})
    except safe_settings.NotChanged as e:
        print(f"    ⚠ 手機的新位址這次沒記成（{e}），下一輪再試")


def _local_prefixes() -> list[str]:
    """本機所有私網位址的網段，去重。VPN 的網段排在最後。"""
    out, vpn = [], []
    for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
        ip = info[4][0]
        if ip.startswith("127."):
            continue
        prefix = ".".join(ip.split(".")[:3])
        # 10.x 通常是 VPN／公司網路，家裡的裝置多半在 192.168.x
        (vpn if ip.startswith("10.") else out).append(prefix)
    seen, ordered = set(), []
    for p in out + vpn:
        if p not in seen:
            seen.add(p); ordered.append(p)
    return ordered


_rejected: set[str] = set()      # 這一輪敲過、有人應門、卻不認我們鑰匙的位址


def _accepts(ip: str) -> bool:
    """帶我們的鑰匙敲 /said，回得出 JSON 才算。別台裝置的 8788 會回 401：不算，但要記下來，找不到手機時講得出原因。"""
    try:
        return isinstance(json.loads(_get(ip, f"/said?since={int(time.time() * 1000)}", timeout=4.0).decode("utf-8")), dict)
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            _rejected.add(ip)
        return False
    except Exception:
        return False


def _ours(ip: str, timeout: float = 2.0) -> bool:
    """是不是我們的手機：8788 開著，而且認我們的鑰匙。"""
    return bool(ip) and _alive(ip, timeout) and _accepts(ip)


def _why_not_found() -> str:
    """找不到手機，要講清楚是哪一種。以前兩種都說「沒人應」，鑰匙抄錯的人就會一直去查 Wi-Fi 和 VPN。"""
    if not _rejected:
        from 手機在哪 import 診斷
        return f"找不到手機（8788 沒人應）\n     {診斷()}"
    n = len(_token())
    cut = f"現在這把只有 {n} 個字，手機產生的剛好 32 個，多半是抓的時候掉了字。\n     " if n < 32 else ""
    return (f"找不到手機：{'、'.join(sorted(_rejected))} 有人應門，但不認這把鑰匙。\n"
            f"     {cut}看一下 {CONFIG} 的 token 有沒有抄錯、放錯檔；也可能那是別人的手機。")


def _alive(ip: str, timeout: float = 2.0) -> bool:
    try:
        with socket.create_connection((ip, PORT), timeout):
            return True
    except OSError:
        return False


def _valid_jsonl_bytes(data: bytes) -> bool:
    if not data or not data.endswith(b"\n"):
        return False
    try:
        for line in data.splitlines():
            if line.strip():
                json.loads(line)
        return True
    except (ValueError, UnicodeError):
        return False


def pick_day_file(files, day: str) -> str | None:
    """/status 的 files 裡，挑「這一天」最大的那個檔名（不含 .jsonl）。主檔（純日期）有就用主檔。純邏輯，方便測。"""
    best, size = None, -1
    for f in files or []:
        if not isinstance(f, dict):
            continue
        name, b = str(f.get("day") or ""), f.get("bytes")
        if name == day and isinstance(b, (int, float)) and b > 0:
            return day
        if name.startswith(day + "_") and isinstance(b, (int, float)) and b > size and re.fullmatch(r"[\w-]{1,80}", name):
            best, size = name, b
    return best


def fallback_day_name(ip: str, day: str) -> str | None:
    try:
        name = pick_day_file(json.loads(_get(ip, "/status", timeout=30)).get("files"), day)
    except Exception:
        return None
    return name if name and name != day else None


def _put(out: Path, data: bytes, day: str, have: int = 0) -> bool:
    """整份換成 data。have > 0 表示本機已經有前面 have 個位元組，只要補上後面多出來的。
    存不進去（別的程式一直開著這個檔、硬碟滿了）就說一聲，下一輪再來，不要讓整支停掉。"""
    try:
        if have:
            # 寫在「第 have 個位元組」那個位置，不是「接在檔尾」：常駐的這支和手動跑的 --once 剛好同時在補的話，
            #   接在檔尾會把同一段接兩次，那天的檔就跟手機對不上了；寫在固定的位置，寫幾次結果都一樣。
            with out.open("r+b") as f:
                f.seek(have)
                f.write(data[have:])
        else:
            atomic_swap.write_bytes(out, data)
        return True
    except OSError as e:
        print(f"  WARN {day} 這次存不進去（{type(e).__name__}），下一輪再試")
        return False


def pull_day(ip: str, day: str, allow_valid_refresh: bool = False) -> Path | None:
    """抓一天的資料存檔。回存到哪。"""
    ROOT.mkdir(parents=True, exist_ok=True)
    out = ROOT / f"{day}.jsonl"
    try:
        data = _get(ip, f"/day?d={day}", timeout=240)
    except Exception as e:
        # 遇過的情況：手機把唯一的那支錶記成「非主錶」，資料存在 日期_錶名.jsonl，這裡要 日期.jsonl 就永遠 404，
        #   判讀層整天沒資料、也沒有任何錯誤。找不到主檔時問手機有哪些檔，拿這一天最大的那個，並且明說。
        alt = fallback_day_name(ip, day) if "404" in str(e) else None
        if not alt:
            # 404 是手機自己說「我沒有這一天」：找到手機了、鑰匙也對。照樣講成「抓不到」的話，
            #   剛裝好手機、手錶還沒送過資料的人會以為沒接通，一直回頭查 Wi-Fi 和鑰匙。
            print(f"  手機接通了（鑰匙也對），只是它還沒有 {day} 的資料：手錶還沒裝、還沒送過，或今天還沒戴"
                  if "404" in str(e) else f"  抓不到 {day}：{e}")
            return None
        try:
            data = _get(ip, "/day?d=" + urllib.parse.quote(alt), timeout=240)
            print(f"  ⚠ {day} 沒有主檔，改拉「{alt}」（手機把這支錶記成非主錶；手機 App 更新到現在這一版就會自己認主錶）")
        except Exception as e2:
            print(f"  抓不到 {day}（主檔沒有，改拉 {alt} 也失敗：{e2}）")
            return None
    if out.exists():
        old = out.read_bytes()
        if old == data:
            if allow_valid_refresh:
                os.utime(out, None)  # 已逐位元組核對，避免下輪重抓同一個同大小檔
            return out
        if old.startswith(data):
            # 手機可能還在等手錶補送。電腦這份比較長，多出來的那一小段尾巴說不定只剩這裡有，不能換成短的。
            print(f"  WARN {day} 手機副本比本機短 {len(old) - len(data)} bytes；保留完整本機檔")
            return out
        if not data.startswith(old):
            if (allow_valid_refresh and len(data) == len(old)
                    and _valid_jsonl_bytes(data) and not _valid_jsonl_bytes(old)):
                # 手機可能已在原位補上較早的藍牙塊，檔案長度卻沒變。
                # 實測過一次：電腦這份中間有 136,464 個位元組是空的（NUL），手機那份同樣長，但已經補好了。
                backup_dir = ROOT.parent / "備份" / "同大小修補"
                backup_dir.mkdir(parents=True, exist_ok=True)
                backup = backup_dir / out.name
                if backup.exists() and backup.read_bytes() != old:
                    print(f"  WARN {day} 同大小修補備份衝突，未覆蓋")
                    return None
                if not backup.exists():
                    backup.write_bytes(old)
                # 以前是自己寫 .refreshing 再換檔。換檔被擋一次，那個暫存檔就留在旁邊，之後每一輪看到它都說
                #   「還有沒核對的暫存檔」而跳過，這一天就永遠修不好了。
                if not _put(out, data, day):
                    return None
                print(f"  {day} 同大小空洞已由手機完整 JSONL 修補；原檔已備份")
                return out

            # 另一種空洞：電腦來拉的時候，手機那邊有一塊藍牙資料還沒補齊，中間留了一段空白；之後手機補好了，又往下長。
            #   長度不一樣，上面那條用不到；又不是單純變長，會被下面當成「內容分歧」，資料就一直停在那裡。
            #   條件夠嚴才放行：手機那份整份合法、本機的不合法（有洞），而且
            # 本機每一行合法內容手機都有 → 備份本機後換成手機那份。
            if _valid_jsonl_bytes(data) and not _valid_jsonl_bytes(old):
                phone_lines = set(data.split(b"\n"))
                local_good = [x for x in old.split(b"\n") if x.strip() and x.lstrip().startswith(b"{")]
                missing = [x for x in local_good if x not in phone_lines]
                if not missing:
                    backup_dir = ROOT.parent / "備份" / "空洞修補"
                    backup_dir.mkdir(parents=True, exist_ok=True)
                    backup = backup_dir / f"{out.stem}.{dt.datetime.now():%H%M%S}.jsonl"
                    backup.write_bytes(old)
                    if not _put(out, data, day):
                        return None
                    print(f"  {day} 本機有空洞、手機已補齊且涵蓋本機全部 {len(local_good)} 行 → 換成手機版（+{len(data) - len(old)} bytes）；原檔備份 {backup.name}")
                    return out
                print(f"  WARN {day} 本機有洞但手機缺本機 {len(missing)} 行，不覆蓋")
            # 同一日的檔案應是逐位元組前綴關係；分歧需人工對帳。
            print(f"  WARN {day} 手機與本機內容分歧，不覆蓋任何原始檔")
            return None
        # 走到這裡，本機那份一定是手機那份的前半段：只補上後面多出來的，不整份重寫。
        #   整份重寫要先清空再填，這個檔一天有十幾 MB，別的程式剛好在讀就會讀到一半。
        return out if _put(out, data, day, have=len(old)) else None
    return out if _put(out, data, day) else None


CONTEXT_DIR = ROOT.parent / "手機情境"


def pull_context(ip: str) -> int:
    """手機情境（在家、螢幕亮滅、電量這些事件），今天和昨天。回拉到幾天。
    手機那份只會往後加，所以比本機長就整份換掉。404 = 手機 App 太舊、還沒有這條路，或那天沒有紀錄，安靜略過。"""
    n = 0
    today = datetime.now()
    for d in ((today - timedelta(days=1)).strftime("%Y-%m-%d"), today.strftime("%Y-%m-%d")):
        try:
            data = _get(ip, f"/context?d={d}", timeout=20)
        except Exception:
            continue
        out = CONTEXT_DIR / f"{d}.jsonl"
        if out.exists() and out.stat().st_size >= len(data):
            continue
        n += _put(out, data, d)
    return n


def catch_up(ip: str) -> int:
    """把手機上有、但電腦上沒有（或不完整）的日子補回來。回補了幾天。

    為什麼需要：錶和手機會跟著人出門好幾天，電腦留在家裡。三段路各自查過：
    ```
    手錶　　　　461 天的空間，而且整套程式沒有任何一行會刪掉舊的生理資料
    手錶→手機　兩台一起出門，照樣同步
    手機→電腦　**只拉今天** ← 洞在這裡
    ```
    人回到家，中間那幾天會一直留在手機上，沒有人去拿。
    而症狀是安靜的：電腦上就是少了那幾天，不報錯、不提醒。

    所以問手機有哪些天、各多大，**本機沒有的、比手機小的，全部補回來**。
    要比大小，不能只看檔案在不在：當天的檔一直在長，昨晚拉過一次，最後那幾個小時還是缺的。"""
    try:
        st = json.loads(_get(ip, "/status", timeout=30))
    except Exception as e:
        # ⚠ 問不到就明說。**不要靜靜地跳過** —— 跳過的話，「補不了」和「沒有東西要補」看起來一樣。
        print(f"  ⚠ 問不到手機上有哪些天（{e}）—— 這次不補，**不代表沒有東西要補**")
        return 0
    ROOT.mkdir(parents=True, exist_ok=True)
    todo = []
    today = datetime.now().strftime("%Y-%m-%d")
    # 手機可能保留超過 30 天；不能只看最後 30 個檔案。
    # 也要查同大小但手機較晚修改的日子：亂序塊填空洞不會增長檔案。
    clock_skew_ms = (st.get("now", time.time() * 1000) - time.time() * 1000)
    for f in sorted(st.get("files", []), key=lambda x: x.get("day", "")):
        day, remote = f.get("day"), f.get("bytes", 0)
        if not day or day == today or remote <= 0:
            continue          # 今天的走原本那條路（順便會做判讀）
        local = ROOT / f"{day}.jsonl"
        have = local.stat().st_size if local.exists() else 0
        remote_modified_local = float(f.get("modified") or 0) - clock_skew_ms
        newer_same_size = (have == remote and local.exists()
                           and remote_modified_local > local.stat().st_mtime * 1000 + 1000)
        if have < remote or newer_same_size:
            todo.append((day, have, remote, newer_same_size))
    if not todo:
        return 0
    print(f"  ⏳ 有 {len(todo)} 天在手機上、電腦這邊缺或不完整，補回來：")
    done = 0
    for day, have, remote, newer_same_size in todo:
        p = pull_day(ip, day, allow_valid_refresh=newer_same_size)
        if p:
            done += 1
            print(f"     {day}  {have/1024/1024:.1f} → {p.stat().st_size/1024/1024:.1f} MB")
        else:
            print(f"     {day}  ✗ 補失敗（下次再試）")
    return done


def judge(path: Path, notify: bool) -> triage.Verdict:
    """**這裡就是那座橋。** 把資料餵給 triage，把判斷寫下來。"""
    records = triage._load(path)

    # 有的標記按一次要管好幾天（週期開始就是），而這裡每次只讀當天的檔，所以要**跨檔**去找。
    #   只看當天的話，那顆按鈕在第二天就等於沒被按過。
    v = triage.assess(records, period_start=triage.find_period_start(ROOT))

    ROOT.mkdir(parents=True, exist_ok=True)
    with VERDICT_LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps({
            "t": datetime.now().isoformat(timespec="seconds"),
            "kind": "verdict",
            "level": v.level,
            "reason": v.reason,
            "evidence": v.evidence,
            "records": len(records),
            # 一定要記「這次有沒有開通知」。少了這一格，事後看日誌分不出「判斷了，只是沒說」和「說了，沒有人理」，
            #   而那兩件事要檢討的地方完全不同。
            "notified": bool(notify),
        }, ensure_ascii=False) + "\n")
    return v


def run_canary() -> tuple[bool, str]:
    """跑金絲雀。回（過了沒, 訊息）。"""
    import os
    import subprocess
    try:
        r = subprocess.run(
            # -X utf8：那是另一個 Python，沒講的話它會用系統編碼印中文，這邊用 UTF-8 去讀就是一串亂碼，還會存進判斷日誌
            [sys.executable, "-X", "utf8", str(CANARY)],
            capture_output=True, text=True, timeout=120,
            cwd=str(CANARY.parent), encoding="utf-8", errors="replace",
            creationflags=(subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0),
        )
        tail = (r.stdout or "").strip().splitlines()
        return r.returncode == 0, (tail[-1] if tail else "（沒有輸出）")
    except Exception as e:
        return False, f"金絲雀自己跑不起來：{e}"


def last_level() -> str | None:
    if not VERDICT_LOG.exists():
        return None
    lines = VERDICT_LOG.read_text(encoding="utf-8").splitlines()
    for line in reversed(lines):
        try:
            return json.loads(line)["level"]
        except Exception:
            continue
    return None


def main() -> None:
    # 先把輸出改成 UTF-8。這一段看起來只是印得好不好看，其實會讓影子模式整個停掉：
    #   繁體中文的 Windows 主控台預設 cp950。金絲雀的輸出裡只要出現一個 cp950 印不出來的字
    #   （例如轉錄或子行程回來的 U+FFFD），這裡的 print 就丟 UnicodeEncodeError，
    #   **整支 puller 當場結束** —— 而它是影子模式唯一在判斷的東西。
    #   壞掉的樣子也很難認：不是「掛了」，是判斷日誌停在某個時間，跟「一切正常、沒事發生」長得一樣。
    utf8_output.on()
    ap = argparse.ArgumentParser()
    ap.add_argument("--interval", type=int, default=10, help="幾分鐘拉一次")
    ap.add_argument("--once", action="store_true", help="只跑一次")
    ap.add_argument(
        "--notify", action="store_true",
        help="判斷變差時真的出聲。**影子模式期間不要開**："
             "每換一個人戴，前兩週只觀察、不通知。",
    )
    args = ap.parse_args()

    # 鑰匙還沒填的人，一開始就講，什麼都還沒做之前。以前是先跑金絲雀、建好資料夾、寫了一筆日誌，才說找不到鑰匙。
    try:
        _token()
    except safe_settings.Unreadable:
        pass          # 設定檔在、只是這一下讀不到：照舊往下，迴圈裡會再試

    last_canary = 0.0

    while True:
        # ── 正控制：定期證明警報還會響 ───────────────────────
        # 放在迴圈**最前面**，所以第一輪就會跑一次 ——
        # 影子模式開始的那一刻，就要有一筆「當時是會響的」的證據。
        if time.time() - last_canary > CANARY_EVERY_H * 3600:
            ok, msg = run_canary()
            last_canary = time.time()
            stamp = datetime.now().strftime("%H:%M:%S")
            print(f"{stamp}  金絲雀：{'OK' if ok else 'X'}  {msg}")
            ROOT.mkdir(parents=True, exist_ok=True)
            with VERDICT_LOG.open("a", encoding="utf-8") as f:
                f.write(json.dumps({
                    "t": datetime.now().isoformat(timespec="seconds"),
                    "kind": "canary",
                    "pass": ok,
                    "msg": msg,
                }, ensure_ascii=False) + "\n")
            if not ok:
                print("  ⚠⚠ 金絲雀死了 —— **在修好之前，這段期間的影子模式資料不能當數**")

        stamp = datetime.now().strftime("%H:%M:%S")
        ip = find_phone()
        if not ip:
            # Wi-Fi 打不通，不代表手機不在。
            #   查過一次，證據很清楚：手機服務在跑、自己連自己有回應、沒有睡著、
            #   IP 沒變、跟電腦同一個 Wi-Fi —— 而電腦連得到路由器、連不到手機。
            #   **放行閘道、擋掉區網其他機器**＝VPN 防漏功能（kill switch）的典型長相。
            #   叫人去關 VPN 是把問題丟回給人，所以改成自己走 USB 隧道繞過去。
            from 手機在哪 import 找手機
            base, how = 找手機(PORT)
            if base and _accepts(base):          # 找手機() 只看有沒有人應，認不認鑰匙要自己再問一次
                ip = base
                print(f"{stamp}  Wi-Fi 打不通，改走 {how}")
        if not ip:
            print(f"{stamp}  {_why_not_found()}")
        else:
            catch_up(ip)              # 出門好幾天的份先補回來，理由寫在那支函式裡
            pull_context(ip)
            day = datetime.now().strftime("%Y-%m-%d")
            p = pull_day(ip, day)
            if p:
                prev = last_level()
                v = judge(p, args.notify)
                mb = p.stat().st_size / 1024 / 1024
                print(f"{stamp}  {ip}  {mb:.1f} MB  →  {v.說法.splitlines()[0]}")

                # 只有**變差**才值得出聲。一直維持在黃色不需要每十分鐘叫一次 ——
                # 那正是把人訓練成忽略警報的做法。
                worse = prev is not None and RANK.get(v.level, 1) > RANK.get(prev, 1)
                if worse:
                    msg = f"判斷從 {prev} 變成 {v.level}：{v.reason}"
                    if args.notify:
                        print(f"  ⚠ {msg}")
                        # TODO 這裡要接 notify_bridge.py 或 call_phone.py，把話送到手錶。
                        #      **還沒接** —— 標在這裡是為了不要有人以為它會通知。
                    else:
                        print(f"  （影子模式，只記不叫）{msg}")

        if args.once:
            break
        time.sleep(args.interval * 60)


LOCK = "watch_puller"


def run_forever() -> None:
    """一直跑。主迴圈出了沒想到的例外（設定檔讀不到、手機回了奇怪的東西），記一行、等 60 秒重來，不要安靜地死掉。"""
    # 同一支只准跑一份。這個鎖只能在最外面拿一次：它是這個程序自己握著的，放進 main() 裡的話，
    #   重來的時候會問到自己，以為已經有別人在跑，然後安靜地退場。以前就是那樣，寫著「60 秒後重來」，其實從來沒有重來過。
    import 照鏡子
    照鏡子.獨占(LOCK)
    while True:
        try:
            main()
            break
        except Exception as e:
            try:
                print(f"{datetime.now():%H:%M:%S}  ⚠ 主迴圈例外，60 秒後重來：{e!r}")
                ROOT.mkdir(parents=True, exist_ok=True)
                with VERDICT_LOG.open("a", encoding="utf-8") as f:
                    f.write(json.dumps({"t": datetime.now().isoformat(timespec="seconds"), "kind": "crash", "msg": repr(e)[:300]}, ensure_ascii=False) + "\n")
            except Exception:
                pass
            time.sleep(60)


if __name__ == "__main__":
    if {"--once", "-h", "--help"} & set(sys.argv):      # 只跑一次、只看說明：不用搶那個鎖
        main()
    else:
        run_forever()
