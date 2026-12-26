"""手機那條管路壞了要看得出來；選配的第三方沒在跑，不能拖垮主力。全部用假的回答，不連任何手機。"""
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import 手機在哪
import 手機資料接回來 as pull

GOOD = {"ok": True, "days": 3, "sessions": [{"start": "2026-01-04T23:30:00+00:00", "end": "2026-01-05T06:30:00+00:00", "asleep_seconds": 21600}]}


class PhoneSleepPullTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def run_main(self, ours, *args, third=FileNotFoundError("沒有第三方的設定檔")):
        out = io.StringIO()
        with patch.object(pull, "BASE", self.root), patch.object(pull, "我們自己讀", return_value=ours), \
                patch.object(pull, "拉", side_effect=third), patch.object(pull.sys, "argv", ["x", *args]), \
                contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as stop:
            pull.main()
        return stop.exception.code, out.getvalue()

    def saved(self):
        f = self.root / "睡眠.json"
        return json.loads(f.read_text(encoding="utf-8")) if f.exists() else None

    def test_ours_works_without_the_third_party_app(self):
        code, text = self.run_main(GOOD)
        self.assertEqual((code, self.saved()), (0, GOOD))
        self.assertIn("實睡 6h00m", text)

    def test_how_to_fix_the_third_party_is_still_printed(self):
        code, text = self.run_main(GOOD, third=SystemExit("🔴 手機拒絕（401）\n   修法：貼新的鑰匙"))
        self.assertEqual(code, 0)
        self.assertIn("修法：貼新的鑰匙", text)

    def test_ours_failing_is_an_error(self):
        for answer in (None, {"ok": False, "why": "沒有授權"}):
            with self.subTest(answer=answer):
                code, _ = self.run_main(answer)
                self.assertEqual(code, 1, "回 0 的話，每天對一下.py 會以為這條是通的")
                self.assertIsNone(self.saved(), "讀不到的時候，不能把上次好的那份蓋掉")

    def test_a_config_we_cannot_read_is_not_a_missing_key(self):
        """設定檔壞了要講壞了。當成「沒有鑰匙」的話，只會看到一句「主力讀不到」，不知道去哪裡修。"""
        cfg = self.root / "puller_config.json"
        cfg.write_text('{"token": "abc', encoding="utf-8")
        out = io.StringIO()
        with patch.object(pull, "橋CFG", cfg), contextlib.redirect_stdout(out):
            self.assertIsNone(pull.我們自己讀(3))
        self.assertIn("puller_config.json 讀不到", out.getvalue())

    def test_the_address_may_be_blank(self):
        """範例檔寫「位址空著就好，會自己找」，這裡就不能因為沒填位址而不去問。"""
        cfg = self.root / "puller_config.json"
        cfg.write_text(json.dumps({"ip": "", "token": "key"}), encoding="utf-8")
        asked = []
        reply = contextlib.closing(io.BytesIO(json.dumps(GOOD).encode()))
        with patch.object(pull, "橋CFG", cfg), patch.object(手機在哪, "找手機", return_value=("http://phone", "Wi-Fi")), \
                patch.object(pull.urllib.request, "urlopen", side_effect=lambda req, timeout: asked.append(req) or reply):
            self.assertEqual(pull.我們自己讀(3), GOOD)
        self.assertEqual(asked[0].get_header("Authorization"), "Bearer key")

    def test_check_only_saves_nothing(self):
        self.assertEqual(self.run_main(GOOD, "--只檢查")[0], 0)
        self.assertIsNone(self.saved())


if __name__ == "__main__":
    unittest.main()
