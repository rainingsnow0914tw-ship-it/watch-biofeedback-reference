# -*- coding: utf-8 -*-
"""說明書答應過的幾件事，程式有沒有照做。讀的是倉庫裡的原始碼，不執行 App，不碰手機和手錶。

這幾條都是「說明書寫了不做，另一個檔卻做了」被抓到之後補的。
跑：python -X utf8 test_says_and_does.py"""
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKIP = {".git", ".gradle", "build", "node_modules", "__pycache__", "生理資料"}
TEXT = {".py", ".md", ".ps1", ".sh", ".kt", ".kts", ".bat", ".vbs", ".json", ".xml", ".html", ".js", ".txt"}


def text_files():
    for f in ROOT.rglob("*"):
        if f.is_file() and f.suffix.lower() in TEXT and not SKIP & set(f.relative_to(ROOT).parts) and f != Path(__file__).resolve():
            yield f, f.read_text(encoding="utf-8", errors="replace")


class SaysAndDoesTest(unittest.TestCase):
    def test_developer_mode_steps_are_not_reprinted_anywhere(self):
        """README 說三星的開發者模式「這裡不轉貼開啟步驟」。三星的說明也要求不要把步驟給 App 的使用者。"""
        # 首頁有兩份：README.md 是英文，README.zh-TW.md 是中文。兩份都要留著這句保證
        for page, promise in (("README.zh-TW.md", "不轉貼開啟步驟"), ("README.md", "the steps to turn it on are not reproduced here")):
            self.assertIn(promise, (ROOT / page).read_text(encoding="utf-8"), f"{page} 那句保證不見了，這條測試要跟著想一下")
        steps = re.compile(r"(Samsung Health|Health Platform|三星健康)[^\n]{0,40}(→|->|＞|>)[^\n]{0,40}(連點|點.{0,3}下|tap)", re.I)
        found = [f"{f.relative_to(ROOT).as_posix()}:{text[:m.start()].count(chr(10)) + 1}" for f, text in text_files() for m in steps.finditer(text)]
        self.assertEqual(found, [], "這幾行寫了開啟步驟，改成官方說明的連結")

    def test_watch_logs_a_notification_title_only_for_the_emergency_kind(self):
        """錶上的通知監聽：註解寫「非緊急類不記標題」。系統日誌也算記。"""
        src = (ROOT / "watch-app/wear/src/main/java/com/example/watchbridge/FallWatcher.kt").read_text(encoding="utf-8")
        body = src.split("override fun onNotificationPosted", 1)[1].split("companion object", 1)[0]
        for line in body.splitlines():
            code = line.split("//", 1)[0]
            if "Log." in code and ("$title" in code or "$text" in code) and "safety_assistance" not in body.split(line, 1)[0][-200:]:
                self.assertRegex(code.strip(), r"^if \(interesting\) Log\.", "這一行每一則通知都會跑，別人訊息的標題會進系統日誌")

    def test_the_probe_screen_is_not_called_an_ecg(self):
        """README 說心電圖、體脂「只是實驗，不是功能」。圖示和按鈕叫「量心電圖」，拿到的人會以為它真的在量。"""
        wear = ROOT / "watch-app/wear/src/main"
        manifest = (wear / "AndroidManifest.xml").read_text(encoding="utf-8")
        label = re.search(r'android:name="\.ProbeActivity".*?android:label="([^"]+)"', manifest, re.S).group(1)
        self.assertEqual(label, "感測器測試")
        for page, said in (("README.zh-TW.md", f"「{label}」的圖示"), ("README.md", f"an icon called 「{label}」")):
            self.assertIn(said, (ROOT / page).read_text(encoding="utf-8"), f"{page} 講的名字要跟錶上看到的一樣")
        shown = re.findall(r'(?:text = |button\()"([^"]*)"', "".join((wear / f"java/com/example/watchbridge/{n}.kt").read_text(encoding="utf-8") for n in ("ProbeActivity", "MarkActivity")))
        self.assertEqual([s for s in shown if "量心電圖" in s or "量體脂" in s], [])

    def test_the_setting_the_docs_tell_you_to_fill_in_exists_and_ships_empty(self):
        """說明書叫人把「換尺的時刻」填進設定檔。那一格要真的在範例裡、程式真的會去讀，而且範例裡是空的：
        哪一刻換的每支錶不一樣，範例放了一個時刻，照抄的人會把自己的資料切在別人的時刻上。"""
        key = "換尺的時刻"
        for page in ("docs/PITFALLS.md", "CHANGELOG.md"):
            self.assertTrue(key in (ROOT / page).read_text(encoding="utf-8"), f"{page} 沒有提到「{key}」這一格")
        example = json.loads((ROOT / "config/brain.example.json").read_text(encoding="utf-8"))
        self.assertEqual(example["心跳間隔"][key], [])
        self.assertIn(f'.get("{key}")', (ROOT / "bridge/ibi_windows.py").read_text(encoding="utf-8"), "程式沒有在讀這一格")


if __name__ == "__main__":
    unittest.main()
