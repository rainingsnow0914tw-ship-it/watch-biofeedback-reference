"""覆蓋率分類的對帳：用另一種寫法把每一分鐘重新數一遍，跟 覆蓋率.classify() 比。

只檢查「結果是多少」的測試，改規則的人常常順手把期望值一起改掉。這裡另外放一份獨立的數法，
兩份對不上，就知道有人動到了「什麼叫有效、什麼叫離腕」。
資料全部是編的，不讀任何真紀錄。"""
import unittest
from datetime import datetime

from 覆蓋率 import classify

DAY = "2026-01-05"
NOW = datetime(2026, 1, 6, 12, 0)      # 隔天才看，所以整天 1440 分鐘都已經過完

ROWS = [
    # 10:20　戴著，而且真的有訊號 → 有效
    {"t": DAY + "T10:20:05", "type": "motion", "on_body": "on", "trust": True, "activity": 12},
    # 10:21　同一分鐘又說離腕、又收到訊號 → 互相矛盾，算未知
    {"t": DAY + "T10:21:05", "type": "motion", "on_body": "off", "trust": False, "activity": 0},
    {"t": DAY + "T10:21:40", "type": "hr_ibi", "on_body": "on", "status": 1, "hr": 70},
    # 10:22　只說離腕 → 明確離腕
    {"t": DAY + "T10:22:05", "type": "availability", "on_body": "off"},
    # 10:23　戴著，但取樣不可信 → 不能當成有效
    {"t": DAY + "T10:23:05", "type": "motion", "on_body": "on", "trust": False, "activity": 3},
    # 別天的、時間壞掉的 → 都不算
    {"t": "2026-01-04T10:20:05", "type": "motion", "on_body": "on", "trust": True, "activity": 12},
    {"t": DAY + "T99:99:00", "type": "hr", "on_body": "on", "bpm": 70},
]


def _minute(row: dict, day: str) -> int | None:
    stamp = row.get("t")
    if not isinstance(stamp, str) or not stamp.startswith(day + "T"):
        return None
    try:
        hour, minute = int(stamp[11:13]), int(stamp[14:16])
    except (IndexError, ValueError):
        return None
    return hour * 60 + minute if 0 <= hour < 24 and 0 <= minute < 60 else None


def _positive_signal(row: dict) -> bool:
    kind = row.get("type")
    if kind == "hr_ibi":
        return row.get("status") == 1 and isinstance(row.get("hr"), (int, float)) and row["hr"] > 0
    if kind == "hr":
        return isinstance(row.get("bpm"), (int, float)) and row["bpm"] > 0
    if kind == "skin_temp":
        return isinstance(row.get("skin"), (int, float))
    if kind == "motion":
        return row.get("trust") is True and isinstance(row.get("activity"), (int, float))
    return False


def independent_tally(rows: list[dict], day: str, elapsed: int = 1440) -> dict:
    """故意不呼叫 classify()，把同一條證據規則重寫一次：呼叫它的話，它錯了這裡也會跟著錯。"""
    on_signal: set[int] = set()
    explicit_off: set[int] = set()
    for row in rows:
        minute = _minute(row, day)
        if minute is None or minute >= elapsed:
            continue
        if str(row.get("on_body")) in {"on", "inferred_on", "True"} and _positive_signal(row):
            on_signal.add(minute)
        direct_off = str(row.get("on_body")) == "off" and row.get("type") in {"motion", "availability"}
        marked_off = row.get("type") == "mark" and row.get("tag") == "off_wrist"
        if direct_off or marked_off:
            explicit_off.add(minute)
    valid, off = on_signal - explicit_off, explicit_off - on_signal
    return {"valid_minutes": len(valid), "off_minutes": len(off),
            "unknown_minutes": elapsed - len(valid) - len(off),
            "conflict_minutes": len(on_signal & explicit_off)}


class CoverageEveningRegressionTest(unittest.TestCase):
    def test_conflicting_minute_stays_unknown(self):
        cover = classify(ROWS, DAY, NOW)
        self.assertEqual(
            (cover["valid_minutes"], cover["off_minutes"],
             cover["unknown_minutes"], cover["conflict_minutes"]),
            (1, 1, 1438, 1),
        )
        self.assertEqual(cover["states"][620:624], ["valid", "unknown", "off", "unknown"])

    def test_independent_tally_matches_classifier(self):
        cover = classify(ROWS, DAY, NOW)
        tally = independent_tally(ROWS, DAY)
        self.assertEqual(tally, {k: cover[k] for k in tally})


if __name__ == "__main__":
    unittest.main()
