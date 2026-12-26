"""語音筆記的標籤：關鍵字只能當提示，讀過整句的人（或 AI）寫下的才算數。句子全部是編的。"""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import 今天的故事 as story
import 聽懂她說什麼 as tags

AT = "2026-01-05T09:30:12"


class VoiceTagTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.manual = self.root / "人工標記.json"
        p = patch.object(tags, "MANUAL", self.manual)
        p.start()
        self.addCleanup(p.stop)

    def label(self, text, when=None):
        return tags.抽標籤(text, when)

    def test_a_keyword_hit_is_only_a_hint(self):
        got, notes = self.label("剛散步回來。", AT)
        self.assertEqual(got, [], "關鍵字猜的不能算進校準進度")
        self.assertIn("還沒有人讀過", notes[0])
        self.assertIn("運動", notes[0])

    def test_things_that_did_not_happen_are_blocked(self):
        for text, why in (("待會要去散步。", "待會"), ("昨天沒有運動。", "沒有"), ("明天要吃藥。", "明天")):
            with self.subTest(text=text):
                _, notes = self.label(text)
                self.assertIn("猜不出來", notes[0])
                self.assertTrue(any(f"前面有「{why}」" in n for n in notes[1:]), notes)

    def test_words_pushed_apart_are_still_found(self):
        self.assertIn("運動", self.label("走了很久的路。")[1][0])

    def test_a_label_written_after_reading_counts(self):
        self.manual.write_text(json.dumps({AT: ["exercise", "meal"]}), encoding="utf-8")
        self.assertEqual(self.label("吃完飯去散步。", AT), (["exercise", "meal"], [tags.READ]))

    def test_a_broken_label_file_means_not_read_yet(self):
        self.manual.write_text("{寫到一半", encoding="utf-8")
        got, notes = self.label("剛散步回來。", AT)
        self.assertEqual(got, [])
        self.assertIn("還沒有人讀過", notes[0])

    def test_story_tells_the_three_states_apart(self):
        """讀過有標籤／讀過沒有標籤／還沒讀：印成一樣的字，就不知道還欠多少沒讀。"""
        day = "2026-01-05"
        at = [f"{day}T09:00:00", f"{day}T12:00:00", f"{day}T15:00:00"]
        self.manual.write_text(json.dumps({at[0]: ["exercise"], at[1]: []}), encoding="utf-8")
        bio, voice = self.root / "bio", self.root / "voice"
        bio.mkdir(); voice.mkdir()
        (bio / f"{day}.jsonl").write_text(json.dumps({"t": f"{day}T08:00:00", "type": "motion", "on_body": "on", "trust": True, "activity": 5}), encoding="utf-8")
        (voice / f"{day}.jsonl").write_text("\n".join(json.dumps({"t": t, "text": x}, ensure_ascii=False) for t, x in
                                                     zip(at, ("去公園繞一圈。", "書櫃終於整理好了。", "剛散步回來。"))), encoding="utf-8")
        with patch.object(story, "BIO", bio), patch.object(story, "VOICE", voice):
            lines = story.故事(day).splitlines()
        after = {text: next(lines[i + 1].strip() for i, x in enumerate(lines) if text in x)
                 for text in ("去公園繞一圈", "書櫃終於整理好了", "剛散步回來")}
        self.assertTrue(after["去公園繞一圈"].startswith("讀成：運動"), after)
        self.assertTrue(after["書櫃終於整理好了"].startswith("讀過了"), after)
        self.assertIn("還沒有人讀過", after["剛散步回來"])
        self.assertEqual(len(set(after.values())), 3)


if __name__ == "__main__":
    unittest.main()
