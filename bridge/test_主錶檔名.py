# -*- coding: utf-8 -*-
"""手機把錶記成「非主錶」時，電腦找不到 日期.jsonl → 從 /status 挑這一天最大的檔。跑法：python -X utf8 test_主錶檔名.py"""
import sys
import watch_puller as w

ok = bad = 0
def case(name, cond):
    global ok, bad
    ok, bad = ok + bool(cond), bad + (not cond)
    print("PASS" if cond else "FAIL", name)

D = "2026-01-02"
case("有主檔就用主檔", w.pick_day_file([{"day": D, "bytes": 10}, {"day": D + "_GalaxyWatch7", "bytes": 999}], D) == D)
case("沒有主檔 → 拿這一天最大的", w.pick_day_file([{"day": D + "_A", "bytes": 5}, {"day": D + "_GalaxyWatch7", "bytes": 999}], D) == D + "_GalaxyWatch7")
case("別天的不拿", w.pick_day_file([{"day": "2026-01-01_GalaxyWatch7", "bytes": 999}], D) is None)
case("主檔是空的 → 當作沒有，拿旁邊的", w.pick_day_file([{"day": D, "bytes": 0}, {"day": D + "_W", "bytes": 3}], D) == D + "_W")
case("清單是空的／型別錯", w.pick_day_file(None, D) is None and w.pick_day_file([1, "x", {"day": 3}], D) is None)
case("檔名有奇怪字元不拿", w.pick_day_file([{"day": D + "_../x", "bytes": 9}], D) is None)
case("中文錶名可以", w.pick_day_file([{"day": D + "_我的錶", "bytes": 9}], D) == D + "_我的錶")
print(f"{ok} PASS / {bad} FAIL")
sys.exit(1 if bad else 0)
