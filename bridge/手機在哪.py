#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""手機在哪 —— 回一個「現在真的連得到手機」的網址，Wi-Fi 不通就自己改走 USB。

## 為什麼要有這支

電腦一直說「找不到手機（8788 沒人應）」，
**而手機明明好好的**：服務在跑、自己連自己回 401（＝有回應）、
沒有進 Doze、螢幕亮著、IP 沒變、跟電腦在同一個 SSID。

查出來的證據長這樣：

```
電腦 → 路由器  :80      HTTP 200   ✅
電腦 → 手機    :8788    逾時      🔴
電腦 → 手機    :8787    逾時      🔴
電腦 → 手機    ping     通        ✅（ICMP 沒被擋）
電腦上跑著     VPN
```

**放行閘道、擋掉區網其他機器、ICMP 例外** —— 這是 VPN 防漏功能（kill switch）的典型長相。

## 為什麼不叫人關掉 VPN

那是把問題丟回給人，而且沒有人記得每次拉資料之前先去關。這條線的價值，在於它自己會活著。

所以改成：Wi-Fi 打不通 → **自動改走 USB 的 adb 隧道**（`adb forward`）。
USB 完全不經過網路，VPN 管不到它。

⚠ 隧道要 adb 看得到手機才開得起來（USB 線插著，或手機的 Wi-Fi adb 開著）。
  看不到的時候這支會照實說「兩條都不通」，不會假裝沒事：
  「我沒看到」跟「手機壞了」是兩件事，混在一起就會往錯的方向查。

用法：
    from 手機在哪 import 找手機
    base, 怎麼連的 = 找手機(8788)       # -> ("http://127.0.0.1:18788", "USB 隧道……")"""

from __future__ import annotations

import json
import os
import pathlib
import shutil
import socket
import subprocess
_NO_WINDOW = subprocess.CREATE_NO_WINDOW if hasattr(subprocess, "CREATE_NO_WINDOW") else 0
import time
import urllib.error
import urllib.request

import safe_settings
import utf8_output
from 裝置 import find_adb

ROOT = pathlib.Path(__file__).resolve().parent.parent / "生理資料"


ADB = find_adb()
# 本機這一端的埠 = 手機那一端 + 10000，避免跟本機其他東西撞。
偏移 = 10000
PROBE = "192.0.2.1"      # 說明文件專用的位址（RFC 5737），世界上沒有這台機器
HOME_LAN = "192.168."    # 家用路由器最常見的開頭。10. 開頭的多半是 VPN 或公司網路，不拿來找手機


def _設定(port: int) -> dict:
    """兩條線各有自己的設定檔。剛好讀不到、之前也沒讀到過，就丟 Unreadable：不能當成「沒有設定」，
    不然下面會以為沒指定要哪一支手機，隨便挑一台來開隧道。"""
    return safe_settings.read(ROOT / "手錶橋接" / "puller_config.json" if port == 8788 else ROOT / "puller_config.json")


def _活著嗎(base: str, token: str | None, timeout: float = 6.0) -> bool:
    """打一下看有沒有人應。

    ⚠ **401 也算活著。** 401 代表那頭有一個伺服器在講話，只是鑰匙不對 ——
      那跟「沒人應」是完全不同的兩件事。混在一起，就會把「鑰匙不對」當成「手機不見了」，往錯的方向查好幾天。"""
    req = urllib.request.Request(base + "/status" if ":8788" in base or "8788" in base else base + "/ping")
    if token:
        req.add_header("Authorization", "Bearer " + token)
    try:
        urllib.request.urlopen(req, timeout=timeout)
        return True
    except urllib.error.HTTPError:
        return True          # 有回應就算通
    except Exception:
        return False


def _指定的序號() -> str | None:
    """使用者指定要哪一台手機：環境變數 PHONE_SERIAL 優先，再來是設定檔的 serial。都沒填就回 None。"""
    return os.environ.get("PHONE_SERIAL") or _設定(8788).get("serial")


def _手機序號() -> str | None:
    try:
        r = subprocess.run([ADB, "devices"], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=20,
                           creationflags=_NO_WINDOW)
    except Exception:
        return None
    serials = []
    for line in (r.stdout or "").splitlines()[1:]:
        if "\tdevice" not in line and " device" not in line:
            continue
        # ⚠ 不可以用 split()[0]：mDNS 的序號含空格（手錶就是），會被切斷。
        serial = line.split("\tdevice")[0].split(" device")[0].strip()
        if not serial or "_adb-tls-connect" in serial:
            continue          # 那是手錶，不是手機
        serials.append(serial)

    # 有指定要哪一台就只認那一台，沒指定才退回名單上的第一台。
    #   接著不只一台 Android 的時候，「第一台」可能是平板，隧道就開到一台沒裝 App 的機器上，看起來像手機的 App 死了。
    try:
        want = _指定的序號()
    except safe_settings.Unreadable:
        return None          # 不知道要哪一台的時候，不要亂挑
    if want:
        if want in serials:
            return want
        # Wi-Fi adb 的裝置名長得像 192.168.x.x:5555，要問它本人的序號才知道是不是同一台
        for sid in serials:
            if ":" in sid:
                try:
                    q = subprocess.run([ADB, "-s", sid, "shell", "getprop", "ro.serialno"], capture_output=True, text=True,
                                       encoding="utf-8", errors="replace", timeout=10, creationflags=_NO_WINDOW)
                    if (q.stdout or "").strip() == want:
                        return sid
                except Exception:
                    continue
        return None
    return serials[0] if serials else None


# ── 換了網路，自己把 adb 接回來 ─────────────────────────────────────────
#
# 有一次電腦搬到另一個地方，VPN 擋住區網，8787／8788 直連全部逾時。備用的隧道本來就寫好了，
#   **但隧道要 adb 上看得到手機**，而沒有人去 `adb connect` 手機的新位址 → 備援從沒啟動，
#   手機情境／手錶資料整整斷 90 分鐘。手動 adb connect 一次之後，兩支 puller 當輪就接回。
#
# 所以讓程式自己去接。位址從哪來 —— **不掃網段**（在別人的網路上，掃到的都是別人的機器）：
#     ① 手機自己報的：手機情境每一筆都帶 "ip"（手機自己看到的 Wi-Fi 位址）→ 依網段記進 手機位址.json
#     ② 手機位址.json 裡，電腦現在這個網段上次的手機位址（路由器通常會給同一台一樣的位址）
#     ③ 設定檔的家裡位址（最後才試）
#   接上之後一定用 ro.serialno 認人，不是自己的手機就馬上斷開，不留著。
# ⚠ 做不到的：**第一次去的新網路**，① ② 都沒有東西可用，還是接不回來。要插一次 USB，或手動 connect 一次，
#     之後那個網段就記住了。

ADDR_BOOK = ROOT / "手機位址.json"
CONTEXT_DIR = ROOT / "手機情境"


def _是區網位址(ip) -> bool:
    if not isinstance(ip, str) or not ip.startswith(HOME_LAN):
        return False
    parts = ip.split(".")
    return len(parts) == 4 and all(p.isdigit() and 0 <= int(p) <= 255 and str(int(p)) == p for p in parts)


def _網段(ip: str) -> str:
    return ip.rsplit(".", 1)[0] + "."


def _往外走的位址() -> str | None:
    """往外連的時候，系統會用哪張網卡的位址。UDP 的 connect 只是問路，不會真的送東西出去。
    這裡一定要填系統看得懂的位址：以前填的是佔位用的「192.168.0.X」，每次都失敗又被接住，沒有人發現。"""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect((PROBE, 9))
            return s.getsockname()[0]
    except OSError:
        return None


def 我的網段() -> list[str]:
    """電腦現在的區網網段（192.168.x.），主要那張卡排第一；VPN 和其他虛擬網卡的位址不算，那些網段上不會有手機。"""
    out: list[str] = []
    ip = _往外走的位址()
    if _是區網位址(ip):
        out.append(_網段(ip))
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if _是區網位址(ip) and _網段(ip) not in out:
                out.append(_網段(ip))
    except OSError:
        pass
    return out


def 手機自己報的位址(context_dir: pathlib.Path | None = None) -> str | None:
    """手機情境最新一筆帶的 ip（手機自己看到的位址）。讀最新那天的檔尾巴就好，便宜。"""
    d = context_dir or CONTEXT_DIR
    try:
        files = sorted(d.glob("????-??-??.jsonl"))
    except OSError:
        return None
    for f in reversed(files[-2:]):
        try:
            with f.open("rb") as fh:
                fh.seek(0, 2); size = fh.tell(); fh.seek(max(0, size - 8192))
                lines = fh.read().decode("utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for ln in reversed(lines):
            try:
                ip = json.loads(ln).get("ip")
            except Exception:
                continue
            if _是區網位址(ip):
                return ip
    return None


def _讀通訊錄(book_file: pathlib.Path | None = None) -> dict:
    return safe_settings.read(book_file or ADDR_BOOK, when_unsure={})


def 記住手機位址(ip: str, book_file: pathlib.Path | None = None) -> bool:
    """把「這個網段的手機在 ip」記進通訊錄。只改那一格，別的地方記過的不動。回有沒有改。"""
    if not _是區網位址(ip):
        return False
    f = book_file or ADDR_BOOK
    if _讀通訊錄(f).get(_網段(ip)) == ip:
        return False
    try:
        safe_settings.update(f, {_網段(ip): ip, "_更新": time.strftime("%Y-%m-%d %H:%M")})
        return True
    except safe_settings.NotChanged:
        return False          # 這次沒記成沒關係，手機下次報位址時再記


def 手機位址候選(prefixes: list[str] | None = None, context_dir: pathlib.Path | None = None,
               book_file: pathlib.Path | None = None, config_ips: list[str] | None = None) -> list[str]:
    """這次該試 adb connect 的手機位址，照可信度排。順手把手機自己報的位址學進通訊錄。"""
    自報 = 手機自己報的位址(context_dir)
    if 自報:
        記住手機位址(自報, book_file)
    book = _讀通訊錄(book_file)
    mine = 我的網段() if prefixes is None else prefixes
    if config_ips is None:
        config_ips = []
        for port, key in ((8788, "ip"), (8787, "host")):
            try:
                config_ips.append(_設定(port).get(key))
            except safe_settings.Unreadable:
                pass          # 這裡只是多一個可以試的位址，讀不到就少試一個
    out: list[str] = []
    for p in mine:
        # 同一個網段裡，手機也可能換位址（用隨機的 MAC 重新連線，路由器就當成一台新的）。這時候
        #   自報和通訊錄都還停在舊的那個（連不上就拿不到新的自報）。watch_puller 掃到新位址會寫進 puller_config，
        #   而且它驗過鑰匙才寫 → 同網段的設定檔位址排第一，自報第二，通訊錄最後。
        here_cfg = [ip for ip in config_ips if isinstance(ip, str) and ip.startswith(p)]
        for ip in (*here_cfg, 自報 if 自報 and 自報.startswith(p) else None, book.get(p)):
            if _是區網位址(ip) and ip not in out:
                out.append(ip)
    for ip in config_ips:
        if _是區網位址(ip) and ip not in out:
            out.append(ip)
    return out


def adb接手機(candidates: list[str] | None = None) -> str | None:
    """adb 上已經看得到自己的手機就直接回；沒有就照候選位址逐一 adb connect ip:5555，問過 ro.serialno 才算。"""
    s = _手機序號()
    if s:
        return s
    try:
        已連 = subprocess.run([ADB, "devices"], capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=15, creationflags=_NO_WINDOW).stdout or ""
    except Exception:
        已連 = ""
    for ip in (手機位址候選() if candidates is None else candidates):
        addr = f"{ip}:5555"
        if addr + "\t" in 已連:
            continue          # 本來就連著、卻不是這支手機（舊位址現在可能是別台）→ 別碰，更不要斷掉別人的連線
        try:
            subprocess.run([ADB, "connect", addr], capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=12, creationflags=_NO_WINDOW)
        except Exception:
            continue
        s = _手機序號()
        if s:
            return s
        # 沒接上，或接到的不是自己的手機 → 不留著
        try:
            subprocess.run([ADB, "disconnect", addr], capture_output=True, timeout=8, creationflags=_NO_WINDOW)
        except Exception:
            pass
    return None


def 找手機(port: int = 8788) -> tuple[str | None, str]:
    """回 (base_url, 怎麼連上的)。兩條都不通就回 (None, 原因)。"""
    try:
        cfg = _設定(port)
    except safe_settings.Unreadable as e:
        return None, f"{e}。這不是手機不見了，等一下再試。"
    ip = cfg.get("ip") or cfg.get("host")
    token = cfg.get("token")

    # ① 先走 Wi-Fi。通的話就用它 —— 不需要插線是比較好的狀態。
    if ip:
        base = f"http://{ip}:{port}"
        if _活著嗎(base, token):
            return base, "Wi-Fi"

    # ② Wi-Fi 不通 → 走 USB 隧道。VPN 的防火牆管不到 USB。
    serial = adb接手機()
    if not serial:
        usb = ("USB 也沒插線" if shutil.which(ADB) else
               "這台電腦也找不到 adb，走不了 USB（裝 Android platform-tools，或用環境變數 ADB 說它在哪）")
        return None, (f"Wi-Fi 打不通，{usb}。\n"
                      "     ⚠ 這是『我看不到』，不是『手機壞了』——兩者長得一模一樣。")
    本機埠 = port + 偏移
    try:
        subprocess.run([ADB, "-s", serial, "forward", f"tcp:{本機埠}", f"tcp:{port}"],
                       capture_output=True, timeout=20,
                       creationflags=_NO_WINDOW)
    except Exception as e:
        return None, f"Wi-Fi 不通，開 USB 隧道也失敗：{e}"
    base = f"http://127.0.0.1:{本機埠}"
    if _活著嗎(base, token):
        return base, f"USB 隧道（Wi-Fi 不通 —— 多半是 VPN 的防火牆擋區網）"
    return None, ("Wi-Fi 跟 USB 兩條都不通。\n"
                  "     手機那支 app 可能沒在跑 —— 開一下「阿寶橋接」再試。")


def 診斷() -> str:
    """兩條都不通的時候，回一段**看得懂而且能動手**的說明。

    不去找某一家 VPN 的程式在不在跑（換一家就認不得），直接看結果：
    電腦有區網的網卡，往外連卻不走它，多半就是 VPN 把路接管了。"""
    網段, 出口 = 我的網段(), _往外走的位址()
    if not 網段:
        return "這台電腦現在沒有 192.168 開頭的位址：可能沒連上 Wi-Fi，或跟手機不在同一個網路上。"
    if 出口 and not _是區網位址(出口):
        return ("電腦往外連沒有走區網那張網卡，多半是 VPN 開著 —— 它的防火牆會放行閘道、擋掉區網其他機器。\n"
                "     這不是要你關 VPN：插上 USB 線就繞過去了，隧道不經過網路。")
    return "看起來沒有 VPN 擋在中間，那就要查手機那支 app 是不是被系統收掉了。"


if __name__ == "__main__":
    utf8_output.on()
    for p in (8788, 8787):
        base, how = 找手機(p)
        名 = "我們自己的橋接" if p == 8788 else "第三方 HC Webhook"
        if base:
            print(f"  ✅ {名}（{p}）　{how}　→ {base}")
        else:
            print(f"  🔴 {名}（{p}）　{how}")
            print(f"     {診斷()}")
