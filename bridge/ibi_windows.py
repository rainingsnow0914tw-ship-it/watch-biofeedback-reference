#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""ibi_windows.py —— 把手錶送來的心跳封包，切成「真的可以拿來算 HRV」的窗口。

## 為什麼要單獨一支

HRV 量的是**相鄰兩下心跳差多少**，所以「相鄰」這件事必須是真的。
第一版把一整個小時、來自幾百個封包的心跳間隔直接串在一起算，
等於在每個封包的接縫上，憑空做出一個假的「相鄰差」。用真實資料比過：

        偏差中位數 +15.3%　p95 +50.6%　最壞 +440%

    所以切窗口不是工程細節，**它就是這個指標的定義本身**。

## 這支遵守的五條規則

1. **只把「時間對得上」的封包接起來。**
   判準：前一包的起點加上它的 IBI 總和，要接得上後一包的起點（容許 JOIN_TOL_MS）。
   對不上就是中間掉了心跳 —— 那裡必須切斷，不能橋接。
   （掉包比想像中多很多。某一天的資料裡，非空封包之間只有 64.1% 的時間真的有心跳送到；
     698 個接縫有 202 個缺超過 2 秒，最糟一個缺 7,961 秒。）

2. **窗口用 5 分鐘。**
   Task Force 1996 的標準短時窗口本來就是 5 分鐘。
   拿短窗口去對 5 分鐘的結果，誤差中位數是：60 秒 40.6%、120 秒 22.1%、180 秒 12.6%。

3. **每段連續資料的前 60 秒丟掉。**
   量測剛開始時感測器還在穩定。實測：ICC 0.649→0.772，誤差中位數 15.4%→11.1%。

4. **絕不把幾個小窗口的 RMSSD 平均起來。**
   數學上必輸（Jensen 不等式：mean(√x) ≤ √(mean x)）。
   實測：平均六個 10 秒窗口 r=0.792，直接用同一批拍算一個 60 秒窗口 r=0.784 ——
   沒有變好，還多了 −2.1% 的系統性偏差。
   **有 N 秒的乾淨連續資料，就把它們全部合起來算一個值。**

5. **雜訊超過 5% 的窗口整個丟掉。**
   而且只做「標記 + 丟窗口」，不做內插：這種資料的主要問題是**掉封包**，不是零星雜訊，
   掉封包的時候內插只會補出更多假的相鄰差。

⚠️ 這支**不算 HRV**，只負責切。算的事情交給 hrv.py：
   切錯和算錯混在同一支裡，出了怪數字會分不清是哪一邊錯。

## 🟢 錶的系統更新之後，心跳間隔可能「換一把尺」：更新前後的 HRV 不能互相比

下面 🔴 那一段量到的兩件怪事（單位不是毫秒、狀態寫「正常」的反而比較亂），在同一支錶上有一次系統更新之後**整個翻過來**：

  · 單位比值（每包 ibi_raw 總和 ÷ 真的經過的時間）：更新前每天中位 1.31～1.34，更新後每小時 0.995～1.017，變回真正的毫秒。
    更新之前，同一版錶 App 重啟過三十多次、錶也整支重開過，比值從來沒有回到 1.00；只有那次系統更新之後才變。
  · 狀態寫「正常」（st=0）的拍子：更新前每天只占 15～23%，更新後 80.6%。
  · **切窗和換算的算法不用改**：這支本來就不看 st，每個連續段自己拿心率校正單位（k）。k 是 1.31 還是 1.00 都算得對。
    「一律讀 ibi_raw、不讀 ibi」也照舊：ibi 只留 st=0，就算 st=0 變成多數，中間還是會少拍子，相鄰就不是真的相鄰。
  · **但是更新前後算出來的 HRV 不能放在一起比。** 同一個人、一樣是睡著的時候，更新後的數字明顯比較高。
    那是量的方法變了，不是人變好。拿更新前累積的基準去比更新後的數字，會連續好幾天被說成「狀態不錯」，
    身體電量的 HRV 項也會被加滿，而且沒有任何錯誤訊息。
    （編的例子：更新前睡著時中位 20、更新後 30，拿舊基準比就是「高 50% → 不錯」。這兩個數字是編的，不是誰量到的。）

所以多了兩樣東西：

  ① **切點**：把「換尺」的那個時刻記下來（設定檔的「心跳間隔」→「換尺的時刻」，預設是空的，見 era_cuts()）。
     下游拿「平常」當基準的地方（身體狀態.py 的 baseline）只收同一段的窗；新的一段累積夠之前不判，照實說還在重新認識。
     這個倉庫不替你填：每支錶哪一天更新、更新後有沒有變，都不一樣。你的錶哪一天更新過系統，
     又看到單位比值或有效拍的比例變了，就把那個時刻填進去。怎麼找那個時刻：
         python ibi_windows.py <更新那天的檔.jsonl>
     最下面會印每個小時的單位比值，從 1.3 上下跳到 1.0 上下（或反過來）的那個小時就是。
     只在一支錶、一次更新上看過。別的機型、別次更新會不會這樣，不知道。

  ② **刻度**：錶給的心跳間隔不是每一個毫秒都可能出現，而是落在某個間距的倍數上，那個間距就是刻度。
     刻度會隨著心率感測器開著的時數變粗：實測大約在開著 4.7、9.3、18.6、37、74 小時的時候各粗一倍
     （1 → 2 → 4 → 8 → 16 → 32 毫秒），錶重開機才回到 1。那次系統更新只是剛好讓錶重開了一次，這個毛病還在。
     刻度越粗，RMSSD 被墊得越高（為什麼、墊多少，見 COARSE_STEP 的說明）。
     → 每個窗帶著自己當時的刻度（Window.step）。第一個切點以後、刻度粗到 COARSE_STEP 以上的窗不採用（trusted=False）。
     第一個切點以前的窗不回頭改，理由寫在 Window.coarse。

## 🔴 Galaxy Watch Ultra 2：IBI 不是毫秒，而且狀態寫「正常」的反而是爛的那批

**這是量出來的，不要照官方文件「修」回去。** 這一段講的是上面那次系統更新**以前**的資料；讀舊檔仍然要靠它，
而且你的錶可能還沒更新、或更新了也沒變。官方 API 寫 IBI_LIST 的單位是毫秒，key 也確認用對了，但是：

  · 每分鐘拍數 ÷ HR ＝ 0.996（拍子一個不少），每拍 ibi_raw ÷ (60000/HR) 的中位卻是 **1.33**；
    整批總和 ÷ 真的經過的時間也是 1.312。舊錶同一個比值是 1.01。
    **原因未明**，網路上查不到。
  · ibi_st：-1 占 85%，而且 -1 的拍子很整齊（比值 1.26～1.42）；st=0 反而散（1.0～2.15，含兩拍併一拍）。
    照官方範例「只留 st=0」去算，RMSSD 會大到不合理；改用全部的拍子再換算單位，才回到合理的範圍。
  · 而 `ibi`（舊欄位）就是只留 st=0 的那批 → **新格式一律讀 ibi_raw，不讀 ibi**。
  · `seg` 記的是「st=0 的拍數」，拆不了 ibi_raw → 新格式整包當一段，用 seg 的時間判斷接不接得上。
  · 單位換算：每個連續段算一個比值 k＝中位(raw ÷ (60000/HR))，ms＝raw ÷ k。
    HR 拿系統和三星健康的數字對過是準的，所以拿它校正單位。
    之後所有濾波、配對都照舊（它們吃的是換算後的毫秒）。

可信度＝靜止比例 × 保留比例。低可信的窗口照樣切出來、標 trusted=False，
`windows_from_file()` 預設只回 trusted —— 錶腦和報告不准拿低可信的窗下判斷。

用法：
    python ibi_windows.py                  # 今天
    python ibi_windows.py <某天的檔.jsonl>"""

from __future__ import annotations

import datetime as dt
import json
from dataclasses import dataclass
from pathlib import Path

import safe_settings
import utf8_output

# ── 參數（每一個都附出處，不要憑感覺調） ──────────────────────

JOIN_TOL_MS = 1000
"""兩個封包能不能接起來的容差：前一包的結尾和後一包的開頭差在這個範圍內，才算中間沒掉拍。
1 秒 ≈ 一到兩下心跳，比這個大就一定漏了東西。"""

WINDOW_S = 300
"""Task Force 1996 的標準短時窗口。短一點的窗口誤差大多少，見檔頭第 2 條。"""

WARMUP_S = 60
"""每段連續資料開頭丟掉的秒數 —— 感測器剛咬上時最不穩。"""

MAX_ARTIFACT_PCT = 5.0
"""窗口裡被標記為雜訊的比例上限。Kubios 的預設接受門檻。"""

IBI_MIN_MS, IBI_MAX_MS = 300, 2000
"""生理上可能的範圍。300 毫秒＝每分鐘 200 下，2000 毫秒＝每分鐘 30 下。"""

ECTOPIC_RATIO = 0.20
"""Malik 的 20% 規則：跟局部中位數差超過兩成，視為早搏或漏拍。"""

RAW_MAX_ARTIFACT_PCT = 40.0
"""新格式（ibi_raw）的雜訊上限。比舊格式的 5% 寬，因為雜訊多寡改用可信度表達，不再一刀切掉：
實測每個窗口保留下來的拍子中位 95%、p10 75%。超過四成雜訊的窗口仍然丟掉。"""

TRUST_MIN = 0.6
"""可信度（靜止比例 × 保留比例）低於這個 → trusted=False。
手在動的時候 RMSSD 會被動作灌大到靜止時的兩倍以上，那不是身體的變化。"""

STILL_RATIO = 0.9
"""motion 紀錄的 still_ratio 到這個，才算「靜止的一分鐘」。"""

COARSE_STEP = 32
"""刻度（ibi_raw 的最小間距）粗到這個數以上的窗不採用。只管第一個切點以後的窗（見 Window.coarse）。

為什麼刻度粗會出事：每一拍的間隔被四捨五入到格子上，等於多了一份雜訊。假設每一拍各自獨立地被捨入，
刻度 q 會在每個相鄰差上多出大約 q÷2.45 毫秒，跟真的變異平方相加：量到的 RMSSD² ≈ 真的 RMSSD² ＋ q²÷6。
拿一個編的「真值 30 毫秒」來算（30 是舉例，不是誰的數字）：
    q=8 → 30.2（多不到 1%）　q=16 → 30.7（多 2%）　q=32 → 32.7（多 9%）　q=64 → 39.8（多 33%）
真值越小，墊得越多：真值 20 的話，q=16 多 5%、q=32 多 19%。

為什麼是 32、不是 16：刻度在感測器開著大約 37 小時後到 16、74 小時後到 32。門檻放 16 的話，
錶重開機後一天半就沒有可採用的窗了，可是新的基準要兩天才成形，換尺之後的基準會永遠長不出來。
放 32 的代價有兩個：16 那一級的窗照收，數字被墊高幾個百分點；到了 32 以後，直到錶下次重開機都沒有可採用的窗，
身體狀態.py 那時會說「現在算不準」。你的錶如果常常重開，可以把這個數字調小。

這只是先撐著。真正的解法是把刻度墊高的量扣回來（RMSSD² 減 q²÷6）。**這個還沒做，也還沒拿真資料驗過**：
上面那條式子靠的是「每一拍各自獨立捨入」這個假設，還沒有證實。先驗過再做，不要直接照式子扣。"""

SETTINGS_FILE = Path(__file__).resolve().parent.parent / "config" / "brain.local.json"
"""切點寫在這個檔的「心跳間隔」→「換尺的時刻」。範例見 config/brain.example.json，預設是空的。"""

IBI_ERA_CUTS: tuple[str, ...] | None = None
"""平常是 None：切點去讀設定檔。測試、或不想用設定檔的程式，可以直接指定，例如 ("2026-01-05T04:30:00",)（編的時刻）。"""

_CUTS_MEMO: dict[str, dict] = {}     # 設定檔路徑 → {"stamp": 檔案大小和修改時間, "cuts": 上次讀到的切點}


class EraCutsUnreadable(RuntimeError):
    """切點讀不到，或寫的東西看不懂。不能當成「沒有切點」：那等於安靜地把兩把尺量的數字混在一起比。"""


def _parse_cuts(raw, where: str) -> tuple[dt.datetime, ...]:
    if not isinstance(raw, (list, tuple)):
        raise EraCutsUnreadable(f"{where}的「換尺的時刻」要是一個清單，寫法像 [\"2026-01-05T04:30\"]")
    out = []
    for i, x in enumerate(raw, 1):
        try:
            if not isinstance(x, str):
                raise ValueError(x)
            t = dt.datetime.fromisoformat(x.strip().replace("Z", "+00:00"))
        except ValueError:
            raise EraCutsUnreadable(f"{where}的「換尺的時刻」第 {i} 個看不懂，寫法像 2026-01-05T04:30（這台電腦的時間）") from None
        out.append(t.astimezone().replace(tzinfo=None) if t.tzinfo else t)      # 窗口的時間是這台電腦的當地時間，切點也換成一樣的
    return tuple(sorted(set(out)))


def era_cuts() -> tuple[dt.datetime, ...]:
    """心跳間隔「換了一把尺」的那些時刻，由早到晚。沒有設定檔、或那一格是空的 → ()，整份資料當成同一段。

    不借 watch_brain.load_settings()：那支讀不到自己的設定時會退回範例檔，名字變成範例的，人一看就知道。
    切點退回範例等於「沒有切點」，看不出來，而且錯的方向是把人說成狀態很好。所以這裡分三種：
      從來沒有這個檔      → 沒有切點
      讀不到，但之前讀到過 → 照上次讀到的（多半是別的程式正在存檔）
      讀不到，也沒讀到過   → 丟 EraCutsUnreadable，由呼叫的人說「先不判」"""
    if IBI_ERA_CUTS is not None:
        return _parse_cuts(IBI_ERA_CUTS, "ibi_windows.IBI_ERA_CUTS ")
    path = Path(SETTINGS_FILE)
    memo = _CUTS_MEMO.setdefault(str(path), {})
    try:
        st = path.stat()
        stamp = (st.st_size, st.st_mtime_ns)
    except OSError:
        stamp = None
    if stamp is not None and memo.get("stamp") == stamp:      # 檔沒動過就不重讀：一次判斷會問幾十次
        return memo["cuts"]
    try:
        cfg = safe_settings.load(path)
    except FileNotFoundError:
        return ()
    except safe_settings.Unreadable as e:
        if "cuts" in memo:
            return memo["cuts"]
        raise EraCutsUnreadable(f"{e}，不知道心跳間隔有沒有換過尺") from e
    section = cfg.get("心跳間隔")
    if section is not None and not isinstance(section, dict):
        raise EraCutsUnreadable(f"{path.name} 的「心跳間隔」要是一節 {{ }}，裡面放「換尺的時刻」")
    raw = (section or {}).get("換尺的時刻")
    cuts = _parse_cuts([] if raw in (None, "") else raw, f"{path.name} ")
    memo.update(stamp=stamp, cuts=cuts)
    return cuts


def era_of(t: dt.datetime, cuts: tuple[dt.datetime, ...] | None = None) -> int:
    """這個時刻落在第幾段：0＝最早那一段，每過一個切點加 1。同一段的 HRV 才能互相比。"""
    return sum(1 for c in (era_cuts() if cuts is None else cuts) if t >= c)


def era_span(t: dt.datetime, cuts: tuple[dt.datetime, ...] | None = None) -> tuple[dt.datetime | None, dt.datetime | None]:
    """t 所在那一段從哪裡到哪裡。最早那段沒有起點、最新那段沒有終點，用 None 表示。"""
    cuts = era_cuts() if cuts is None else cuts
    i = era_of(t, cuts)
    return (cuts[i - 1] if i > 0 else None), (cuts[i] if i < len(cuts) else None)


def coarse_from_ms() -> int | None:
    """從哪一刻起才用刻度擋（epoch 毫秒）：第一個切點。沒有切點 → None，一個窗都不擋。"""
    cuts = era_cuts()
    return int(cuts[0].timestamp() * 1000) if cuts else None


def grid_step(raws: list[int]) -> int:
    """這批 ibi_raw 的刻度：1、2、4 … 64。不到 8 拍看不出來，回 0。

    做法：從粗到細，找「九成以上的拍子除以 s 的餘數都一樣」的最大 s。
    不用最大公因數：實測 32 一格的時段也只有 96.7～98.7% 的拍子落在同一格上，
    只要一拍例外，最大公因數就被打回 1，粗的時段全部會被看成細的。
    單位是錶原本給的數字（還沒除以單位比值）；單位比值約 1.0 時，它才等於毫秒。"""
    if len(raws) < 8:
        return 0
    for s in (64, 32, 16, 8, 4, 2):
        seen: dict[int, int] = {}
        for v in raws:
            seen[v % s] = seen.get(v % s, 0) + 1
        if max(seen.values()) >= 0.9 * len(raws):
            return s
    return 1


@dataclass
class Beat:
    ms: int          # 這一拍跟前一拍相隔幾毫秒
    t_ms: int        # 這一拍發生的絕對時間（epoch ms，從 sensor_t 回推）
    artifact: bool   # 是不是雜訊
    raw: int = 0     # 新格式：錶原本給的 ibi_raw（還沒換算單位），拿來看刻度；舊格式 0


@dataclass
class Window:
    beats: list[Beat]
    start_ms: int
    end_ms: int
    still: float | None = None    # 這 5 分鐘裡靜止的比例（沒有 motion 紀錄＝None）
    unit_k: float = 1.0           # 新格式的單位比值（raw ÷ 毫秒），舊格式 1.0
    raw: bool = False             # True＝新格式（ibi_raw，Galaxy Watch Ultra 2）
    step: int = 0                 # 這個窗當時的刻度（見 grid_step）。0＝看不出來，或是舊格式
    coarse_from_ms: int | None = None    # 從這一刻起才用刻度擋；None＝不擋。由 extract_windows 填

    @property
    def coarse(self) -> bool:
        """刻度太粗、所以不採用。三個條件都要成立：新格式、刻度 ≥ COARSE_STEP、時間在第一個切點以後。

        為什麼切點以前的不擋：那一段的 ibi_raw 是另一套單位，刻度的數字不能直接跟毫秒的門檻比；
        而且那一段的基準本來就是粗細混著建起來的。回頭套門檻，以前算過的每一個數字都會跟著變。
        所以沒填切點的人，這一版和上一版算出來的窗一模一樣。
        你的錶如果從第一天就是更新後的系統、也想用刻度擋：切點填一個比第一筆資料還早的時刻。"""
        return (self.raw and self.step >= COARSE_STEP
                and self.coarse_from_ms is not None and self.start_ms >= self.coarse_from_ms)

    @property
    def kept(self) -> float:
        return 1.0 - self.artifact_pct / 100

    @property
    def confidence(self) -> float:
        """新格式：靜止比例 × 保留比例；沒有動作資料 → 0（寧可說不知道）。
        舊格式：只看保留比例，因為它前面已經過了 5% 雜訊的嚴格門檻。

        ⚠ 不能拿 STILL_RATIO 0.9 套舊錶：舊錶加速度底噪比較大，still_ratio 中位 0.73、最高 0.83，
          沒有一分鐘到得了 0.9，整天的窗口會全部變成低可信（實測過）。"""
        if not self.raw:
            return self.kept
        if self.still is None:
            return 0.0
        return self.still * self.kept

    @property
    def trusted(self) -> bool:
        """夠靜、夠乾淨（confidence），而且刻度不算太粗（coarse）。兩件事分開記：
        窗明明有、只是刻度太粗的時候，下游要說得出「是錶這邊算不準」，不能叫人把錶戴好。"""
        return self.confidence >= TRUST_MIN and not self.coarse

    @property
    def duration_s(self) -> float:
        return (self.end_ms - self.start_ms) / 1000

    @property
    def artifact_pct(self) -> float:
        return 100.0 * sum(1 for b in self.beats if b.artifact) / max(1, len(self.beats))

    @property
    def clean(self) -> list[int]:
        """乾淨的那些拍。**注意：這些拍不保證彼此相鄰** ——
        算 RMSSD 時要用 pairs()，不要直接對這個列表做相鄰差。"""
        return [b.ms for b in self.beats if not b.artifact]

    def pairs(self) -> list[tuple[int, int]]:
        """真正相鄰、而且兩邊都乾淨的成對心跳。**RMSSD 只能用這個算。**

        這是整支程式的重點：雜訊拍不是「刪掉」，是**把它兩側的配對一起作廢**。
        刪掉會讓它的前後兩拍變成假的相鄰 —— 那正是舊版 +440% 的來源。"""
        out = []
        for a, b in zip(self.beats, self.beats[1:]):
            if not a.artifact and not b.artifact:
                out.append((a.ms, b.ms))
        return out


def _load(path: Path) -> list[dict]:
    out = []
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            r = json.loads(line)
        except json.JSONDecodeError:
            continue

        # 沒戴在手上的時候，PPG 照樣會吐出看似合理的 IBI，而且 status 也是 1（量到過）。
        # HRV 比心率更依賴真實相鄰拍；明確 off、unknown 或無效狀態
        # 都不可進連續段，空窗要靠下面的 sensor_t 閘門切開。
        if not (r.get("type") == "hr_ibi" and r.get("sensor_t")
                and str(r.get("on_body")) in ("on", "inferred_on", "True")
                and r.get("status") == 1):
            continue
        # 新格式：讀 ibi_raw 全部拍子（見檔頭「IBI 不是毫秒」），整包一段。
        #   條件不能寫成「ibi 有東西才收」：新錶的 ibi 只留 st=0，多半是空的，整包會被丟掉。
        raw = r.get("ibi_raw")
        if isinstance(raw, list) and isinstance(r.get("ibi_st"), list):
            seg = r.get("seg") or []
            hrs = [h for h in (r.get("hrs") or [r.get("hr")]) if isinstance(h, (int, float)) and h > 0]
            if raw and hrs:
                t_start = int(seg[0][0]) if seg else int(r["sensor_t"])
                t_end = int(seg[-1][0]) + 1000 if seg else t_start + int(sum(raw))
                out.append({**r, "ibi": [int(x) for x in raw], "raw": True,
                            "hr_med": sorted(hrs)[len(hrs) // 2], "t_start": t_start, "t_end": t_end})
            continue
        if r.get("ibi"):
            seg = r.get("seg")
            if isinstance(seg, list) and seg:   # 新版錶 app 把 15 秒合成一包，照 seg 拆回原本的小段
                ibi, k = r["ibi"], 0
                for st_t, n in seg:
                    n = int(n)
                    if n > 0:
                        out.append({**r, "ibi": ibi[k:k + n], "sensor_t": st_t, "seg": None})
                    k += n
            else:
                out.append(r)
    return out


def contiguous_runs(records: list[dict]) -> list[list[Beat]]:
    """把封包串成「時間真的接得上」的連續段。

    ## sensor_t 是封包的**第一拍**，不是最後一拍

    第一版猜成最後一拍，每一拍的時間都往回推，
    大包最多把時間放早 378 秒。

    怎麼確定的：用寫檔當下的牆上時間 `t` 去對 `sensor_t`。
    小包（1~2 拍）量出兩者是同一個時鐘（差 +120 ms）。
    然後看大包：`t - sensor_t` 全部都 **≥ 整包時長**，而不是接近零。
        · 若 sensor_t 是最後一拍 → t - sensor_t 應該只有幾十毫秒的送達延遲
        · 若 sensor_t 是第一拍   → t - sensor_t 應該 ≈ 整包時長（或更多）
    實測 156 個大包全部符合後者。

    ⚠️ **但這個錯不影響 RMSSD 的數值。** 同一批資料兩種算法各跑一次，中位數只差 0.1 毫秒，
        因為大包裡那幾百拍本來就真的相鄰，錨點放哪裡不改變「相鄰差」。
        錯的是**窗口的時間標籤**（差幾分鐘），不是心率變異度本身。
        —— 記在這裡，是為了下次有人發現這個錯的時候，不會連對的結論一起推翻。

    ## 資料長什麼樣

    三星送兩種形狀的封包，差非常多：
        小包：1~2 拍，每秒一個
        大包：一次幾百拍（最大 622 拍 ≈ 378 秒），中間隔幾分鐘才來一次
    **92% 的心跳在大包裡**（69,239 / 75,030）。所以真正撐起 HRV 的是大包，
    而大包內部的相鄰性是可信的。

    ## 接合判準

    前一包的**結尾**要接得上這一包的**開頭**：
        prev_end = prev_sensor_t + sum(prev_ibis)
        接得上 ⟺ |這一包的 sensor_t − prev_end| ≤ JOIN_TOL_MS

    ⚠️ 第一版拿「這一包的總和」去對兩包 sensor_t 的差，那是「sensor_t 是最後一拍」
    那個假設下的正確寫法。改了錨點就必須跟著改，兩者是一組的。"""
    raws = [r for r in records if r.get("raw")]
    records = sorted((r for r in records if not r.get("raw")), key=lambda r: r["sensor_t"])
    runs: list[list[Beat]] = _raw_runs(raws) if raws else []
    cur: list[Beat] = []
    prev_end: int | None = None

    for r in records:
        ibis = [int(x) for x in r["ibi"]]
        if not ibis:
            continue
        t0 = int(r["sensor_t"])

        # 上一包的結尾接不上這一包的開頭 → 中間掉了心跳，必須切斷
        if prev_end is not None and abs(t0 - prev_end) > JOIN_TOL_MS:
            if cur:
                runs.append(cur)
            cur = []

        # 每一拍的絕對時間從封包**開頭**往後推：t_ms ＝ 起點加上到這一拍為止的所有間隔。
        t = t0
        for ms in ibis:
            t += ms
            cur.append(Beat(ms=ms, t_ms=t, artifact=False))
        prev_end = t

    if cur:
        runs.append(cur)
    return runs


RUN_UNIT_K: dict[int, float] = {}
"""新格式連續段（用那個 list 的 id 當鍵）→ 它的單位比值 k。extract_windows 拿去標在 Window 上；
不在這裡的就是舊格式。"""


def unit_ratio(raw: list[int], hr_per_beat: list[float]) -> float:
    """k＝中位(raw ÷ (60000/HR))。Galaxy Watch Ultra 2 實測約 1.31～1.33，有一次系統更新之後變成約 1.00（見檔頭 🟢）；舊錶約 1.0。
    用中位數，是因為混進去的兩拍併一拍會把平均拉高。"""
    rs = sorted(v / (60000.0 / h) for v, h in zip(raw, hr_per_beat) if v > 0 and h > 0)
    return rs[len(rs) // 2] if rs else 1.0


def _raw_runs(records: list[dict]) -> list[list[Beat]]:
    """新格式（ibi_raw）串連續段。
      · 包內的拍子是連續的（每分鐘拍數 ÷ HR＝0.996，一拍不少）
      · 包與包：這包的 t_start（seg 第一秒）接得上上包的 t_end（seg 最後一秒＋1 秒）才接。
        **不能像舊格式那樣用 IBI 總和判斷**：單位比值是 1.31 的時候，總和永遠對不上時間，會每一包都切斷
      · 每段算一個 k，raw ÷ k → 毫秒，之後濾波、配對、切窗都照舊"""
    records = sorted(records, key=lambda r: r["t_start"])
    runs: list[list[Beat]] = []
    cur: list[tuple[int, float]] = []    # (raw, hr)
    cur_t0: int | None = None
    prev_end: int | None = None

    def close():
        if not cur:
            return
        k = unit_ratio([v for v, _ in cur], [h for _, h in cur])
        t = cur_t0
        beats: list[Beat] = []
        for v, _ in cur:
            ms = int(round(v / k))
            t += ms
            beats.append(Beat(ms=ms, t_ms=t, artifact=False, raw=v))
        RUN_UNIT_K[id(beats)] = k
        runs.append(beats)

    for r in records:
        if prev_end is not None and abs(r["t_start"] - prev_end) > JOIN_TOL_MS:
            close(); cur = []; cur_t0 = None
        if cur_t0 is None:
            cur_t0 = r["t_start"]
        cur.extend((int(v), float(r["hr_med"])) for v in r["ibi"])
        prev_end = r["t_end"]
    close()
    return runs


def _load_motion(path: Path) -> list[tuple[int, float]]:
    """(sensor_t, still_ratio)，照時間排好。給窗口算靜止比例用。"""
    out = []
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        if '"motion"' not in line:
            continue
        try:
            r = json.loads(line)
        except json.JSONDecodeError:
            continue
        if r.get("type") == "motion" and r.get("still_ratio") is not None and r.get("sensor_t"):
            out.append((int(r["sensor_t"]), float(r["still_ratio"])))
    out.sort()
    return out


def mark_artifacts(beats: list[Beat]) -> None:
    """
    就地標記雜訊，**不刪除**。

    兩道：
      ① 生理上不可能的值
      ② Malik 20% 規則 —— 跟**局部中位數**比，不是跟前一拍比。
         跟前一拍比會連鎖誤判：一個雜訊會把它後面那個正常拍也拖下水。
    """
    n = len(beats)
    for i, b in enumerate(beats):
        if not (IBI_MIN_MS <= b.ms <= IBI_MAX_MS):
            b.artifact = True

    # 局部中位數用前後各 5 拍（只看非離群的），避開被雜訊帶歪
    for i, b in enumerate(beats):
        if b.artifact:
            continue
        lo, hi = max(0, i - 5), min(n, i + 6)
        nb = sorted(x.ms for j, x in enumerate(beats[lo:hi], lo)
                    if j != i and IBI_MIN_MS <= x.ms <= IBI_MAX_MS)
        if len(nb) < 3:
            continue
        med = nb[len(nb) // 2]
        if abs(b.ms - med) > med * ECTOPIC_RATIO:
            b.artifact = True


def extract_windows(
    runs: list[list[Beat]],
    window_s: int = WINDOW_S,
    warmup_s: int = WARMUP_S,
    max_artifact_pct: float = MAX_ARTIFACT_PCT,
    motion: list[tuple[int, float]] | None = None,
    coarse_from_ms: int | None = None,
) -> list[Window]:
    """
    從連續段裡切出可用的窗口。

    窗口彼此**不重疊** —— 重疊的窗口會讓同一批心跳被算好幾次，
    之後做統計時會低估變異、高估信心。

    coarse_from_ms：從這一刻起，刻度太粗的窗標成不採用（見 Window.coarse）。None＝不擋。
    """
    import bisect
    mt = [t for t, _ in (motion or [])]

    def still_between(a: int, b: int) -> float | None:
        if not mt:
            return None
        lo, hi = bisect.bisect_left(mt, a), bisect.bisect_right(mt, b)
        xs = [motion[i][1] for i in range(lo, hi)]
        if not xs:
            return None
        return sum(1 for x in xs if x >= STILL_RATIO) / len(xs)

    out: list[Window] = []
    for run in runs:
        if len(run) < 10:
            continue
        k = RUN_UNIT_K.get(id(run))
        is_raw = k is not None
        cap = max(max_artifact_pct, RAW_MAX_ARTIFACT_PCT) if is_raw else max_artifact_pct
        mark_artifacts(run)

        t0 = run[0].t_ms + warmup_s * 1000     # 前 60 秒丟掉
        cur: list[Beat] = []
        w_start: int | None = None

        for b in run:
            if b.t_ms < t0:
                continue
            if w_start is None:
                w_start = b.t_ms
            cur.append(b)
            if b.t_ms - w_start >= window_s * 1000:
                w = Window(beats=cur, start_ms=w_start, end_ms=b.t_ms,
                           still=still_between(w_start, b.t_ms), unit_k=k or 1.0, raw=is_raw,
                           step=grid_step([x.raw for x in cur]) if is_raw else 0, coarse_from_ms=coarse_from_ms)
                if w.artifact_pct <= cap and len(w.pairs()) >= 30:
                    out.append(w)
                cur, w_start = [], None
        # 尾巴不足一個窗口就丟掉 —— 不同長度的 RMSSD 不能互相比較
    return out


def windows_from_file(path: str | Path, trusted_only: bool = True, **kw) -> list[Window]:
    """讀一天的檔，切出窗口。預設只回可信的，錶腦和報告都用這個；
    要查為什麼沒有窗口時，傳 trusted_only=False 看全部。
    從哪一刻起用刻度擋，照設定檔的切點（coarse_from_ms()）；切點讀不到會丟 EraCutsUnreadable，不會當成沒有。"""
    p = Path(path)
    kw.setdefault("coarse_from_ms", coarse_from_ms())
    ws = extract_windows(contiguous_runs(_load(p)), motion=_load_motion(p), **kw)
    return [w for w in ws if w.trusted] if trusted_only else ws


if __name__ == "__main__":
    utf8_output.on()
    import sys
    from datetime import date
    from statistics import median

    p = Path(sys.argv[1]) if len(sys.argv) > 1 else \
        Path(__file__).resolve().parent.parent / "生理資料" / "手錶橋接" / f"{date.today():%Y-%m-%d}.jsonl"
    if not p.exists():
        sys.exit(f"沒有這個檔：{p}\n（今天的資料還沒收進來，或指定別的檔：python ibi_windows.py <檔案>）")
    recs = _load(p)
    runs = contiguous_runs(recs)
    print(f"檔案 {p.name}")
    print(f"  有 IBI 的封包 {len(recs)} 個")
    print(f"  切出連續段 {len(runs)} 段")
    lens = sorted((sum(b.ms for b in r) / 1000) for r in runs)
    if lens:
        print(f"  連續段長度：最短 {lens[0]:.0f} 秒　中位 {median(lens):.0f} 秒　最長 {lens[-1]:.0f} 秒")
        print(f"  ≥5 分鐘的連續段：{sum(1 for x in lens if x >= 300)} 段")
    try:
        ws = extract_windows(runs, motion=_load_motion(p), coarse_from_ms=coarse_from_ms())
    except EraCutsUnreadable as e:
        sys.exit(f"  切不了窗口：{e}")
    print(f"  可用的 5 分鐘窗口：{len(ws)} 個（其中可信的 {sum(1 for w in ws if w.trusted)} 個"
          f"，只因為刻度太粗不採用的 {sum(1 for w in ws if w.coarse and w.confidence >= TRUST_MIN)} 個）")
    if ws:
        print(f"  雜訊比例中位數：{median(w.artifact_pct for w in ws):.2f}%")
    hours: dict[int, list[Window]] = {}
    for w in ws:
        if w.raw:
            hours.setdefault(dt.datetime.fromtimestamp(w.start_ms / 1000).hour, []).append(w)
    if hours:
        # 找「換尺」的那一刻用：單位比值從 1.3 上下跳到 1.0 上下（或反過來）的那個小時，就是要填進設定檔的切點
        print("  每小時的單位比值／最粗的刻度：")
        for h in sorted(hours):
            print(f"    {h:02d} 時　k={median(w.unit_k for w in hours[h]):.2f}　刻度 {max(w.step for w in hours[h])}　{len(hours[h])} 窗")
