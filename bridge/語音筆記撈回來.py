#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""語音筆記撈回來 —— 把錶上的錄音撈回電腦，用本機的 Whisper 轉成文字，變成可以對照的標記。

## 為什麼要有錄音

手腕上那八顆按鈕是固定分類，但影子模式最有價值的一筆，
往往正好是「發生了一件按鈕沒有的怪事」。那種事沒有格子可以放，只能靠事後回想，而事後回想的時間不準。
直接對著錶講一段，時間和內容就都有了。

## ⚠ 但按鈕不能因此不按 —— 兩個要一起用

**先按按鈕，再錄音。**
  · 按鈕給的是**精確的時刻**（那才是資料對得上的關鍵）
  · 錄音給的是**內容**（按鈕沒有的分類）

錄音檔也有時間，可是人要先想、再舉手、再按錄音，中間可能就過了半分鐘。
**半分鐘在心率資料上就是三十筆。**

## 隱私：轉錄完全在本機

**錄音檔不上任何雲端。** 這條不是效能考量，是這個專案的前提 ——
錄音裡會有別人的聲音、別人的事，而他們沒有同意過。

## 轉失敗怎麼辦

再試，同一段最多三次；沒轉成之前，手機上那份一律不刪。
三次都不成就停手，想聽可以自己聽：電腦的「原始錄音」資料夾裡也有一份。

## ⚠ 寫到哪裡：**不要寫進 `手錶橋接/*.jsonl`**

那個檔要跟手機那份一個位元組都不差，`watch_puller` 每一輪都拿兩份來對。
多寫一行進去，它就會判成「內容分歧」，那一天的資料從此不再更新。
所以語音筆記存自己的資料夾。

用法：
    python 語音筆記撈回來.py           # 撈新的、轉錄
    python 語音筆記撈回來.py --列出     # 只看手錶上有什麼，不下載"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
_NO_WINDOW = subprocess.CREATE_NO_WINDOW if hasattr(subprocess, "CREATE_NO_WINDOW") else 0
import sys
from datetime import datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import atomic_swap  # noqa: E402
import safe_settings  # noqa: E402
import utf8_output  # noqa: E402
from 裝置 import PHONE_MODELS, WATCH_MODELS, find_adb, serial_of  # noqa: E402

ADB = find_adb()
# 裝了 faster-whisper 的那個 Python，放在環境變數 WHISPER_PYTHON。沒設就用正在跑這支的 Python。
WHISPER_PY = shutil.which(os.environ.get("WHISPER_PYTHON") or sys.executable)
# 自己的錯字表（可以沒有）：語音辨識常把專有名詞聽成同音字，寫成 {"聽錯的": "正確的"}，轉完會自動換回來。
CORRECTIONS = Path(os.environ.get("WATCH_CORRECTIONS_FILE") or HERE.parent / "生理資料" / "corrections.json")

OUT_AUDIO = HERE.parent / "生理資料" / "語音筆記" / "原始錄音"
OUT_TEXT = HERE.parent / "生理資料" / "語音筆記"

# 手錶上錄音可能落腳的地方。Samsung 在不同版本放過不同資料夾，
# **兩個都掃** —— 少掃一個，就會變成「明明錄了，程式卻說沒有」，那是最糟的一種錯。
WATCH_DIRS = ["/storage/emulated/0/Recordings", "/storage/emulated/0/Sounds"]
AUDIO_EXT = (".m4a", ".mp3", ".amr", ".wav", ".3gp", ".ogg")


def _devices() -> list[str]:
    """`adb devices -l` 的每一行。"""
    try:
        return subprocess.run([ADB, "devices", "-l"], capture_output=True, text=True, encoding="utf-8",
                              errors="replace", creationflags=_NO_WINDOW).stdout.splitlines()[1:]
    except OSError:          # 這台電腦沒有裝 adb：當成一台都沒接，走 Wi-Fi 那條路的人不需要它
        return []


def watch_serial() -> str | None:
    for line in _devices():
        if any(k in line for k in WATCH_MODELS):
            return serial_of(line)
    return None


def sh(serial: str, cmd: str) -> str:
    r = subprocess.run([ADB, "-s", serial, "shell", cmd],
                       capture_output=True, text=True, encoding="utf-8",
                       errors="replace", stdin=subprocess.DEVNULL, creationflags=_NO_WINDOW)
    return r.stdout.replace("\r", "")


def phone_serial() -> str | None:
    """adb 上的那支手機。有指定要哪一台（跟 手機在哪.py 看同一格）就只認那一台：
    接著兩支、兩支都裝了這個 App 的時候，拿錯的話撈到的是別人的錄音，轉完還會把人家手機上那份刪掉。"""
    from 手機在哪 import _手機序號, _指定的序號
    try:
        if _指定的序號():
            return _手機序號()
    except safe_settings.Unreadable:
        return None          # 不知道要哪一台的時候，不要亂挑
    for line in _devices():
        if " device " not in line:
            continue
        if any(k in line for k in PHONE_MODELS):
            return serial_of(line)
    return None


# ── 最省事的一條路：走 Wi-Fi 問手機 8788，不用插線 ──────────────────
#   手機 app 有 /recordings 路由（列出／下載／刪除），跟生理資料同一條 Wi-Fi。
#   USB（run-as）是第二條，手錶無線偵錯第三條。
def _http():
    import importlib
    return importlib.import_module("call_phone")

def list_http_recordings() -> list[dict] | None:
    """回 None 是「這條路不通」（手機不在同一個 Wi-Fi、App 太舊），不是「沒有錄音」。兩種不能混在一起。"""
    import urllib.request, urllib.error
    try:
        base, token = _http().load_config()
        req = urllib.request.Request(base + "/recordings", headers={"Authorization": f"Bearer {token}"})
        with urllib.request.urlopen(req, timeout=10) as resp:
            d = json.loads(resp.read().decode("utf-8"))
    except Exception:
        return None
    out = []
    for f in d.get("files", []):
        name = f.get("name", "")
        if not name.lower().endswith(AUDIO_EXT):
            continue
        out.append({"path": name, "name": name, "mtime": int(f.get("modified", 0)) // 1000,
                    "size": int(f.get("bytes", 0)), "on_http": True})
    return sorted(out, key=lambda x: x["mtime"])

def http_download(name: str, local: Path) -> bool:
    import urllib.request, urllib.parse
    try:
        base, token = _http().load_config()
        req = urllib.request.Request(base + "/recordings/" + urllib.parse.quote(name),
                                     headers={"Authorization": f"Bearer {token}"})
        with urllib.request.urlopen(req, timeout=120) as resp:
            atomic_swap.write_bytes(local, resp.read())      # 傳到一半斷了，不會留下半個檔
        return True
    except Exception as e:
        print(f"  X HTTP 下載失敗 {name}：{e}")
        return False

def http_delete(name: str) -> bool:
    import urllib.request, urllib.parse
    try:
        base, token = _http().load_config()
        req = urllib.request.Request(base + "/recordings/" + urllib.parse.quote(name), method="DELETE",
                                     headers={"Authorization": f"Bearer {token}"})
        with urllib.request.urlopen(req, timeout=15) as resp:
            return json.loads(resp.read().decode("utf-8")).get("ok") is True
    except Exception:
        return False


PHONE_DIR = "files/錄音"


def list_phone_recordings(serial: str) -> list[dict]:
    """手機上那份 —— 是手錶走藍牙送過來的，**不需要無線偵錯**。

    路徑在 app 的私有目錄，所以要走 `run-as`。
    """
    out = []
    txt = sh(serial, f"run-as com.example.watchbridge sh -c \"ls -1 '{PHONE_DIR}' 2>/dev/null\"")
    for name in txt.splitlines():
        name = name.strip()
        if not name or not name.lower().endswith(AUDIO_EXT):
            continue
        st = sh(serial,
                f"run-as com.example.watchbridge sh -c \"stat -c '%Y %s' '{PHONE_DIR}/{name}'\"").strip()
        m = re.match(r"(\d+)\s+(\d+)", st)
        if not m:
            continue
        out.append({"path": f"{PHONE_DIR}/{name}", "name": name,
                    "mtime": int(m.group(1)), "size": int(m.group(2)),
                    "on_phone": True})
    return sorted(out, key=lambda x: x["mtime"])


def list_recordings(serial: str) -> list[dict]:
    """回 [{path, size, mtime}]。mtime 用 `stat` 拿 epoch，不要解析 ls 的文字 ——
    ls 的日期格式會隨語系變，而語系是會變的。"""
    out = []
    for d in WATCH_DIRS:
        txt = sh(serial, f"find '{d}' -type f 2>/dev/null")
        for p in txt.splitlines():
            p = p.strip()
            if not p or not p.lower().endswith(AUDIO_EXT):
                continue
            st = sh(serial, f"stat -c '%Y %s' '{p}' 2>/dev/null").strip()
            m = re.match(r"(\d+)\s+(\d+)", st)
            if not m:
                continue
            out.append({"path": p, "mtime": int(m.group(1)), "size": int(m.group(2))})
    return sorted(out, key=lambda x: x["mtime"])


def duration_sec(local: Path) -> float | None:
    """從 m4a/mp4 的 mvhd atom 讀長度。**不裝 ffmpeg** —— 多一個外部相依，就多一個裝不起來的理由。"""
    try:
        b = local.read_bytes()
        i = b.find(b"mvhd")
        if i < 0:
            return None
        ver = b[i + 4]
        if ver == 0:
            scale = int.from_bytes(b[i + 16:i + 20], "big")
            dur = int.from_bytes(b[i + 20:i + 24], "big")
        else:
            scale = int.from_bytes(b[i + 24:i + 28], "big")
            dur = int.from_bytes(b[i + 28:i + 36], "big")
        return dur / scale if scale else None
    except Exception:
        return None


def load_corrections() -> dict:
    return safe_settings.read(CORRECTIONS, when_unsure={})


def fix_text(text: str, corr: dict) -> str:
    """照錯字表把聽錯的詞換回來。底線開頭的是說明，不是詞。"""
    for wrong, right in corr.items():
        if wrong.startswith("_"):
            continue
        if wrong in text:
            text = text.replace(wrong, right)
    return text


TRANSCRIBE = r"""
import sys, os, json, glob
# ⚠ 第一個坑：直接跑會噴
#     RuntimeError: Library cublas64_12.dll is not found or cannot be loaded
#   原因是 CUDA 的 DLL 裝在 `site-packages/nvidia/*/bin`，不在系統會去找的地方。
#   別的程式用同一個 venv 跑得動，是因為它自己在啟動時加了 DLL 搜尋路徑。
#   這裡用 subprocess 直接叫 python 就沒有那一步 —— **同一個 venv、不同的結果**。
base = os.path.join(os.path.dirname(os.path.dirname(sys.executable)),
                    "Lib", "site-packages", "nvidia")
for d in glob.glob(os.path.join(base, "*", "bin")):
    try:
        os.add_dll_directory(d)
    except Exception:
        pass

from faster_whisper import WhisperModel
MODEL = "mobiuslabsgmbh/faster-whisper-large-v3-turbo"
# ⚠ GPU 失敗一定要退回 CPU，不要整個放棄。
#   22 秒的錄音在 CPU 上也就幾秒 —— **能轉出來遠比轉得快重要**。
# ⚠ 第二個坑：只包住「建模型」是不夠的。
#   CUDA 那顆 DLL 是**在真的開始編碼的時候**才載入，所以
#   `WhisperModel(device="cuda")` 會成功、`transcribe()` 才爆。
#   **退路必須包住整個轉錄流程，不是只包建構式。**
def run(dev, ct):
    m = WhisperModel(MODEL, device=dev, compute_type=ct)
    segs, info = m.transcribe(sys.argv[1], language="zh", beam_size=5,
                              initial_prompt="以下是繁體中文口語對話。")
    return "".join(s.text for s in segs).strip(), info, dev

try:
    out, info, dev = run("cuda", "float16")
except Exception:
    out, info, dev = run("cpu", "int8")
# ⚠ 第三個坑：**child process 的 stdout 預設用系統編碼（繁體中文 Windows 是 cp950）**，
#   中文寫出去就是一堆亂碼，而父行程用 errors="replace" 讀 —— 資訊當場毀掉、
#   而且**不會報錯**，只會得到一段看起來像字的垃圾。
#   解法：直接寫 bytes，明確指定 UTF-8，不經過任何文字層。
sys.stdout.buffer.write(json.dumps(
    {"text": out, "dur": info.duration, "dev": dev},
    ensure_ascii=False).encode("utf-8"))
"""


class TranscribeFailed(RuntimeError):
    """這一次沒轉出來。可能再轉一次就好（記憶體不夠、顯示卡在忙），也可能是檔案本身壞了，從這裡分不出來。"""


def whisper_ready() -> bool:
    """這台電腦現在能不能轉文字。「還沒裝好」和「轉失敗」是兩件事：還沒裝好不能算試過一次，
    不然三次一下就用完，之後裝好了也不會再轉。"""
    if not WHISPER_PY:
        return False
    look = "import importlib.util, sys; sys.exit(importlib.util.find_spec('faster_whisper') is None)"
    try:
        return subprocess.run([WHISPER_PY, "-c", look], capture_output=True, timeout=60,
                              creationflags=_NO_WINDOW).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def transcribe(local: Path) -> tuple[str, float | None]:
    """回（文字, 長度）。沒轉出來就丟 TranscribeFailed，不要把錯誤訊息當成文字回出去：
    以前就是那樣，後面的人分不出「使用者說的話」和「程式的錯誤」。"""
    env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
    try:
        r = subprocess.run([WHISPER_PY, "-c", TRANSCRIBE, str(local)],
                           capture_output=True, env=env, timeout=1800, creationflags=_NO_WINDOW)
    except (OSError, subprocess.SubprocessError) as e:
        raise TranscribeFailed(type(e).__name__) from e
    # 自己解 bytes，不讓 subprocess 用系統編碼去猜
    try:
        d = json.loads(r.stdout.decode("utf-8", "replace").strip().splitlines()[-1])
        text = d["text"].strip()
    except (ValueError, IndexError, KeyError, TypeError, AttributeError) as e:
        raise TranscribeFailed(r.stderr.decode("utf-8", "replace").strip()[-200:] or "沒有說原因") from e
    if not text:
        raise TranscribeFailed("一個字都沒聽出來")
    return text, d.get("dur")


# ── 每一段轉到哪了 ─────────────────────────────────────────────────────
TRIES_MAX = 3      # 同一段最多轉幾次。壞掉的檔不能每一輪都重轉，一直佔著顯示卡


def _tries_file() -> Path:
    return OUT_AUDIO / "_transcribe_tries.json"


def _tries(name: str) -> int:
    return int(safe_settings.read(_tries_file(), when_unsure={}).get(name) or 0)


def _count_try(name: str) -> None:
    safe_settings.update(_tries_file(), lambda d: d.update({name: int(d.get(name) or 0) + 1}))


def _forget_tries(name: str) -> None:
    try:
        safe_settings.update(_tries_file(), lambda d: d.pop(name, None))
    except safe_settings.NotChanged:
        pass          # 已經轉成了，多留一個數字沒關係


def _rows(f: Path) -> list[str]:
    """那天的每一行原文。還沒有這個檔就是空的；有卻讀不到，讓它往外丟，不能當成空的再存回去。"""
    return [x for x in f.read_text(encoding="utf-8").split("\n") if x.strip()] if f.exists() else []


def _about(line: str, name: str) -> dict | None:
    """這一行是不是這段錄音的紀錄。比整個檔名，不是比「有沒有包含」：錄音1 不能把 錄音10 的紀錄當成自己的。"""
    try:
        r = json.loads(line)
    except ValueError:
        return None
    return r if isinstance(r, dict) and str(r.get("src") or "").rsplit("/", 1)[-1] == name else None


def _failed(row: dict) -> bool:
    """這一行記的是「沒轉成」。舊版寫的紀錄沒有 ok 這一格，只能看文字開頭。"""
    text = str(row.get("text") or "")
    return row.get("ok") is False or not text or text.startswith(("（轉錄失敗", "（找不到本機 Whisper"))


def _done(f: Path, name: str) -> bool:
    """真的有轉出來的那一行才算數。以前只看檔名在不在紀錄裡，轉失敗也會留一行，下一輪就被當成做完了：
    手機那份被刪掉，也不再重轉。電腦的「原始錄音」裡還有一份，但那段話再也不會變成文字，也沒有人發現。"""
    return any(row and not _failed(row) for row in (_about(x, name) for x in _rows(f)))


def _save_row(f: Path, name: str, rec: dict) -> None:
    """一段錄音只留一行：之前沒轉成的那一行換成這次的，不會每試一次多一行。"""
    keep = [x for x in _rows(f) if _about(x, name) is None]
    atomic_swap.write_text(f, "".join(x + "\n" for x in [*keep, json.dumps(rec, ensure_ascii=False)]))


# ── 一段錄音從頭到尾 ───────────────────────────────────────────────────
def _whole(local: Path, r: dict) -> bool:
    """電腦這份跟裝置上的一樣大。**用大小比對，不是只看檔案在不在** ——
    錄一半被中斷的檔案會先出現、之後才長大。"""
    return local.exists() and local.stat().st_size == r["size"]


def _download(r: dict, serial: str | None, local: Path) -> None:
    # 手機那份在 app 私有目錄（`files/錄音/`），**`adb pull` 拉不到** ——
    # 要走 `exec-out run-as … cat`。手錶那份在公開儲存區，pull 就好。
    if r.get("on_http"):
        http_download(r["name"], local)
    elif r.get("on_phone"):
        got = subprocess.run(
            [ADB, "-s", serial, "exec-out", f"run-as com.example.watchbridge cat '{r['path']}'"],
            capture_output=True, stdin=subprocess.DEVNULL, creationflags=_NO_WINDOW)
        if got.stdout:
            local.write_bytes(got.stdout)
    else:
        subprocess.run([ADB, "-s", serial, "pull", r["path"], str(local)],
                       capture_output=True, stdin=subprocess.DEVNULL, creationflags=_NO_WINDOW)


def _delete_on_device(r: dict, serial: str | None) -> bool:
    if r.get("on_http"):
        return http_delete(r["name"])
    # 手機那份在 app 私有目錄，要走 run-as 才刪得掉。
    cmd = f"run-as com.example.watchbridge rm -f '{r['path']}'" if r.get("on_phone") else f"rm '{r['path']}'"
    return subprocess.run([ADB, "-s", serial, "shell", cmd], capture_output=True,
                          stdin=subprocess.DEVNULL, creationflags=_NO_WINDOW).returncode == 0


def _when(name: str, mtime: int, local: Path) -> tuple[datetime, datetime, str, float | None]:
    """回（開始, 寫檔時間, 開始時間怎麼來的, 長度）。"""
    end, dur = datetime.fromtimestamp(mtime), duration_sec(local)
    # 實測：**三星把開始時間寫在檔名裡**（…_W_YYYYMMDD_HHMMSS.m4a，W 是在錶上錄的），比推算的準。
    #   優先用它；抓不到才退回「寫檔時間減長度」的推算。
    m = re.search(r"(\d{8})_(\d{6})", name)
    if m:
        try:
            return datetime.strptime(m.group(1) + m.group(2), "%Y%m%d%H%M%S"), end, "檔名", dur
        except ValueError:
            pass          # 剛好長得像時間的一串數字
    return end - timedelta(seconds=dur) if dur else end, end, "推算（寫檔時間減長度）", dur


def handle(r: dict, serial: str | None, can_transcribe: bool, corr: dict) -> None:
    """撈一段、轉成文字、寫下來，都成了才刪裝置上那份。"""
    name = Path(r["path"]).name
    local = OUT_AUDIO / name
    where = "手機" if r.get("on_http") or r.get("on_phone") else "手錶"
    if not _whole(local, r):
        _download(r, serial, local)
    if not _whole(local, r):
        print(f"  X {name} 沒撈完整（還在錄，或傳到一半斷了）→ {where}上那份保留，下一輪再撈")
        return
    start, end, t_src, dur = _when(name, r["mtime"], local)
    f = OUT_TEXT / f"{start:%Y-%m-%d}.jsonl"
    if not _done(f, name):
        if _tries(name) >= TRIES_MAX:
            print(f"  {name} 轉了 {TRIES_MAX} 次都沒成 → 不再試，{where}上那份保留（想自己聽，在 {local}）")
            return
        if not can_transcribe:
            return
        _count_try(name)      # 先記再轉：轉到一半被關掉也算試過一次，不然一個會把程式弄當的檔會一直重來
        rec = {
            "t": start.isoformat(timespec="seconds"),
            "type": "mark",
            "tag": "voice",
            "label": "語音筆記",
            "text": "",
            # ⚠ 兩個時間都留著。`t` 可能是**推算的開始**（寫檔時間減長度），
            #   `t_file` 是**檔案系統的事實**。推算會錯（例如錄音 app 邊錄邊寫），
            #   `t_src` 記的是 `t` 怎麼來的：事後查的時候，要分得出哪個是量到的、哪個是算的。
            "t_file": end.isoformat(timespec="seconds"),
            "t_src": t_src,
            "dur_s": round(dur or 0, 1),
            "src": r["path"],
        }
        try:
            text, wdur = transcribe(local)
            rec["text"], rec["dur_s"] = fix_text(text, corr), round(dur or wdur or 0, 1)
        except TranscribeFailed as e:
            rec["ok"], rec["text"] = False, f"（轉錄失敗：{e}）"
        _save_row(f, name, rec)
        print(f"\n  {start:%H:%M:%S}（長 {rec['dur_s']}s）→ {f.name}")
        print(f"    「{rec['text']}」")
        if _failed(rec):
            left = TRIES_MAX - _tries(name)
            print(f"    ⚠ 沒轉成，{where}上那份**保留**" + (f"，下一輪再轉（還會試 {left} 次）" if left > 0 else ""))
            return
        _forget_tries(name)

    # ── 撈成功而且轉錄成功，就把裝置上那份刪掉 ────────────────
    #
    # 錄音只會越積越多：約 1 MB/分鐘，手錶還要放一天 18 MB 的生理資料，不能讓它無限長。
    #
    # ⚠ 但**三個條件都成立才刪**，少一個就留著：
    #   ① 電腦這份跟裝置上一樣大（撈完整了）
    #   ② 真的轉出文字，不是錯誤訊息
    #   ③ 那一行真的寫進 jsonl 了（重新讀檔確認，不是「寫的時候沒報錯」）
    # 寧可裝置上多塞一點，也不要刪掉還沒處理完的東西。
    # 而且本機那份 .m4a **不刪**，留在 生理資料/語音筆記/原始錄音/。
    if _whole(local, r) and _done(f, name):
        print(f"    {name}：{where}上那份已刪，本機留著" if _delete_on_device(r, serial)
              else f"    ⚠ {name}：{where}上那份刪不掉，先留著")


def _utf8_output() -> None:
    """輸出接到別的程式時，Windows 會改用系統編碼（繁體中文是 cp950），印到轉錄出來的字就會 UnicodeEncodeError ——
    檔案早就寫好了，卻死在「印出來給人看」這一步，很容易被當成轉錄失敗。"""
    utf8_output.on()


def main() -> None:
    _utf8_output()
    # **先問手機，手錶當備援。**
    #   手錶的無線偵錯**會自己關**，而錄音因此囤在錶上撈不到 ——
    #   有一次兩段錄音在錶上躺了好幾天，程式還印「沒有任何錄音檔」。
    #
    #   現在手錶 app 會把錄音走藍牙（DataClient + Asset）送到手機的
    #   `files/錄音/`，而**手機用 USB 接著就一直在**。
    #   端到端已驗證：375,265 bytes 逐位元組送達。
    #
    #   ⚠ 順序不能反。手錶那條要開無線偵錯、而且開了會自己關；
    #     手機那條只要線插著就成立。**先試穩的那條。**
    src = None
    p_serial = None
    http_recs = list_http_recordings()
    if http_recs is not None:
        src = ("http", None)
        recs = http_recs
        if recs:
            print(f"手機 8788 上有 {len(recs)} 個錄音（走 Wi-Fi，不用線）：")
        else:
            print("手機 8788 說：目前沒有錄音（這條路是通的，所以這句可信）。")
            return
    else:
        p_serial = phone_serial()
    if p_serial:
        recs = list_phone_recordings(p_serial)
        if recs:
            src = ("phone", p_serial)
            print(f"手機上有 {len(recs)} 個錄音（走藍牙同步過來的）：")
    if src is None:
        s_serial = watch_serial()
        if not s_serial:
            # 這裡**不可以**說「沒有錄音」：兩台都連不上，只代表看不到。
            print("手機和手錶都連不上 —— **我沒辦法看，這不等於沒有錄音**。")
            print("  手機：USB 接上並允許偵錯　手錶：開無線偵錯" if shutil.which(ADB) else
                  "  這台電腦找不到 adb：裝 Android platform-tools，或用環境變數 ADB 說它在哪")
            raise SystemExit(1)
        recs = list_recordings(s_serial)
        if not recs:
            print("手錶上目前沒有任何錄音檔。")
            print(f"（找過：{'、'.join(WATCH_DIRS)}）")
            return
        src = ("watch", s_serial)
        print(f"手錶上有 {len(recs)} 個錄音：")
    s_serial = src[1]
    for r in recs:
        t = datetime.fromtimestamp(r["mtime"])
        print(f"  {t:%m-%d %H:%M:%S}  {r['size']/1024:7.0f} KB  {r['path']}")
    if "--列出" in sys.argv:
        return

    OUT_AUDIO.mkdir(parents=True, exist_ok=True)
    OUT_TEXT.mkdir(parents=True, exist_ok=True)
    corr = load_corrections()
    ready = whisper_ready()
    if not ready:
        print("⚠ 這台電腦還不能轉文字（找不到裝好 faster-whisper 的 Python，位置放在環境變數 WHISPER_PYTHON）。")
        print("  這次只把錄音撈回來，裝置上那份都留著。裝好之後再跑一次，會接著轉。")

    for r in recs:
        try:
            handle(r, s_serial, ready, corr)
        except (OSError, UnicodeError, safe_settings.NotChanged) as e:      # 這一段出事，後面的照樣要撈
            print(f"  ⚠ {Path(r['path']).name} 這次沒處理完（{type(e).__name__}：{e}）→ 裝置上那份保留，下一輪再來")


LOCK = "語音筆記"


def start() -> None:
    """直接執行走這裡。轉文字可能要好幾分鐘，這段時間又被叫起來一次的話就退下，不然同一段會轉兩次、寫兩行。
    --列出 只看不寫，不用擋。"""
    _utf8_output()
    import 照鏡子
    if "--列出" not in sys.argv and not 照鏡子.獨占(LOCK, 退出=False):
        print("已經有一支在撈錄音了，這次讓它做就好。")
        return
    main()


if __name__ == "__main__":
    start()
