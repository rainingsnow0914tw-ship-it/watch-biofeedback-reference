# -*- coding: utf-8 -*-
"""safe_settings.py —— 設定檔怎麼讀、怎麼改。讀不到的那一下，不能當成「沒有設定」。

這支在防什麼
    設定檔是好幾支程式共用的：有人在寫、有人在讀，防毒和備份也會來摸一下。剛好撞上的那一下，讀會失敗。
    最常見的寫法是「讀不到就當成空的」。平常看不出問題，撞上時有兩種後果，而且都沒有錯誤訊息：
      ① 關掉的東西自己打開。通知開關的預設是「開」，使用者關掉了；讀失敗的那一下回到預設，通知又響了。
      ② 改設定的時候更糟。先讀（失敗，當成空的）、填一格、整份寫回去，同一個檔裡的鑰匙和其他設定就一次洗掉。
         之後每個請求都被手機拒絕，看起來像鑰匙過期，其實是自己洗掉的。
    test_safe_settings.py 會真的量：兩支程式一直寫、一支一直讀，舊寫法每讀一百次有六到四十幾次變回預設，這支是 0 次。
    平常不會撞得這麼兇，偶爾才錯一次，而且下一次又好了，所以很難抓。

規則
    讀：隔 0.05 秒再試，共 4 次。
        還是不行 → 照上次讀到的。
        這次啟動以來一次都沒讀到過 → 選「安全的那一邊」。哪一邊安全只有呼叫的人知道，所以要他自己給；
        沒給就丟 Unreadable，不替他猜。
        從來沒有這個檔 → 才用預設值。
        讀到過、現在卻不見了，也算讀不到：多半是別的程式正在換檔，不是使用者把設定清掉了。
    改：排隊 → 重讀一次 → 只換要換的那幾格 → 寫好再整個換過去（atomic_swap）。
        讀不到就一個字都不寫，丟 NotChanged。呼叫的人要老實說「這次沒改成」，不能當成改好了。

用法（拿通知開關當例子）：
    import safe_settings

    cfg = safe_settings.read(FILE, default={"notify": True}, when_unsure={"notify": False})
    #   when_unsure 選「關」：不確定使用者關過沒有時，少響一次沒關係；關掉的東西自己又響，才是真的壞掉。
    if cfg["notify"]:
        ...

    try:
        safe_settings.update(FILE, {"notify": False})      # 只動這一格，其他的原封不動
    except safe_settings.NotChanged as e:
        print(f"這次沒改成：{e}")

在 Windows 上測過（真的開好幾個程序去搶）。Mac／Linux 排隊用的是另一種鎖（fcntl），程式寫了，還沒有在那些系統上跑過。
"""
from __future__ import annotations

import contextlib
import json
import os
import random
import sys
import time
from pathlib import Path

import atomic_swap

if os.name == "nt":
    import msvcrt
else:
    import fcntl

TRIES = 4              # 讀不到先等一下再試，一共幾次
WAIT_S = 0.05
QUEUE_S = 10.0         # 改設定要排隊，最多等多久

_last_good: dict[str, str] = {}     # 上次讀到（或剛存好）的原文。鍵是檔案路徑，不同的檔不會拿錯
_down: set[str] = set()             # 現在正讀不到的檔：講過一次就不再印，也不再每次等滿四次
_absent: set[str] = set()           # 查過、真的沒有的檔：之後不用每次都等


class Unreadable(RuntimeError):
    """檔在，可是這一下讀不到，而且這次啟動以來也沒讀到過。"""


class NotChanged(RuntimeError):
    """這次沒改成。原本那份一個字都沒動。"""


def read(path, default: dict | None = None, when_unsure: dict | None = None) -> dict:
    """給「要用設定」的人。default 是從來沒有這個檔時的值；when_unsure 是不確定時要選的那一邊（蓋在 default 上面）。
    每次都回一份新的 dict，拿去改也不會弄髒下一次讀到的。"""
    path = Path(path)
    key, out = _key(path), dict(default or {})
    try:
        out.update(load(path, 1 if key in _down or key in _absent else TRIES))
    except FileNotFoundError:
        _absent.add(key)
    except Unreadable as e:
        if key in _last_good:
            out.update(json.loads(_last_good[key]))
            _say_once(key, f"{e}，先照上次讀到的")
        elif when_unsure is None:
            raise
        else:
            out.update(when_unsure)
            _say_once(key, f"{e}，先選比較安全的那一邊")
    return out


def update(path, change) -> dict:
    """給「要改設定」的人。change 可以是 {"host": "…"}（只換這幾格），也可以是一個函式（拿到現在那份，直接改它）。
    回改完的整份。沒改成就丟 NotChanged。內容沒變就不寫檔。"""
    path = Path(path)
    key = _key(path)
    try:
        with _my_turn(path):
            try:
                cfg = load(path)
            except FileNotFoundError:
                cfg = {}
            except Unreadable as e:
                raise NotChanged(f"{e}，不能拿空的蓋掉原本的") from e
            before = json.dumps(cfg, ensure_ascii=False)
            if callable(change):
                change(cfg)
            else:
                cfg.update(change)
            if json.dumps(cfg, ensure_ascii=False) != before:
                raw = json.dumps(cfg, ensure_ascii=False, indent=2) + "\n"
                atomic_swap.write_text(path, raw)
                _last_good[key] = raw         # 剛改完馬上又讀不到時，要照剛改的，不是更早那份
                _down.discard(key); _absent.discard(key)
            return cfg
    except OSError as e:
        raise NotChanged(f"{path.name} 沒存成（{_why(e)}），原本那份沒動") from e


def load(path, tries: int = TRIES) -> dict:
    """真的去讀，讀不到就丟例外，不照上次的、也不猜。給自己有辦法補救的人用（例如 hc_receiver 的去重紀錄可以重算）。
    丟 FileNotFoundError 只有一種意思：從來沒有這個檔。其他讀不到的情況一律丟 Unreadable。"""
    path = Path(path)
    key, err, only_missing = _key(path), None, True
    for i in range(tries):
        if i:
            time.sleep(WAIT_S)
        try:
            # utf-8-sig：Windows 的記事本和舊版 PowerShell 存檔時，可能在最前面多放一個看不見的記號（BOM），
            # 用普通的 utf-8 讀會整份解不開。
            raw = path.read_text(encoding="utf-8-sig")
            if not raw.strip():
                raise ValueError("檔案是空的")
            cfg = json.loads(raw)
            if not isinstance(cfg, dict):
                raise ValueError("最外層不是 { }")
        except FileNotFoundError as e:
            err = e
        except (OSError, ValueError) as e:
            err, only_missing = e, False
        else:
            _last_good[key] = raw
            _down.discard(key); _absent.discard(key)
            return cfg
    if only_missing and key not in _last_good:
        raise err
    raise Unreadable(f"{path.name} 讀不到（{_why(err)}）") from err


# ── 裡面的 ─────────────────────────────────────────────────────────────
def _key(path: Path) -> str:
    return os.path.normcase(os.path.abspath(path))


def _why(e: Exception) -> str:
    """給人看的原因。只講哪裡不對，不把內容印出來：裡面可能有鑰匙。"""
    if isinstance(e, FileNotFoundError):
        return "檔案不見了，可是之前讀得到"
    if isinstance(e, PermissionError):
        return "別的程式正開著，或沒有權限"
    if isinstance(e, json.JSONDecodeError):
        return f"第 {e.lineno} 行第 {e.colno} 個字附近寫壞了"
    if isinstance(e, UnicodeError):
        return "不是 UTF-8 的文字檔"
    return str(e) or type(e).__name__


def _say_once(key: str, text: str) -> None:
    """同一次讀不到只講一次；讀得到之後又壞掉，才再講。印到 stderr：有些程式的 stdout 是要給別支程式讀的。"""
    if key in _down:
        return
    _down.add(key)
    with contextlib.suppress(Exception):       # 印不出來不能害設定讀不成
        print(f"⚠ {text}", file=sys.stderr, flush=True)


@contextlib.contextmanager
def _my_turn(path: Path):
    """改同一個檔要排隊。不排隊的話，兩支程式同時讀、各改一格、先後寫回去，後寫的會把先寫的那格蓋回舊的。
    鎖是作業系統在管：程式當掉或被砍，鎖會自己放開，不會留下永遠打不開的鎖。旁邊多一個 .lock 空檔是正常的，不用刪。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    lock, give_up, f = path.with_name(path.name + ".lock"), time.monotonic() + QUEUE_S, None
    while f is None:
        try:
            f = open(lock, "ab")
            _lock(f)
        except OSError:
            if f:
                f.close()
                f = None
            if time.monotonic() > give_up:
                raise NotChanged(f"{path.name} 一直有別的程式在改，等了 {QUEUE_S:.0f} 秒還沒輪到")
            time.sleep(random.uniform(0.005, 0.03))    # 每個人等的時間不一樣，才不會每次都同時撞上
    try:
        yield
    finally:
        with contextlib.suppress(OSError):
            _unlock(f)
        f.close()


def _lock(f) -> None:
    if os.name == "nt":
        os.lseek(f.fileno(), 0, os.SEEK_SET)
        msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)


def _unlock(f) -> None:
    if os.name == "nt":
        os.lseek(f.fileno(), 0, os.SEEK_SET)
        msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
    else:
        fcntl.flock(f, fcntl.LOCK_UN)
