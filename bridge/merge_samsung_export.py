#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""merge_samsung_export.py —— 把 Samsung Health 的「下載個人資料」併進時間序列。

為什麼需要：
    即時的那條路（Health Connect）拿不到 HRV 和呼吸率，很容易就下結論說「三星不給，只能自己寫手錶 app」。
    那句話只對一半：拿不到的是即時的那條，
    但 Samsung Health 的匯出功能一直都給得出來：

        com.samsung.health.hrv.csv            ← HRV
        com.samsung.health.respiratory_rate   ← 呼吸率
        com.samsung.shealth.step_daily_trend  ← 每天的步數歷史

    而且匯出那幾下可以用 adb 自動點完，所以這不是一次性的救援，
    是一條可以固定跑的補給線。

三星的檔案格式（踩過才知道）：
    · CSV 第 1 行是 metadata，第 2 行才是欄位名，第 3 行起才是資料
    · 時間寫成字串，看起來像當地時間，**其實是 UTC**（見 parse_time）
    · 真正細的數值不在 CSV 裡，在 jsons\<型別>\<數字>\<uuid>.binning_data.json
      CSV 只放摘要（最大/最小/平均）
    · HRV 的 json 長這樣：
      {"start_time":epoch_ms, "end_time":..., "sdnn":..., "rmssd":...}

用法：
    python merge_samsung_export.py                    # 併最新的那包
    python merge_samsung_export.py --dir <匯出資料夾>
    python merge_samsung_export.py --dry-run          # 只看會併進什麼，不寫檔"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

from hc_receiver import DATA_DIR, Store
import utf8_output


# ── 讀三星的檔 ─────────────────────────────────────────────────────────
def read_samsung_csv(path: Path) -> list[dict]:
    """三星 CSV：第 1 行 metadata、第 2 行欄位名、第 3 行起資料。"""
    with path.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.reader(f))
    if len(rows) < 3:
        return []
    header = rows[1]
    out = []
    for row in rows[2:]:
        if not any(row):
            continue
        out.append({h: (row[i] if i < len(row) else "")
                    for i, h in enumerate(header) if h})
    return out


def parse_time(text: str) -> str | None:
    """'2026-01-02 03:04:05.000' → UTC 的 ISO 字串。

    ⚠ 這裡踩過一個會毀資料的坑。旁邊還有一欄 time_offset（例如 UTC+0900），所以很自然會以為這些字串是當地時間。
    照那個假設換算完，同一次心跳在兩份資料裡就差了一個時區的時差（好幾個小時）——
    去重完全失效，基線裡還憑空多出一段「半夜的心率」。

    **三星 CSV 裡的時間本來就是 UTC**，time_offset 只是告訴你顯示時要加多少。
    確認的方法是拿一筆兩邊都有的紀錄（同一次睡眠的起點），看匯出檔和 Health Connect 對不對得上。

    教訓：跨系統合併資料，**先找一筆兩邊都有的東西對時**，再寫轉換。"""
    text = (text or "").strip()
    if not text:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S.%f", "%Y-%m-%d %H:%M:%S"):
        try:
            dt = datetime.strptime(text, fmt).replace(tzinfo=timezone.utc)
            return dt.isoformat().replace("+00:00", "Z")
        except ValueError:
            continue
    return None


def parse_epoch_ms(ms) -> str | None:
    try:
        return (datetime.fromtimestamp(float(ms) / 1000, tz=timezone.utc)
                .isoformat().replace("+00:00", "Z"))
    except Exception:
        return None


def find_json(root: Path, dtype: str, ref: str) -> Path | None:
    r"""
    binning_data 欄位放的是檔名，實際檔案散在 jsons\<型別>\<數字>\ 底下。
    數字那層是三星自己的分桶，沒有規律可循，所以直接遞迴找。
    """
    if not ref:
        return None
    base = ref.split("/")[-1]
    hits = list((root / "jsons" / dtype).rglob(base))
    return hits[0] if hits else None


# ── 各型別的轉換 ───────────────────────────────────────────────────────
def extract_heart_rate(root: Path) -> list[dict]:
    """心率。CSV 每列是一次量測；binning json 裡有更細的取樣。"""
    out = []
    for path in root.glob("*tracker.heart_rate*.csv"):
        for row in read_samsung_csv(path):
            t = parse_time(row.get("com.samsung.health.heart_rate.start_time", ""))
            raw = row.get("com.samsung.health.heart_rate.heart_rate", "")
            if not t or not raw:
                continue
            try:
                out.append({"bpm": round(float(raw)), "time": t})
            except ValueError:
                pass
    return out


def extract_hrv(root: Path) -> list[dict]:
    """
    HRV。CSV 只有指標，真正的數字在 json 裡。
    取 rmssd —— 那是 hc_baseline 認得的欄位，也是壓力指標最常用的那個。
    """
    out = []
    for path in root.glob("*health.hrv*.csv"):
        for row in read_samsung_csv(path):
            jf = find_json(root, "com.samsung.health.hrv",
                           row.get("binning_data", ""))
            if not jf:
                continue
            try:
                blocks = json.loads(jf.read_text(encoding="utf-8"))
            except Exception:
                continue
            for b in blocks:
                t = parse_epoch_ms(b.get("start_time"))
                if t is None or b.get("rmssd") is None:
                    continue
                out.append({"rmssd_millis": round(float(b["rmssd"]), 2),
                            "sdnn_millis": (round(float(b["sdnn"]), 2)
                                            if b.get("sdnn") is not None else None),
                            "time": t})
    return out


def extract_respiratory(root: Path) -> list[dict]:
    out = []
    for path in root.glob("*respiratory_rate*.csv"):
        for row in read_samsung_csv(path):
            t = parse_time(row.get("start_time", ""))
            raw = row.get("average", "")
            if not t or not raw:
                continue
            try:
                out.append({"rate": round(float(raw), 2), "time": t})
            except ValueError:
                pass
    return out


def extract_steps_daily(root: Path) -> list[dict]:
    """
    每日步數。刻意存成 steps_daily 而不是 steps ——
    收集器拿到的 steps 是 5 分鐘一格，兩種顆粒度混在一起會讓基線失真。
    """
    out = []
    for path in root.glob("*step_daily_trend*.csv"):
        for row in read_samsung_csv(path):
            # day_time 是「2026-01-02 00:00:00.000」這種字串，
            # 不是 epoch —— 跟 HRV 的 json 不一樣，踩過一次才知道。
            # 同一天會有兩列（source_type 0 和 -2，手機與彙總），
            # 數字一樣，靠語意去重自然收斂成一筆。
            day_time = row.get("day_time", "")
            t = parse_time(day_time)
            raw = row.get("count", "")
            if not t or not raw:
                continue
            try:
                # 它講的是「哪一天」，不是一個時刻。把 time 換成當地時間再取日期，在美洲會變成前一天，所以日期另外原樣留一份。
                rec = {"count": int(float(raw)), "time": t, "day": day_time.strip()[:10]}
            except ValueError:
                continue
            for k, name in (("distance", "distance_meters"),
                            ("calorie", "calories")):
                v = row.get(k, "")
                if v:
                    try:
                        rec[name] = round(float(v), 2)
                    except ValueError:
                        pass
            out.append(rec)
    return out


# 三星的睡眠階段代碼（從資料裡反推 + 官方文件對照）
SLEEP_STAGE = {"40001": "awake", "40002": "light", "40003": "deep", "40004": "rem"}


def extract_sleep_stage(root: Path) -> list[dict]:
    out = []
    for path in root.glob("*sleep_stage*.csv"):
        for row in read_samsung_csv(path):
            s = parse_time(row.get("start_time", ""))
            e = parse_time(row.get("end_time", ""))
            if not s:
                continue
            code = (row.get("stage", "") or "").strip()
            out.append({"start_time": s, "end_time": e,
                        "stage": SLEEP_STAGE.get(code, code),
                        "sleep_id": row.get("sleep_id", "")})
    return out


def extract_stress(root: Path) -> list[dict]:
    """壓力分數。錶上的壓力量測要從「僅限手動」改成「連續測量」，才會一直有資料。

    三星的壓力分數 0~100，**數字越高壓力越大**
    原理是看 HRV —— 交感神經上來，心跳間隔變規律，分數就往上跑。

    ⚠ 這是三星自己的算法，不是臨床的壓力量表。
    人在打字、走動、剛喝咖啡的時候分數都會高。
    只能拿來跟同一個人自己的平常比，不能看單一個數字下結論。"""
    out = []
    for path in root.glob("*shealth.stress*.csv"):
        for row in read_samsung_csv(path):
            jf = find_json(root, "com.samsung.shealth.stress",
                           row.get("binning_data", ""))
            if not jf:
                continue
            try:
                blocks = json.loads(jf.read_text(encoding="utf-8"))
            except Exception:
                continue
            for b in blocks:
                t = parse_epoch_ms(b.get("start_time"))
                if t is None or b.get("score") is None:
                    continue
                out.append({"score": float(b["score"]),
                            "level": b.get("level"),
                            "time": t})
    return out


EXTRACTORS = {
    "heart_rate": extract_heart_rate,
    "stress": extract_stress,
    "heart_rate_variability": extract_hrv,
    "respiratory_rate": extract_respiratory,
    "steps_daily": extract_steps_daily,
    "sleep_stage": extract_sleep_stage,
}


# ── 語意去重 ───────────────────────────────────────────────────────────
def semantic_keys(dtype: str, data_dir: Path) -> set[tuple]:
    """已經有的紀錄的「語意指紋」：同一個時間、同一個數值，就算同一筆。

    為什麼不能靠 Store 原本的雜湊去重：
    收集器從 Health Connect 拿到的心率長這樣（數字是編的）
        {"bpm":70,"time":"...","metadata":{...}}
    匯出檔轉出來的長這樣
        {"bpm":70,"time":"..."}
    內容不同 → 雜湊不同 → 同一次心跳會被存兩次。
    所以另外用「時間 + 數值」比對，兩邊重疊的那一段才不會算兩遍。"""
    path = data_dir / "series" / f"{dtype}.jsonl"
    keys: set[tuple] = set()
    if not path.exists():
        return keys
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            r = json.loads(line)
        except Exception:
            continue
        t = r.get("time") or r.get("start_time") or ""
        val = (r.get("bpm") or r.get("rmssd_millis") or r.get("rate")
               or r.get("count") or r.get("stage"))
        keys.add((t[:19], val))          # 秒級對齊，忽略毫秒差異
    return keys


def main() -> None:
    # 輸出接到別的程式或檔案時，Windows 會改用系統編碼，印到 ⚠ 或（英文系統上）任何一個中文字就整支停掉
    utf8_output.on()
    ap = argparse.ArgumentParser(description="併入 Samsung Health 匯出資料")
    ap.add_argument("--dir", help="匯出資料夾；不給就找最新的一包")
    ap.add_argument("--dry-run", action="store_true", help="只看不寫")
    args = ap.parse_args()

    if args.dir:
        root = Path(args.dir)
    else:
        cands = sorted(DATA_DIR.glob("三星匯出_*"))
        if not cands:
            print(f"在 {DATA_DIR} 找不到「三星匯出_*」資料夾")
            sys.exit(1)
        root = cands[-1]

    if not root.exists():
        print(f"找不到 {root}")
        sys.exit(1)

    print(f"\n  來源　{root.name}")
    print(f"  目標　{DATA_DIR}\n")

    store = None if args.dry_run else Store()
    total_new = 0

    for dtype, fn in EXTRACTORS.items():
        records = fn(root)
        if not records:
            print(f"  {dtype:<24} 匯出檔裡沒有")
            continue

        seen = semantic_keys(dtype, DATA_DIR)
        fresh = []
        for r in records:
            t = r.get("time") or r.get("start_time") or ""
            val = (r.get("bpm") or r.get("rmssd_millis") or r.get("rate")
                   or r.get("count") or r.get("stage"))
            key = (t[:19], val)
            if key in seen:
                continue
            seen.add(key)
            fresh.append(r)

        times = sorted(r.get("time") or r.get("start_time") or "" for r in records)
        span = f"{times[0][:10]} → {times[-1][:10]}" if times else ""
        print(f"  {dtype:<24} 匯出 {len(records):>5} 筆　新增 {len(fresh):>5} 筆"
              f"　{span}")

        if fresh and store:
            result = store.ingest({"timestamp": datetime.now(timezone.utc)
                                   .isoformat().replace("+00:00", "Z"),
                                   "app_version": "samsung-export",
                                   dtype: fresh}, "samsung_export")
            total_new += sum(result["added"].values())

    if args.dry_run:
        print("\n  （--dry-run，什麼都沒寫）\n")
    else:
        print(f"\n  總共併進 {total_new} 筆。跑 python hc_baseline.py 看結果。\n")


if __name__ == "__main__":
    main()
