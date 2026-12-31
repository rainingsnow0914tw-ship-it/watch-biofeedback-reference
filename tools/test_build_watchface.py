# -*- coding: utf-8 -*-
"""兩套錶面：組得出來、結構對、圖都在、圖的清單就是看過的那一份，而且「會自己換」的地方真的會換。

錶面檔寫錯，錶不會講，只會整片黑或少一塊。這裡不用真的錶，拿一個假的時刻去算每一條算式，
看那一刻會輪到哪一支：聖誕三款每個整點換不換、新年那一款跨年那一刻拆不拆、七隻貓是不是一天一隻。
算的是倉庫裡真的要編成安裝檔的那兩份 xml，不是另外抄一份。

這裡驗不到的：錶上實際畫出來長怎樣、耗不耗電、點下去錶 App 有沒有開。那些只有裝到真錶才知道。
所有時刻、電量、步數都是編的。只寫暫存資料夾。
跑：python -X utf8 test_build_watchface.py"""
import hashlib
import re
import shutil
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
import build_watchface as bw

FACES = bw.faces()
XML = {k: v[0].read_text(encoding="utf-8") for k, v in FACES.items()}
TREE = {k: ET.fromstring(x.encode("utf-8")) for k, x in XML.items()}
# 圖是一張一張用眼睛看過才放進來的。這裡把清單釘死：幾張、檔名排好之後的指紋。
# 多一張、少一張、改一個檔名，test_image_list_is_the_reviewed_one 都會紅。
# 要加圖或換檔名：先把那張圖打開看過，再照測試印出來的數字更新這裡。只換圖的內容、檔名不變，這條抓不到，一樣要先看過。
REVIEWED = {'xmas': (224, '0702295c29e4ddff'), 'newyear': (142, 'c99e8b275fba19f8')}


def cond(root, first):
    """名字開頭是 first 的那個 <Condition>（看它第一條算式的名字）。"""
    return next(c for c in root.iter("Condition") if c.find("Expressions")[0].get("name").startswith(first))


def pick(c, **when):
    b = bw.branch(c, bw.world(**when))
    return b.get("expression") or "Default"


class Compose(unittest.TestCase):
    def test_committed_xml_is_what_the_three_looks_compose_to(self):
        self.assertEqual(bw.compose(bw.read_looks(), bw.default_of(XML["xmas"])), XML["xmas"],
                         "src/xmas/res/raw/watchface.xml 跟 looks/xmas/ 對不上，跑一次 python tools/build_watchface.py")

    def test_shape(self):
        root = TREE["xmas"]
        conf = root.find("UserConfigurations/ListConfiguration")
        self.assertEqual(conf.get("id"), bw.PICK)
        self.assertEqual([o.get("id") for o in conf.findall("ListOption")], ["0", "1", "2", "3"])
        top = root.find("Scene/Condition")
        self.assertEqual([c.get("expression") for c in top.findall("Compare")], ["is_snowglobe", "is_cottage"])
        self.assertEqual([c[0].get("name") for c in top if c.tag != "Expressions"], list(bw.LOOKS))
        for k in bw.LOOKS:                                              # 三款的名字都加了自己的代號，不會撞
            names = [g.get("name") for g in top.iter("Group") if g.get("name").startswith(k + "_")]
            self.assertIn(f"{k}_lit", names)
            self.assertIn(f"{k}_dim", names)
        every = [g.get("name") for g in root.iter("Group")]
        self.assertEqual(len(every), len(set(every)), "群組撞名")

    def test_order_is_checked(self):
        looks = bw.read_looks()
        with self.assertRaises(ValueError):
            bw.compose(dict(reversed(list(looks.items()))))

    def test_default_look(self):
        x = bw.compose(bw.read_looks(), "cottage")
        self.assertIn('defaultValue="2"', x)
        self.assertEqual(bw.default_of(x), "cottage")


class Checks(unittest.TestCase):
    def test_both_faces_pass(self):
        for k, (xml, drawable, strings, info) in FACES.items():
            self.assertEqual(bw.check(XML[k], drawable, strings, info), [], k)

    def test_image_list_is_the_reviewed_one(self):
        for k, (_, drawable, _, _) in FACES.items():
            names = sorted(p.name for p in drawable.glob("*.*"))
            now = (len(names), hashlib.sha256("\n".join(names).encode()).hexdigest()[:16])
            self.assertEqual(now, REVIEWED[k], f"{k} 的圖檔清單跟看過的那一份不一樣。新的圖看過了再把 REVIEWED 改成 {now}")

    def test_every_used_image_exists_and_nothing_extra(self):
        for k, (_, drawable, _, _) in FACES.items():
            used = {e.get("resource") for e in TREE[k].iter() if e.tag in ("Image", "AnimatedImage")}
            have = {p.stem for p in drawable.glob("*.*")}
            self.assertEqual(used - have, set(), k)
            self.assertLessEqual(have - used, {"preview", *bw.OPTIONS}, k)

    def bad(self, change, face="newyear"):
        _, drawable, strings, info = FACES[face]
        return bw.check(change(XML[face]), drawable, strings, info)

    def test_catches_missing_image(self):
        self.assertTrue(any("不在" in b for b in self.bad(lambda x: x.replace('resource="ny_sky"', 'resource="ny_gone"'))))

    def test_catches_extra_file(self):
        _, drawable, strings, info = FACES["newyear"]
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp) / "drawable-nodpi"
            shutil.copytree(drawable, d)
            shutil.copyfile(d / "p_none.png", d / "p_one_more.png")
            out = bw.check(XML["newyear"], d, strings, info)
        self.assertTrue(any("p_one_more.png 沒有任何地方用到" in b for b in out), out)

    def test_catches_condition_without_default(self):
        out = self.bad(lambda x: re.sub(r"<Default>.*?</Default>", "", x, count=1, flags=re.S))
        self.assertTrue(any("沒有 <Default>" in b for b in out), out)

    def test_catches_two_things_in_one_branch(self):
        out = self.bad(lambda x: x.replace("<Default>", '<Default><Group name="one_more" x="0" y="0" width="2" height="2"/>', 1))
        self.assertTrue(any("剛好一樣東西" in b for b in out), out)

    def test_catches_unknown_source_and_function(self):
        self.assertTrue(any("HEART_RATE" in b for b in self.bad(lambda x: x.replace("[STEP_COUNT]", "[HEART_RATE]", 1))))
        self.assertTrue(any("算式" in b for b in self.bad(lambda x: x.replace("clamp(", "squash(", 1))))

    def test_catches_config_compared_as_number(self):
        out = self.bad(lambda x: x.replace('[CONFIGURATION.look] == "1"', "[CONFIGURATION.look] == 1"), "xmas")
        self.assertTrue(any("加引號" in b for b in out), out)

    def test_catches_menu_word_missing(self):
        out = self.bad(lambda x: x.replace('displayName="look_abao"', 'displayName="look_gone"'), "xmas")
        self.assertTrue(any("不在 strings.xml" in b for b in out), out)

    def test_catches_bad_launch_target(self):
        out = self.bad(lambda x: x.replace("com.example.watchbridge/com.example.watchbridge.CallActivity", "CallActivity"))
        self.assertTrue(any("點擊目標" in b for b in out), out)


class Expressions(unittest.TestCase):
    def test_values(self):
        S = bw.world(hour=13, minute=5, second=30.5, look="2")
        for text, want in [("floor([HOUR_0_23] / 10)", 1), ("[HOUR_0_23] % 10", 3), ("clamp(5, 0, 1)", 1), ("fract(2.25)", .25),
                           ("round(24 - [HOUR_0_23])", 11), ('[CONFIGURATION.look] == "2" ? 7 : 9', 7), ('[CONFIGURATION.look] == "1" ? 7 : 9', 9),
                           ("[MINUTE] < 9 && [HOUR_0_23] > 12 || [MONTH] == 1", True), ("0 - 3 * (2 + 1)", -9)]:
            self.assertEqual(bw.expr(text)(S), want, text)

    def test_rejects(self):
        for text in ("floor(", "[NOT_A_SOURCE] + 1", "1 + + ", "eval(1)", "1 2"):
            with self.assertRaises(ValueError, msg=text):
                bw.expr(text)


class XmasRotation(unittest.TestCase):
    """輪流：幾點除以 3 的餘數。指定了就不輪。"""
    top = TREE["xmas"].find("Scene/Condition")

    def look_at(self, **when):
        return bw.branch(self.top, bw.world(**when))[0].get("name")

    def test_changes_every_hour(self):
        for h in range(24):
            for m, s in ((0, 0.0), (30, 12.0), (59, 59.9)):
                self.assertEqual(self.look_at(hour=h, minute=m, second=s), bw.LOOKS[h % 3], (h, m, s))

    def test_pinned_look_stays(self):
        for i, k in enumerate(bw.LOOKS):
            self.assertEqual({self.look_at(hour=h, look=str(i + 1)) for h in range(24)}, {k})

    def test_unreadable_choice_falls_back_to_rotating(self):
        self.assertEqual([self.look_at(hour=h, look="") for h in (0, 1, 2)], list(bw.LOOKS))

    def test_only_the_current_look_is_drawn_and_tappable(self):
        for h in range(3):
            seen = bw.visible(TREE["xmas"], bw.world(hour=h))
            groups = {e.get("name").split("_")[0] for e in seen if e.tag == "Group"}
            self.assertEqual(groups, {bw.LOOKS[h]})
            taps = sorted(e.find("Launch").get("target").rsplit(".", 1)[1] for e in seen if e.tag == "PartDraw")
            self.assertEqual(taps, ["CallActivity", "TalkActivity"], "每一款剛好兩個點擊區：打電話、說話")

    def test_lit_and_dim_layers(self):
        for k in bw.LOOKS:
            lit, dim = (next(g for g in TREE["xmas"].iter("Group") if g.get("name") == f"{k}_{n}") for n in ("lit", "dim"))
            self.assertEqual(lit.find("Variant").attrib, {"mode": "AMBIENT", "target": "alpha", "value": "0"})
            self.assertEqual((dim.get("alpha"), dim.find("Variant").get("value")), ("0", "255"))


class NewYear(unittest.TestCase):
    root = TREE["newyear"]

    def opened(self, **when):
        return pick(cond(self.root, "gift_"), **when) == "gift_opened"

    def test_opens_by_itself_at_midnight(self):
        self.assertFalse(self.opened(year=2026, month=12, day=31, hour=23, minute=59, second=59.9))
        self.assertTrue(self.opened(year=2027, month=1, day=1, hour=0, minute=0, second=0.0))

    def test_stays_open_afterwards(self):
        for y, m in ((2027, 1), (2027, 6), (2027, 12), (2028, 1), (2030, 12)):
            self.assertTrue(self.opened(year=y, month=m, day=15), (y, m))

    def test_if_the_watch_cannot_read_the_year(self):
        """年份讀成 0 的時候：一月照樣會開（靠月份那一半），十二月維持包著，不會提早露出來。"""
        self.assertTrue(self.opened(year=0, month=1, day=1))
        self.assertFalse(self.opened(year=0, month=12, day=31))
        self.assertFalse(self.opened(year=0, month=0, day=0))

    def test_countdown_on_the_last_day(self):
        c = cond(self.root, "countdown_")
        last = dict(year=2026, month=12, day=31)
        self.assertEqual(pick(c, **last, hour=20, minute=37), "countdown_hours")
        self.assertEqual(pick(c, **last, hour=23, minute=30), "countdown_mins")
        self.assertEqual(pick(c, **last, hour=23, minute=59), "countdown_secs")
        self.assertEqual(pick(c, year=2026, month=12, day=30, hour=20), "Default")
        hours = bw.expr("round(24 - [HOUR_0_23])")(bw.world(hour=20))
        self.assertEqual((hours, type(hours)), (4, int), "倒數要是整數，不能畫成 4.0")

    def test_one_cat_on_duty_each_day(self):
        c = cond(self.root, "duty_")
        week = [pick(c, year=2027, month=1, day=d) for d in range(1, 8)]
        self.assertEqual(week[0], "Default", "一月一日是第一隻")
        self.assertEqual(len(set(week)), 7, week)
        self.assertEqual([pick(c, year=2027, month=1, day=d) for d in range(8, 15)], week, "七天一輪")
        self.assertEqual(pick(c, year=2027, month=2, day=1), week[31 % 7], "跨月照算")

    def test_fireworks_only_in_the_first_ten_minutes(self):
        c = cond(self.root, "fest_back_")
        day1 = dict(year=2027, month=1, day=1)
        self.assertEqual(pick(c, **day1, hour=0, minute=9), "fest_back_show")
        self.assertEqual(pick(c, **day1, hour=0, minute=10), "fest_back_newyear")
        self.assertEqual(pick(c, **day1, hour=18), "fest_back_newyear")
        self.assertEqual(pick(c, year=2027, month=1, day=2), "Default")
        self.assertEqual(pick(c, year=2028, month=1, day=1, hour=0, minute=5), "Default", "只放 2027 那一次，隔年不重放")

    def test_lunar_new_year_and_lantern_festival(self):
        c = cond(self.root, "fest_back_")
        self.assertEqual([pick(c, year=2027, month=2, day=d) for d in (4, 5, 8, 9)], ["Default", "fest_back_lunar", "fest_back_lunar", "Default"])
        self.assertEqual(pick(c, year=2027, month=2, day=20), "fest_back_lantern")

    def test_battery_ring_and_step_lanterns(self):
        """外圈 20 顆燈一顆 5%；燈籠一盞 1000 步。看的是算式，不是畫面。"""
        alpha = lambda name, **w: next(float(bw.expr(e.find("Transform").get("value"))(bw.world(**w)))
                                       for e in self.root.iter("PartImage") if e.find("Image").get("resource") == name and e.find("Transform") is not None)
        lit = lambda **w: sum(1 for g in self.root.iter("Group") if re.fullmatch(r"lamp\d", g.get("name") or "")
                              and bw.expr([t for t in g.findall("Transform") if t.get("target") == "alpha"][0].get("value"))(bw.world(**w)) == 255)
        self.assertEqual([lit(steps=s) for s in (0, 999, 1000, 3457, 6000, 20000)], [0, 0, 1, 3, 6, 6])
        self.assertEqual(alpha("p_bulb_red", battery=78), 255, "第一顆（5%）在 78% 時是亮的")
        self.assertEqual(alpha("p_bulb_red", battery=10), 0, "20% 以下整圈換成低電量的顏色")


class FitsTheWatchApp(unittest.TestCase):
    """點擊要開的畫面、藍牙安裝收的套件名，都要跟這個倉庫的錶 App 對得上。"""

    def test_tap_targets_exist_in_the_wear_app(self):
        wear = (ROOT / "watch-app/wear/src/main/AndroidManifest.xml").read_text(encoding="utf-8")
        pkg = re.search(r'applicationId = "([\w.]+)"', (ROOT / "watch-app/wear/build.gradle.kts").read_text(encoding="utf-8"))[1]
        targets = {e.get("target") for k in TREE for e in TREE[k].iter("Launch")}
        self.assertEqual(targets, {f"{pkg}/{pkg}.CallActivity", f"{pkg}/{pkg}.TalkActivity"})
        for name in ("CallActivity", "TalkActivity"):
            block = re.search(rf'<activity\s+android:name="\.{name}".*?>', wear, re.S)
            self.assertIsNotNone(block, name)
            self.assertIn('android:exported="true"', block[0], f"{name} 沒有對外開放，錶面點了開不起來")

    def test_package_name_matches_bluetooth_installer(self):
        face = re.search(r'applicationId = "([\w.]+)"', (bw.FACE / "build.gradle.kts").read_text(encoding="utf-8"))[1]
        update = (ROOT / "watch-app/wear/src/main/java/com/example/watchbridge/UpdateService.kt").read_text(encoding="utf-8")
        self.assertEqual(face, re.search(r'FACE_PKG = "([\w.]+)"', update)[1])
        self.assertIn('include(":watchface")', (ROOT / "watch-app/settings.gradle.kts").read_text(encoding="utf-8"))

    def test_set_app_package(self):
        with tempfile.TemporaryDirectory() as tmp:
            face = Path(tmp) / "watchface"
            shutil.copytree(bw.FACE / "looks", face / "looks")
            raw = face / "src/newyear/res/raw"
            raw.mkdir(parents=True)
            shutil.copyfile(FACES["newyear"][0], raw / "watchface.xml")
            real, bw.FACE = bw.FACE, face
            try:
                self.assertEqual(bw.set_app_package("org.somebody.mywatch"), 8, "三款各兩個、新年兩個")
                texts = list(bw.read_looks().values()) + [(raw / "watchface.xml").read_text(encoding="utf-8")]
            finally:
                bw.FACE = real
        for t in texts:
            self.assertEqual(set(re.findall(r'<Launch target="([^"]+)"', t)),
                             {"org.somebody.mywatch/org.somebody.mywatch.CallActivity", "org.somebody.mywatch/org.somebody.mywatch.TalkActivity"})
        with self.assertRaises(SystemExit):
            bw.set_app_package("not a package")


if __name__ == "__main__":
    unittest.main()
