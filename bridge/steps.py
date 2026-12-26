# -*- coding: utf-8 -*-
"""steps.py —— 三星步數怎麼讀。要用步數的程式都來這裡拿，不要自己把 series/steps.jsonl 加起來。

為什麼不能直接加
    三星健康寫進 Health Connect 的步數有兩種，混在同一個檔裡，欄位長得一模一樣：
      · 今天累計：開始時間固定是當地的午夜，結束時間寫午夜過五分（那是假的），每次同步再送一筆更大的。
      · 明細：真的是那五分鐘走的。只有一小部分時段有，而且已經算在累計裡面。
    全部加起來會重複算。只拿第一筆累計，會少算一大半。用「超過幾百步的就是累計」去猜，
    早上累計還小的時候猜不出來。這三種寫法我們都用過，同一天在不同程式裡算出來的數字都不一樣。

三種問法
    day_total(哪一天)       那一天一共走了幾步＝那天的累計裡最大的那一筆。
    between(幾點, 幾點)     那段時間走了幾步＝累計在那段增加了多少。準到同步的間隔，大約十分鐘；
                            同步慢的時候，步數會算在「送到電腦的那一刻」。幾個小時以上的區間才適合這樣問。
    walked(幾點, 幾點)      幾分鐘的小區間走了幾步，給「坐電梯還是爬樓梯」這種問題用。只看明細。

沒有資料一律回 None，不回 0：「沒有資料」和「沒有走」是兩件事。明細大部分時段都沒有，所以 walked() 常常會回 None。

時間都是這台電腦的當地時間，給有附時區的也可以。手機和電腦不在同一個時區時，累計的開始時間就不是這裡的午夜，認不出來。
只看過三星健康寫進來的資料，別家 App 怎麼寫沒有試過。"""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from pathlib import Path

FILE = Path(__file__).resolve().parent.parent / "生理資料" / "series" / "steps.jsonl"
MOST_IN_5_MIN = 1000      # 跑步一分鐘大約 180 步。五分鐘超過這個數就不是明細，多半是別的時區的累計

_cache: dict = {}


def is_day_total(record: dict) -> bool:
    """這一筆是「今天累計」嗎？看的是開始時間，不是數字大小。"""
    try:
        start = _local(record["start_time"])
    except (KeyError, TypeError, ValueError, AttributeError):
        return False
    return (start.hour, start.minute) == (0, 0)


def day_total(day: date, path: Path | None = None) -> int | None:
    versions = _read(path)[0].get(day)
    return max(count for _, count in versions) if versions else None


def between(a: datetime, b: datetime, path: Path | None = None) -> int | None:
    """[a, b) 之間走了幾步。這段時間一筆新的累計都沒收到，就回 None。"""
    a, b = _naive(a), _naive(b)
    versions = _read(path)[0]
    total, seen = 0, False
    day = a.date() - timedelta(days=1)      # 前一天的最後幾筆，可能過了午夜才送到
    while day <= b.date():
        most = 0
        for at, count in versions.get(day, []):
            more = max(0, count - most)     # 三星偶爾會把累計改小。那是修正，不是倒著走，不扣回去
            most = max(most, count)
            if a <= at < b:
                total, seen = total + more, True
        day += timedelta(days=1)
    return total if seen else None


def walked(a: datetime, b: datetime, path: Path | None = None) -> int | None:
    """[a, b] 這幾分鐘走了幾步，明細跟這段只重疊一部分就照比例算。這段沒有明細就回 None。"""
    a, b = _naive(a), _naive(b)
    total, seen = 0.0, False
    for start, end, count in _read(path)[1]:
        overlap = (min(end, b) - max(start, a)).total_seconds()
        if overlap > 0:
            total, seen = total + count * overlap / (end - start).total_seconds(), True
    return round(total) if seen else None


# ── 裡面的 ─────────────────────────────────────────────────────────────
def _local(stamp: str) -> datetime:
    """Health Connect 給的時間（UTC）→ 這台電腦的當地時間。不留時區，才能跟錶寫的時間直接比。"""
    return _naive(datetime.fromisoformat(stamp.replace("Z", "+00:00")))


def _naive(t: datetime) -> datetime:
    return t.astimezone().replace(tzinfo=None) if t.tzinfo else t


def _read(path: Path | None) -> tuple[dict[date, list[tuple[datetime, int]]], list[tuple[datetime, datetime, int]]]:
    """回（每一天的累計：[(送到的時間, 步數), …] 照時間排好，明細：[(開始, 結束, 步數), …]）。
    檔案沒變就不重讀：算好幾十個晚上的時候，同一個檔會被問幾十次。"""
    path = path or FILE
    try:
        stat = path.stat()
    except OSError:
        return {}, []
    key = (str(path), stat.st_mtime_ns, stat.st_size)
    if _cache.get("key") == key:
        return _cache["value"]
    totals: dict[date, list[tuple[datetime, int]]] = {}
    details: list[tuple[datetime, datetime, int]] = []
    with path.open(encoding="utf-8", errors="replace") as f:
        for line in f:
            try:
                r = json.loads(line)
                start, end, count = _local(r["start_time"]), _local(r["end_time"]), int(r["count"])
                if is_day_total(r):
                    totals.setdefault(start.date(), []).append((_local(r.get("_ingested_at") or r["end_time"]), count))
                elif end > start and count <= MOST_IN_5_MIN:
                    details.append((start, end, count))
            except (KeyError, TypeError, ValueError, AttributeError):
                continue          # 壞掉的一行不能害整個檔讀不成
    for versions in totals.values():
        versions.sort()
    _cache.update(key=key, value=(totals, details))
    return totals, details
