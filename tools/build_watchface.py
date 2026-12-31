#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""兩套錶面的組裝和檢查。只讀寫 watch-app/watchface/ 底下的檔，不碰手錶、不連網路。

    python tools/build_watchface.py                    組聖誕的輪流版，再把兩套都檢查一遍
    python tools/build_watchface.py --check            只檢查，不寫檔；輪流版跟三款對不上也算沒過
    python tools/build_watchface.py --default cottage  輪流版裝上去先固定在某一款（預設 rotate＝輪流）
    python tools/build_watchface.py --app-package com.yourname.watchbridge
                                                       錶 App 的套件名改過的話，把點擊要開的目標一起改掉

做兩件事。

一、把聖誕三款包成一份。三款各自是一份完整的錶面（watch-app/watchface/looks/xmas/），
    這支把它們放進同一個 <Condition>，加上「長按錶面 → 自訂」的選單，寫成
    watch-app/watchface/src/xmas/res/raw/watchface.xml。編安裝檔用的是寫出來的那一份。
    那一份有放進倉庫，所以只想編、不想跑 Python 的人可以直接用 gradle。

二、檢查。錶面檔寫錯，錶不會報錯，只會整片黑，或某一塊靜靜地不見。所以裝上去之前先在電腦上抓：
    xml 的結構、每一張被用到的圖都在、沒有多出來的圖、每一條算式都解析得過、
    <Condition> 每一支都有地方落、選單的字和小圖都有。

編安裝檔和裝到錶上的步驟在 docs/watchfaces.md。

需要：Python 3.11 以上，不用另外裝套件。
結束碼：0＝都過。1＝有東西不對（每一條都會印 FAIL）。
"""
from __future__ import annotations

import argparse
import math
import re
import sys
import xml.etree.ElementTree as ET
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FACE = ROOT / "watch-app" / "watchface"
N = 480                                    # 畫布。錶的螢幕不是 480，錶會自己縮放

# ---------------------------------------------------------------- 聖誕：三款包成一份
LOOKS = ("snowglobe", "cottage", "abao")   # 這個順序就是輪流的順序：幾點除以 3 的餘數 0、1、2
ROTATE = "rotate"
PICK = "look"                              # 自訂選單的代號，算式裡寫成 [CONFIGURATION.look]
# 選項的代號就是 0、1、2、3；名字和小圖都是資源名，字放在 strings.xml。
# 直接把字寫進 xml，三星的編輯畫面不認（別人在 Galaxy Watch 4 上量過，這裡照做）。
OPTIONS = ("look_rotate",) + tuple(f"look_{k}" for k in LOOKS)
HEAD = "聖誕錶面（三款輪流）：由 tools/build_watchface.py 從 looks/xmas/ 組出來，不要手改。說明在 docs/watchfaces.md"
# 「自訂」選單的小圖要經藍牙送到手機，AndroidX 規定全部加起來小於這個數；標題那一張和第一個選項同一張，算兩次
ICON_BYTES_MAX = 50_000


def scene_body(xml: str) -> str:
    """一份錶面的 <Scene> 裡面那一段，原樣拿出來（不重排，算式裡的 CDATA 才不會被改寫）。"""
    m = re.search(r"<Scene [^>]*>\n(.*)\n</Scene>", xml, re.S)
    if not m:
        raise ValueError("找不到 <Scene>")
    return m[1]


def prefixed(body: str, pre: str) -> str:
    """三款放在同一份裡，名字會撞（每一款都有 lit、dim、cat…），所以前面加上款式的代號。
    要改的是三種：群組的名字、算式的名字、<Compare> 指到的那個算式名。點擊區沒有名字，不用動。"""
    body = re.sub(r'(<Group name=")', rf"\g<1>{pre}", body)
    body = re.sub(r'(<Expression name=")', rf"\g<1>{pre}", body)
    return re.sub(r'(<Compare expression=")', rf"\g<1>{pre}", body)


def turn() -> str:
    """現在該看第幾款（0、1、2）：有指定就用指定的，沒指定就看現在幾點。

    自訂選單的值是文字，比的時候一定要加引號。拿數字去比不會報錯，只會靜靜地變成不成立。
    指定的排前面、輪流墊在最後：萬一錶讀不到自訂的值，也只是一直輪流，不會整片黑。"""
    e = f"(floor(([HOUR_0_23] * 60 + [MINUTE]) / 60) % {len(LOOKS)})"
    for i in reversed(range(len(LOOKS))):
        e = f'([CONFIGURATION.{PICK}] == "{i + 1}" ? {i} : {e})'
    return e


def compose(looks: dict[str, str], default: str = ROTATE) -> str:
    """三款包成一份。looks：{代號: 那一款完整的 watchface.xml}。

    用 <Condition> 挑，不用透明度藏。官方的規則是：<Compare> 裡的東西只有算式成立時才看得見、
    才會動、才收得到點擊，由上往下只用第一個成立的，都不成立就用 <Default>。
    所以同一刻剛好一款，亮著和暗著一定是同一款，沒輪到的兩款也點不到。
    改成把透明度設成 0 來藏的話，看不見的那兩款照樣收得到點擊。"""
    if tuple(looks) != LOOKS:
        raise ValueError(f"三款的順序要是 {LOOKS}")
    full = f'x="0" y="0" width="{N}" height="{N}"'
    first = next(iter(looks.values()))
    meta = "\n".join(re.findall(r"<Metadata [^>]*/>", first))
    scene = re.search(r"<Scene [^>]*>", first)[0]
    leaf = [f'<Group name="{k}" {full}>\n{prefixed(scene_body(x), k + "_")}\n</Group>' for k, x in looks.items()]
    ex = "".join(f'<Expression name="is_{k}"><![CDATA[{turn()} == {i}]]></Expression>' for i, k in enumerate(LOOKS[:-1]))
    body = (f"<Condition><Expressions>{ex}</Expressions>\n"
            + "".join(f'<Compare expression="is_{k}">\n{g}\n</Compare>\n' for k, g in zip(LOOKS[:-1], leaf))
            + f"<Default>\n{leaf[-1]}\n</Default></Condition>")
    word = lambda n, icon=None: f'displayName="{n}" screenReaderText="{n}" icon="{icon or n}"'
    conf = ("<UserConfigurations>\n"
            f'<ListConfiguration id="{PICK}" {word("look_label", OPTIONS[0])} defaultValue="{(ROTATE, *LOOKS).index(default)}">\n'
            + "".join(f'<ListOption id="{i}" {word(n)}/>\n' for i, n in enumerate(OPTIONS))
            + "</ListConfiguration>\n</UserConfigurations>\n")
    return (f'<?xml version="1.0" encoding="utf-8"?>\n<!-- {HEAD} -->\n<WatchFace width="{N}" height="{N}">\n'
            f"{meta}\n{conf}{scene}\n{body}\n</Scene>\n</WatchFace>\n")


def read_looks() -> dict[str, str]:
    return {k: (FACE / "looks" / "xmas" / f"{k}.xml").read_text(encoding="utf-8") for k in LOOKS}


# ---------------------------------------------------------------- 錶面的算式
# 照官方文件的運算子和函式自己解析，不丟給 Python 的 eval：eval 會把錶看不懂的寫法也算過去。
# 檢查的時候用它確認每一條都讀得懂；測試用它給一個假的時刻，看這一刻會畫哪一支。
FN = {"floor": math.floor, "ceil": math.ceil, "round": lambda x: math.floor(x + .5), "sin": math.sin, "cos": math.cos,
      "tan": math.tan, "atan": math.atan, "abs": abs, "pow": lambda a, b: float(a) ** b, "sqrt": math.sqrt,
      "deg": math.degrees, "rad": math.radians, "fract": lambda x: x - math.trunc(x), "clamp": lambda v, a, b: min(b, max(a, v))}
# 這兩套錶面用到的資料來源。多寫一個沒列在這裡的，檢查會擋下來：先去查官方有沒有、哪一版才有，再加進來
SOURCES = {"SECOND_MILLISECOND", "SECOND", "MINUTE", "HOUR_0_23", "DAY", "MONTH", "YEAR", "DAY_OF_WEEK", "BATTERY_PERCENT",
           "STEP_COUNT", "ACCELEROMETER_ANGLE_X", "ACCELEROMETER_ANGLE_Y", "WEATHER.IS_AVAILABLE", "WEATHER.TEMPERATURE"}
TOKEN = re.compile(r"\s*(\[[A-Za-z0-9_.]+\]|\"[^\"]*\"|\d+\.\d+|\d+|[A-Za-z_]\w*|&&|\|\||[<>=!]=|[-+*/%!()<>?:,])")
LEVELS = [["||"], ["&&"], ["==", "!="], ["<", "<=", ">", ">="], ["+", "-"], ["*", "/", "%"]]
OPS = {"||": lambda a, b: a or b, "&&": lambda a, b: a and b, "==": lambda a, b: a == b, "!=": lambda a, b: a != b,
       "<": lambda a, b: a < b, "<=": lambda a, b: a <= b, ">": lambda a, b: a > b, ">=": lambda a, b: a >= b,
       "+": lambda a, b: a + b, "-": lambda a, b: a - b, "*": lambda a, b: a * b, "/": lambda a, b: a / b if b else 0,
       "%": lambda a, b: math.fmod(a, b) if isinstance(a, float) or isinstance(b, float) else int(math.fmod(a, b))}


@lru_cache(None)
def expr(s: str):
    """錶面的算式 → 函式(資料來源的字典)。看不懂的寫法丟 ValueError。"""
    s = s.strip()
    tok, i = [], 0
    while i < len(s):
        m = TOKEN.match(s, i)
        if not m:
            raise ValueError(f"看不懂 {s[i:i + 12]!r}：{s}")
        tok.append(m[1])
        i = m.end()
    tok.append("")
    at = [0]

    def eat(want=None):
        t = tok[at[0]]
        if want is not None and t != want:
            raise ValueError(f"這裡該是 {want!r} 卻是 {t!r}：{s}")
        at[0] += 1
        return t

    def ternary():
        c = binary(0)
        if tok[at[0]] != "?":
            return c
        eat()
        a = ternary()
        eat(":")
        b = ternary()
        return lambda S: a(S) if c(S) else b(S)

    def binary(level):
        if level == len(LEVELS):
            return unary()
        a = binary(level + 1)
        while tok[at[0]] in LEVELS[level]:
            f, x, y = OPS[eat()], a, binary(level + 1)
            a = (lambda f, x, y: lambda S: f(x(S), y(S)))(f, x, y)
        return a

    def unary():
        t = eat()
        if t in ("-", "+", "!"):
            x = unary()
            return {"-": lambda S: -x(S), "+": x, "!": lambda S: not x(S)}[t]
        if t == "(":
            x = ternary()
            eat(")")
            return x
        if t.startswith("["):
            name = t[1:-1]
            if name not in SOURCES and not name.startswith("CONFIGURATION."):
                raise ValueError(f"沒列在 SOURCES 裡的資料來源 {name}：{s}")
            return lambda S: S[name]
        if t.startswith('"'):
            return lambda S: t[1:-1]
        if re.fullmatch(r"\d+(\.\d+)?", t):
            v = float(t) if "." in t else int(t)
            return lambda S: v
        if t in FN:
            eat("(")
            args = [ternary()]
            while tok[at[0]] == ",":
                eat()
                args.append(ternary())
            eat(")")
            return lambda S: FN[t](*(x(S) for x in args))
        raise ValueError(f"沒有這個函式或符號 {t!r}：{s}")

    r = ternary()
    if tok[at[0]]:
        raise ValueError(f"後面多了 {tok[at[0]:-1]}：{s}")
    return r


def world(year=2026, month=12, day=24, hour=10, minute=8, second=32.0, weekday=5, battery=78, steps=3457, look="0", tilt=0.0):
    """一個假的時刻，給算式用。weekday：1＝星期日。look：自訂選了第幾個，是文字不是數字。"""
    return {"SECOND_MILLISECOND": float(second), "SECOND": int(second), "MINUTE": minute, "HOUR_0_23": hour, "DAY": day,
            "MONTH": month, "YEAR": year, "DAY_OF_WEEK": weekday, "BATTERY_PERCENT": battery, "STEP_COUNT": steps,
            "ACCELEROMETER_ANGLE_X": float(tilt), "ACCELEROMETER_ANGLE_Y": 0.0, "WEATHER.IS_AVAILABLE": True,
            "WEATHER.TEMPERATURE": 18, f"CONFIGURATION.{PICK}": look}


def branch(cond: ET.Element, S: dict) -> ET.Element | None:
    """這一刻 <Condition> 落在哪一支：由上往下第一個成立的 <Compare>，都不成立就是 <Default>。"""
    on = {x.get("name"): expr(x.text)(S) for x in cond.find("Expressions")}
    return next((c for c in cond.findall("Compare") if on[c.get("expression")]), cond.find("Default"))


def visible(root: ET.Element, S: dict) -> list[ET.Element]:
    """這一刻真的會輪到的東西（沒被 <Condition> 擋掉的），攤平成一串。"""
    out = []

    def go(e):
        if e.tag == "Condition":
            b = branch(e, S)
            for c in (b if b is not None else ()):
                go(c)
            return
        out.append(e)
        for c in e:
            if c.tag in ("Group", "Condition", "PartImage", "PartText", "PartDraw", "PartAnimatedImage"):
                go(c)
    for c in root.find("Scene"):
        go(c)
    return out


# ---------------------------------------------------------------- 檢查
TAGS = {"WatchFace", "Metadata", "UserConfigurations", "ListConfiguration", "ListOption", "Scene", "Group", "PartImage",
        "PartText", "PartDraw", "PartAnimatedImage", "Image", "AnimatedImage", "AnimationController", "Text", "Font",
        "Template", "Parameter", "Transform", "Gyro", "Variant", "Condition", "Expressions", "Expression", "Compare",
        "Default", "Launch", "Rectangle", "Fill"}
PARTS = ("Group", "PartImage", "PartText", "PartDraw", "PartAnimatedImage")


def check(xml: str, drawable: Path, strings: Path, info: Path) -> list[str]:
    """一套錶面有哪些不對，一條一句；空的就是都過。"""
    bad: list[str] = []
    try:
        root = ET.fromstring(xml.encode("utf-8"))
    except ET.ParseError as e:
        return [f"xml 讀不進來：{e}"]
    if root.tag != "WatchFace" or (root.get("width"), root.get("height")) != (str(N), str(N)):
        bad.append(f"最外層要是 <WatchFace width={N} height={N}>")
    if root.find("Scene") is None:
        return bad + ["沒有 <Scene>"]
    bad += [f"沒見過的標籤 <{t}>" for t in sorted({e.tag for e in root.iter()} - TAGS)]

    # 圖：用到的都要在，在的都要用到。多出來的圖不會讓錶壞掉，但會白佔記憶體，也可能是不該放進來的東西。
    # 圖的清單另外在測試裡釘死（test_build_watchface.py），因為圖要人一張一張看過才能放
    files = {p.stem: p for p in drawable.glob("*.*")}
    used = {e.get("resource") for e in root.iter() if e.tag in ("Image", "AnimatedImage")}
    used |= {e.get("icon") for e in root.iter() if e.tag in ("ListConfiguration", "ListOption")}
    used.add(re.search(r'<Preview value="@drawable/(\w+)"', info.read_text(encoding="utf-8"))[1])
    bad += [f"xml 用到的圖 {n} 不在 {drawable.name}/" for n in sorted(used - set(files))]
    bad += [f"{drawable.name}/ 裡的 {files[n].name} 沒有任何地方用到" for n in sorted(set(files) - used)]

    # <Condition>：每一支 <Compare> 指到的算式都要有；一定要有 <Default>（沒有的話，都不成立時那一塊就空著）；
    # <Compare> 和 <Default> 裡面官方只准放一樣東西，要放好幾樣得先包成一個 <Group>
    for c in root.iter("Condition"):
        have = [x.get("name") for x in c.find("Expressions")] if c.find("Expressions") is not None else []
        label = have[0] if have else "?"
        if len(have) != len(set(have)):
            bad.append(f"<Condition>（{label}）裡的算式撞名")
        bad += [f"<Compare> 指到沒有的算式 {x.get('expression')}" for x in c.findall("Compare") if x.get("expression") not in have]
        if c.find("Default") is None:
            bad.append(f"<Condition>（{label}）沒有 <Default>")
        bad += [f"<{x.tag}>（{x.get('expression') or label}）裡面要剛好一樣東西，現在 {len(x)} 樣"
                for x in c if x.tag in ("Compare", "Default") and len(x) != 1]

    # 算式：每一條都要解析得過
    config = {c.get("id"): [o.get("id") for o in c.findall("ListOption")] for c in root.iter("ListConfiguration")}
    texts = [e.text or "" for e in root.iter("Expression")]
    texts += [e.get("value") for e in root.iter("Transform")] + [e.get("expression") for e in root.iter("Parameter")]
    texts += [v for e in root.iter("Gyro") for v in e.attrib.values()]
    for t in sorted(set(texts)):
        try:
            expr(t)
        except ValueError as e:
            bad.append(f"算式：{e}")
        for name, value in re.findall(r'\[CONFIGURATION\.(\w+)\] == ("?[^"\s)]*"?)', t):
            if name not in config:
                bad.append(f"算式用到沒有的自訂代號 {name}")
            elif not (value.startswith('"') and value.strip('"') in config[name]):
                bad.append(f"自訂的值要寫成加引號的選項代號，現在是 {value}：拿數字去比會靜靜地不成立")

    # 「自訂」選單：選項、字、Editable 三樣要一起。沒開 Editable，長按就沒有「自訂」；開了卻沒有選項，編輯畫面會當掉
    words = {e.get("name") for e in ET.fromstring(strings.read_bytes()).iter("string")}
    if "app_name" not in words:
        bad.append("strings.xml 沒有 app_name")
    editable = '<Editable value="true"' in info.read_text(encoding="utf-8")
    if editable != bool(config):
        bad.append("watch_face_info.xml 的 Editable 要跟「有沒有自訂選單」一致")
    for e in [x for x in root.iter() if x.tag in ("ListConfiguration", "ListOption")]:
        bad += [f"自訂選單的字 {e.get(k)} 不在 strings.xml" for k in ("displayName", "screenReaderText") if e.get(k) not in words]
    icons = [e.get("icon") for e in root.iter() if e.tag in ("ListConfiguration", "ListOption")]
    size = sum(files[i].stat().st_size for i in icons if i in files)
    if size >= ICON_BYTES_MAX:
        bad.append(f"自訂選單的小圖加起來 {size} 位元組，要小於 {ICON_BYTES_MAX}")

    # 點擊區：目標要寫成「套件名/完整的類別名」
    for e in root.iter("Launch"):
        if not re.fullmatch(r"[\w.]+/[\w.]+", e.get("target") or ""):
            bad.append(f"點擊目標的寫法不對：{e.get('target')}")
    return bad


def faces() -> dict[str, tuple[Path, Path, Path, Path]]:
    out = {}
    for flavor in ("xmas", "newyear"):
        res = FACE / "src" / flavor / "res"
        out[flavor] = (res / "raw" / "watchface.xml", res / "drawable-nodpi", res / "values" / "strings.xml", res / "xml" / "watch_face_info.xml")
    return out


def default_of(xml: str) -> str:
    m = re.search(r'<ListConfiguration [^>]*defaultValue="(\d)"', xml)
    return (ROTATE, *LOOKS)[int(m[1])] if m else ROTATE


def set_app_package(pkg: str) -> int:
    """點擊區要開的是錶 App 的畫面。App 的套件名改過，這裡沒跟著改，點了就沒有反應，也不會有錯誤訊息。"""
    if not re.fullmatch(r"[a-zA-Z]\w*(\.[a-zA-Z]\w*)+", pkg):
        raise SystemExit(f"套件名的寫法不對：{pkg}")
    n = 0
    for p in [FACE / "looks" / "xmas" / f"{k}.xml" for k in LOOKS] + [faces()["newyear"][0]]:
        t = p.read_text(encoding="utf-8")
        t2, k = re.subn(r'(<Launch target=")[\w.]+/[\w.]+\.(\w+")', rf"\g<1>{pkg}/{pkg}.\g<2>", t)
        p.write_text(t2, encoding="utf-8", newline="\n")
        n += k
    return n


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="組聖誕的輪流版，檢查兩套錶面")
    ap.add_argument("--check", action="store_true", help="只檢查，不寫檔")
    ap.add_argument("--default", choices=(ROTATE, *LOOKS), help="輪流版裝上去先看哪一款；不給就沿用現在那一份的")
    ap.add_argument("--app-package", help="錶 App 的套件名（預設是 com.example.watchbridge）")
    a = ap.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    all_faces = faces()
    xmas = all_faces["xmas"][0]
    now = xmas.read_text(encoding="utf-8") if xmas.exists() else ""
    if a.app_package and not a.check:
        print(f"點擊目標改成 {a.app_package}：{set_app_package(a.app_package)} 處")
    want = compose(read_looks(), a.default or default_of(now))
    fails = 0
    if a.check:
        if want != now:
            print("FAIL xmas：src/xmas/res/raw/watchface.xml 跟三款組出來的不一樣。跑一次 python tools/build_watchface.py（不加 --check）")
            fails += 1
    elif want != now:
        xmas.write_text(want, encoding="utf-8", newline="\n")
        print(f"寫好了 {xmas.relative_to(ROOT).as_posix()}（{len(want.encode('utf-8')) // 1024} KB）")
    for flavor, (xml, drawable, strings, info) in all_faces.items():
        bad = check(xml.read_text(encoding="utf-8"), drawable, strings, info)
        for b in bad:
            print(f"FAIL {flavor}：{b}")
        fails += len(bad)
        if not bad:
            n = len(list(drawable.glob("*.*")))
            print(f"OK {flavor}：{n} 張圖，xml {xml.stat().st_size // 1024} KB")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
