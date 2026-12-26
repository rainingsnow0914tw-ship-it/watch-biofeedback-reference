# -*- coding: utf-8 -*-
"""分享出去之前，幫你找出不該跟著出去的東西：金鑰、家裡的位址、裝置序號、電腦上的使用者名稱、照片裡藏的拍攝地點。

    python tools/privacy_check.py                         看整個倉庫
    python tools/privacy_check.py bridge                  只看一個資料夾
    python tools/privacy_check.py --forbidden-term 小美    多找一個字（名字、店名、學校……，可以寫好幾次）
    python tools/privacy_check.py --json                  給程式讀的格式

只印「在哪一行、是哪一種」，不把內容印出來：這份結果常常會被貼到別的地方。
在 git 倉庫裡，看的是「會跟著出去的檔」（已經加進去的，加上還沒加、也沒被 .gitignore 擋掉的）；不是 git 倉庫就全部看。

範例用的寫法不算：192.168.x.x、C:/Users/you、adb-XXXXXXXXXXX-xxxxxx 這種一看就知道要換掉的。
所以寫文件要舉例時，請用這種寫法，不要寫一個「看起來像真的」的號碼：別人分不出來，這支也分不出來。

⚠ 它只認得長相固定的東西。看不懂一句話在講誰，看不懂截圖和影片裡有什麼，也不看 git 的歷史。
   0 條代表「沒有找到這幾種」，不代表可以放心推。圖片和影片會列出有幾個，請一個一個打開看。
結束碼：0＝沒有找到。1＝有找到，照著改。"""
from __future__ import annotations

import argparse
import json
import os
import re
import struct
import subprocess
import sys
from collections import Counter
from pathlib import Path

# 整個資料夾都不該出現的（這個專案的真資料、不能散布的 SDK、存舊版的）
PRIVATE_FOLDERS = {"生理資料", "private", "三星SDK", "rollback", ".history", "outputs"}
# 工具自己產生的。編譯出來的檔裡會寫著這台電腦的完整路徑（含使用者名稱）
TOOL_FOLDERS = {".gradle", ".kotlin", ".idea", "__pycache__", "build", "node_modules", ".venv", "venv"}
PRIVATE_SUFFIXES = {".apk", ".aar", ".pem", ".key", ".p12", ".pfx", ".jks", ".keystore", ".db", ".sqlite", ".log", ".pyc"}
PRIVATE_NAMES = {".env", "local.properties", "puller_config.json", "config.json", "places.local.json", "brain.local.json", "corrections.local.json"}
PICTURES = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".heic", ".ico", ".mp4", ".mov", ".webm", ".pdf"}
SOUNDS = {".wav", ".mp3", ".m4a", ".ogg", ".amr", ".3gp", ".flac"}
FINE_BINARIES = {"gradle/wrapper/gradle-wrapper.jar"}        # Gradle 官方的啟動檔，每個 Android 專案都有

# 一看就知道是佔位的使用者名稱
PLACEHOLDER_USERS = {"you", "your", "yourname", "your-name", "user", "username", "name", "me", "someone", "example", "public", "default", "runner", "你", "你的名字", "使用者"}
PLACEHOLDER_MACS = {"00:00:00:00:00:00", "02:00:00:00:00:00", "ff:ff:ff:ff:ff:ff", "aa:bb:cc:dd:ee:ff", "11:22:33:44:55:66"}

HOW_TO_FIX = {
    "LOCAL_PATH": "這台電腦的使用者名稱。改成 C:/Users/you，程式裡用 Path.home()",
    "PRIVATE_IP": "家裡網路的位址。改成 192.168.x.x；測試裡用說明文件專用的 192.0.2.x",
    "DEVICE_ID": "手機或手錶的序號。改成 XXXXXXXXXXX，程式裡從設定讀",
    "DEVICE_MAC": "藍牙或網卡的位址。改成 AA:BB:CC:DD:EE:FF",
    "BRIDGE_TOKEN": "32 個十六進位字，跟手機 8788 的鑰匙長得一樣。是真的就換一把（清除手機 App 的資料），再改成「……」",
    "KEY": "像是真的金鑰。先去發行的地方撤銷，再從檔案和 git 歷史裡拿掉，順序不能反",
    "ENDPOINT": "你自己架的網址。改成 https://….run.app",
    "EMAIL": "信箱。範例用 someone@example.com",
    "LOCATION": "經緯度。範例用 0.0, 0.0",
    "PHOTO_LOCATION": "圖片裡藏著拍攝地點。用相片軟體另存一份不帶位置的，再換掉",
    "FORBIDDEN_TERM": "你說不要出現的字",
    "PRIVATE_FOLDER": "整個資料夾都不該分享。移出去，並確認 .gitignore 有擋",
    "PRIVATE_FILE": "真的設定、紀錄、金鑰或安裝檔。移出去，並確認 .gitignore 有擋",
    "TOOL_FOLDER": "工具產生的資料夾，裡面有這台電腦的路徑。分享前刪掉，之後會自己再長出來",
    "SYMLINK": "捷徑，會指到倉庫外面",
    "UNREADABLE": "看不懂的檔，沒辦法檢查。確認它是什麼，再決定要不要留",
}

_USER = r"(?P<user>[^\\/\s\"'`<>|:*?，。、：；！？「」（）()]+)"
PATTERNS = [
    # 前面不能接著別的路徑字：assets/home/index.html 裡的 /home/ 不是誰的家目錄
    ("LOCAL_PATH", re.compile(r"(?i)(?:\b[A-Z]:[\\/]+Users[\\/]+|(?<![\w.…%}~-])/(?:home|Users|[a-z]/Users|mnt/[a-z]/Users)/)" + _USER)),
    ("PRIVATE_IP", re.compile(r"(?<![\d.])(?:192\.168\.\d{1,3}\.\d{1,3}|10\.\d{1,3}\.\d{1,3}\.\d{1,3}|172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3})(?![\d.]*\d)")),
    # 三星的序號：R 開頭、10～11 個大寫英數字，一定夾著數字（RECONNECT、RECTANGLE 就沒有）
    ("DEVICE_ID", re.compile(r"\bR(?=[A-Z0-9]*\d[A-Z0-9]*\d)[A-Z0-9]{9,10}\b|\badb-(?!X+-)[A-Za-z0-9]{6,}-[A-Za-z0-9]{6}\b")),
    ("DEVICE_MAC", re.compile(r"(?<![0-9A-Fa-f:-])[0-9A-Fa-f]{2}(?P<sep>[:-])(?:[0-9A-Fa-f]{2}(?P=sep)){4}[0-9A-Fa-f]{2}(?![0-9A-Fa-f:-])")),
    ("BRIDGE_TOKEN", re.compile(r"(?<![0-9A-Za-z])[0-9a-f]{32}(?![0-9A-Za-z])")),
    ("KEY", re.compile(r"AIza[0-9A-Za-z_-]{35}|\bsk-(?:proj-|ant-)?[A-Za-z0-9_-]{32,}|\b(?:ek|ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{30,}|\bgithub_pat_[A-Za-z0-9_]{60,}"
                       r"|\bxox[abprs]-[A-Za-z0-9-]{20,}|\bAKIA[0-9A-Z]{16}\b|-----BEGIN (?:[A-Z]+ )*PRIVATE KEY-----|\beyJ[\w-]{15,}\.eyJ[\w-]{15,}\.")),
    ("ENDPOINT", re.compile(r"https?://(?P<host>[A-Za-z0-9.-]+\.(?:run\.app|ngrok(?:-free)?\.(?:app|io)|workers\.dev|trycloudflare\.com|ts\.net))")),
    ("EMAIL", re.compile(r"(?<![\w.+-])[A-Za-z0-9][\w.+-]*@(?P<mail>[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,})\b")),
    ("LOCATION", re.compile(r"(?i)(?:\blat(?:itude)?|\blon(?:gitude)?|\blng|緯度|經度)[\"']?\s*[=:：]\s*[\"']?-?(?P<deg>\d{1,3}\.\d{2,})")),
]


def is_placeholder(kind: str, m: re.Match) -> bool:
    """寫法跟真的一樣，可是一看就知道是範例。拿不準的不放過。"""
    text = m.group()
    if kind == "LOCAL_PATH":
        user = m["user"].strip(".…").lower()
        return not user or user in PLACEHOLDER_USERS or user.startswith(("$", "%", "{"))
    if kind == "DEVICE_MAC":
        return text.lower().replace("-", ":") in PLACEHOLDER_MACS
    if kind == "BRIDGE_TOKEN":
        return len(set(text)) <= 2 or text.startswith("0123456789abcdef")
    if kind == "KEY":
        return bool(re.search(r"x{6,}|X{6,}", text))
    if kind == "ENDPOINT":
        return bool(re.search(r"(?:^|[.-])(?:x{3,}|your|example|my)(?:[.-]|$)", m["host"].lower()))
    if kind == "EMAIL":
        return m["mail"].lower() in {"example.com", "example.org", "example.net", "users.noreply.github.com", "anthropic.com"} or text.lower().startswith("noreply@")
    if kind == "LOCATION":
        return float(m["deg"]) == 0
    return False


# ── 圖片裡的拍攝地點 ─────────────────────────────────────────────
def photo_location(data: bytes) -> bool:
    """有沒有藏著經緯度。只看標記，不解出是哪裡。認得 JPEG、PNG、WebP 的 EXIF，和 mp4／mov 的位置欄。"""
    if data[4:8] == b"ftyp":
        return bool(re.search(rb"\xa9xyz.{0,8}[+-]\d", data, re.S)) or b"com.apple.quicktime.location" in data
    at = data.find(b"Exif\0\0")
    tiff = data[at + 6:] if at >= 0 else b""
    if not tiff:
        for mark, skip in ((b"eXIf", 4), (b"EXIF", 8)):       # PNG 的區塊；WebP 的區塊（後面還有 4 個位元組的長度）
            at = data.find(mark)
            if at >= 0 and data[:4] in (b"\x89PNG", b"RIFF"):
                tiff = data[at + skip:]
                break
    return _has_gps(tiff)


def _has_gps(tiff: bytes) -> bool:
    order = {b"II": "<", b"MM": ">"}.get(tiff[:2])
    if not order or len(tiff) < 10:
        return False
    try:
        start = struct.unpack_from(order + "I", tiff, 4)[0]
        for i in range(struct.unpack_from(order + "H", tiff, start)[0]):
            tag, _, _, value = struct.unpack_from(order + "HHII", tiff, start + 2 + i * 12)
            if tag == 0x8825:                                 # 指到 GPS 那一區；那一區是空的不算
                return struct.unpack_from(order + "H", tiff, value)[0] > 0
    except struct.error:
        pass
    return False


# ── 找檔案 ──────────────────────────────────────────────────────
def files_to_share(root: Path) -> tuple[list[Path], str]:
    """回（要看的檔, 怎麼挑的）。"""
    try:
        r = subprocess.run(["git", "-c", "core.quotepath=false", "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", "."],
                           cwd=root, capture_output=True)
    except OSError:                  # 這台沒有 git
        r = None
    if r is not None and r.returncode == 0:
        names = sorted({n for n in r.stdout.decode("utf-8", "replace").split("\0") if n})
        return [root / n for n in names if (root / n).is_symlink() or (root / n).is_file()], "git 會帶出去的檔"
    found = []
    for folder, dirs, names in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d != ".git")
        found += [Path(folder) / n for n in sorted(names)]
    return found, "資料夾裡全部的檔（這裡不是 git 倉庫）"


def decode(data: bytes) -> str:
    if data.startswith(b"\xff\xfe"):
        return data[2:].decode("utf-16le")
    if data.startswith(b"\xfe\xff"):
        return data[2:].decode("utf-16be")
    text = data.decode("utf-8-sig")
    if "\0" in text:
        raise UnicodeError("binary")
    return text


def inspect(root: Path, forbidden_terms: tuple[str, ...] | list[str] = ()) -> dict:
    files, how = files_to_share(root)
    findings: list[dict] = []
    look: Counter = Counter()
    folders: Counter = Counter()
    terms = [t.casefold() for t in forbidden_terms if t]

    def add(where: str, code: str) -> None:
        row = {"where": where, "code": code, "severity": "HIGH"}
        if row not in findings:
            findings.append(row)

    for item in files:
        rel = item.relative_to(root)
        name, suffix = rel.as_posix(), item.suffix.lower()
        if any(t in name.casefold() for t in terms):
            add(name, "FORBIDDEN_TERM")
        if item.is_symlink():
            add(name, "SYMLINK")
            continue
        parent = next((p for p in rel.parts[:-1] if p in PRIVATE_FOLDERS | TOOL_FOLDERS), None)
        if parent:                                            # 整個資料夾只報一次，不要一個檔一條
            folders[(parent, "PRIVATE_FOLDER" if parent in PRIVATE_FOLDERS else "TOOL_FOLDER")] += 1
            continue
        if suffix in PRIVATE_SUFFIXES or item.name in PRIVATE_NAMES or ".bak" in item.name \
                or suffix == ".jsonl":                          # 真的身體紀錄就是 .jsonl
            add(name, "PRIVATE_FILE")
            continue
        try:
            data = item.read_bytes()
        except OSError:
            add(name, "UNREADABLE")
            continue
        if suffix in PICTURES | SOUNDS:
            look["聲音" if suffix in SOUNDS else "圖片和影片"] += 1
            if photo_location(data):
                add(name, "PHOTO_LOCATION")
            continue
        if name.endswith(tuple(FINE_BINARIES)):
            continue
        try:
            text = decode(data)
        except UnicodeError:
            add(name, "UNREADABLE")
            continue
        for n, line in enumerate(text.splitlines(), 1):
            for kind, pattern in PATTERNS:
                if any(not is_placeholder(kind, m) for m in pattern.finditer(line)):
                    add(f"{name}:{n}", kind)
            if terms and any(t in line.casefold() for t in terms):
                add(f"{name}:{n}", "FORBIDDEN_TERM")
    for (folder, code), n in folders.items():
        add(f"{folder}/（{n} 個檔）", code)
    return {"files": len(files), "chosen_by": how, "high": len(findings), "findings": findings, "look_yourself": dict(look)}


def main() -> int:
    for s in (sys.stdout, sys.stderr):
        s.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description="分享之前找出不該跟著出去的東西", formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    parser.add_argument("root", nargs="?", default=Path(__file__).resolve().parent.parent, type=Path, help="要看的資料夾，不寫就是整個倉庫")
    parser.add_argument("--forbidden-term", action="append", default=[], metavar="字", help="多找一個字，可以寫好幾次")
    parser.add_argument("--json", action="store_true", help="印給程式讀的格式")
    args = parser.parse_args()
    root = args.root.resolve()
    if not root.is_dir():
        parser.error(f"沒有這個資料夾：{root}")
    result = inspect(root, args.forbidden_term)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 1 if result["high"] else 0

    print(f"看了 {result['files']} 個檔（{result['chosen_by']}）")
    for code in dict.fromkeys(f["code"] for f in result["findings"]):
        where = [f["where"] for f in result["findings"] if f["code"] == code]
        print(f"\n{code}　{HOW_TO_FIX[code]}")
        print("\n".join(f"  {w}" for w in where[:20]) + (f"\n  ……還有 {len(where) - 20} 處" if len(where) > 20 else ""))
    print(f"\n找到 {result['high']} 處要處理。" if result["high"] else "\n沒有找到這幾種東西。")
    for what, n in result["look_yourself"].items():
        print(f"{what}有 {n} 個，程式看不懂內容，請一個一個{'聽' if what == '聲音' else '打開看'}。")
    return 1 if result["high"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
