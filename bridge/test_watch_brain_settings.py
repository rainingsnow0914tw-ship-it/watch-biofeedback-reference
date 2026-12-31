"""手錶腦：設定讀不讀得到、提示詞組出來對不對、送出去的東西齊不齊。不開 claude、不連網路、不打 API。"""
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import watch_brain as wb


def settings(**persona):
    s = json.loads(json.dumps(wb.DEFAULTS))
    s["人設"].update(persona)
    return s


class SettingsTest(unittest.TestCase):
    def test_example_file_and_defaults_stay_in_step(self):
        """範例檔是給人抄的，程式裡的預設值是沒有設定檔時用的；兩邊不一樣，抄的人會拿到舊的那一份。"""
        example = json.loads((wb.CONFIG_DIR / "brain.example.json").read_text(encoding="utf-8"))
        for section, default in wb.DEFAULTS.items():
            with self.subTest(section=section):
                given = {k: v for k, v in example[section].items() if not k.startswith("_")}
                self.assertEqual(given, default)

    def test_usual_sleep_hours_are_blank_by_default(self):
        """沒填就是不知道。預設值放一個時段進去，身體狀態.py 就會拿別人的作息去算。"""
        self.assertEqual((wb.DEFAULTS["作息"]["平常幾點睡"], wb.DEFAULTS["作息"]["平常幾點起"]), ("", ""))

    def test_out_of_the_box_it_promises_nothing_the_repo_cannot_do(self):
        """這個倉庫沒有附排提醒、叫起床的程式。預設的表上寫了這些，模型就會一直答應、一直說「剛剛那句我沒接好」。"""
        cap = wb.DEFAULTS["能力表"]
        self.assertEqual((cap["A_開口就做得到"], cap["B_自己會主動做"]), ([], []))
        self.assertEqual(len(cap["C_看得到"]), 1, "這裡只附了讀手錶的程式")
        self.assertIn("錶", cap["C_看得到"][0])
        rules = wb.build_rules(settings())
        self.assertNotIn("：。", rules, "空的一格要寫明白是沒有，不能留一個空的冒號讓模型自己補")
        self.assertIn("現在沒有，不要答應這一類的事", rules)

    def test_the_tilt_rule_talks_about_the_hand_not_the_watch(self):
        """規則裡寫「手放桌上」，模型會講成「錶放在桌上」。主詞要寫明是使用者的手，而且直接講不要說成錶放著。"""
        rules = wb.build_rules(settings(代稱="他"))
        self.assertIn("他的手平放著", rules)
        self.assertIn("不要講成錶放在桌上", rules)
        self.assertNotIn("是手放桌上／鍵盤前", rules)


class NotInstalledTest(unittest.TestCase):
    """回話要靠另外裝的命令列工具。沒裝的時候要講得出是沒裝，不能是亂碼加 Broken pipe、結束碼還是 0。"""

    def test_spawn_says_what_is_missing(self):
        with patch.object(wb.shutil, "which", return_value=None), patch.object(wb.subprocess, "Popen") as popen:
            with self.assertRaises(wb.BrainNotInstalled) as e:
                wb.Brain({})._spawn()
        popen.assert_not_called()
        self.assertIn("命令列工具", str(e.exception))

    def test_ask_logs_the_reason_in_plain_words(self):
        said = []
        with patch.object(wb.shutil, "which", return_value=None), patch.object(wb, "_log", side_effect=said.append):
            self.assertIsNone(wb.Brain({}).ask("在嗎", "（身體）", "（記憶）"))
        self.assertTrue(any("命令列工具" in s for s in said), said)
        self.assertFalse(any("Broken pipe" in s for s in said), said)



class ReadingTheSettingsTest(unittest.TestCase):
    """設定只在啟動時讀一次。讀錯了，AI 會用別人的名字叫你，一直到下次重開。"""

    def load(self, local):
        with tempfile.TemporaryDirectory() as tmp:
            d, said = Path(tmp), io.StringIO()
            (d / "brain.example.json").write_text(json.dumps({"人設": {"使用者稱呼": "範例"}}), encoding="utf-8")
            (d / "brain.local.json").write_text(local, encoding="utf-8")
            with patch.object(wb, "CONFIG_DIR", d), contextlib.redirect_stderr(said):
                return wb.load_settings()["人設"]["使用者稱呼"], said.getvalue()

    def test_busy_for_a_moment_is_tried_again(self):
        real, refusals = Path.read_text, iter([PermissionError(13, "in use")])

        def busy_once(self, *a, **k):
            for e in refusals:
                raise e
            return real(self, *a, **k)
        with patch.object(Path, "read_text", busy_once):
            self.assertEqual(self.load(json.dumps({"人設": {"使用者稱呼": "本人"}})), ("本人", ""))

    def test_a_broken_file_is_said_out_loud(self):
        name, said = self.load('{"人設": {"使用者稱呼": "本人"')
        self.assertEqual(name, "範例")
        self.assertIn("brain.local.json", said)
        self.assertIn("修好之後要重開", said)


class FakeBrain(wb.Brain):
    """不真的開 claude：送出去的提示詞記進 seen，一律回「好」。"""
    running = False

    def __init__(self, seen):
        super().__init__()
        self.seen = seen

    def alive(self):
        return self.running

    def _spawn(self):
        self.running = True
        self.started_day = wb.dt.datetime.now().strftime("%Y-%m-%d")   # 不寫會被當成昨天開的，馬上收工重開

    def _ask_raw(self, prompt, timeout):
        self.seen.append(prompt)
        return {"ok": True, "text": "好"}

    def close(self):
        self.running = False


class WhatItSaidItselfTest(unittest.TestCase):
    def test_the_first_answer_knows_what_was_just_said(self):
        """腦還沒開的時候，程式先主動送了一句提醒，人回「好我現在去」。
        那一句沒有一起交給腦的話，它不知道人在回什麼，只好亂猜。"""
        seen = []
        with patch.object(wb, "RULES", "（規則）"), patch.object(wb, "_log"):
            b = FakeBrain(seen)
            b.note("衣服洗好了")
            b.ask("好我現在去", "（身體）", "（記憶）")
            b.ask("曬好了", "（身體）", "（記憶）")
        self.assertIn("說過：衣服洗好了）", seen[0])
        self.assertNotIn("衣服洗好了", seen[1], "講過的只帶一次")


class PronounTest(unittest.TestCase):
    """設定裡的「代稱」要真的用在每一句：只改了規則、忘了改每一輪的句子，模型會看到兩個人。"""

    def test_rules_follow_the_setting(self):
        rules = wb.build_rules(settings(代稱="他", 使用者稱呼="阿土"))
        self.assertNotIn("她", rules)
        self.assertIn("他", rules)

    def test_cli_brain_prompts_follow_the_setting(self):
        seen = []
        with patch.object(wb, "WHO", "他"), patch.object(wb, "RULES", "（規則）"), patch.object(wb, "_log"):
            b = FakeBrain(seen)
            b.prewarm("（記憶）")
            b.note("該起來走走了")
            b.ask("我剛回來", "（身體）", "（記憶）")
            b.close()
            b.ask("外面有點冷", "（身體）", "（記憶）")
        self.assertEqual(len(seen), 3)
        for prompt in seen:
            self.assertNotIn("她", prompt)
        self.assertIn("你主動跟他說過：該起來走走了", seen[1])
        self.assertIn("他說：「我剛回來」", seen[1])
        self.assertIn("他說：「外面有點冷」", seen[2])

    def test_api_brain_prompt_follows_the_setting(self):
        reply = SimpleNamespace(content=[SimpleNamespace(type="text", text="好")], usage=None, stop_reason="end_turn", model="x")
        sent = []

        def create(**kw):
            sent.append(kw["messages"][0]["content"])
            return reply

        client = SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(create=create)))
        with patch.object(wb, "WHO", "他"), patch.object(wb, "_log"), \
                patch.object(wb.ApiBrain, "_client", return_value=client), patch.object(wb.ApiBrain, "_ledger"):
            b = wb.ApiBrain()
            b.note("該起來走走了")
            self.assertEqual(b.ask("我剛回來", "（身體）", "（記憶）"), "好")
        self.assertNotIn("她", sent[0])
        self.assertIn("他說：「我剛回來」", sent[0])


class ModelAndPriceTest(unittest.TestCase):
    """模型名和價錢會變。程式裡寫死一份，過期了也沒有人知道，帳本照樣算出一個像真的數字。"""

    USAGE = SimpleNamespace(input_tokens=1_000_000, output_tokens=1_000_000, cache_read_input_tokens=0, cache_creation_input_tokens=0)
    FILLED = {"in": 1, "out": 2, "read": 0.5, "write_5m": 3, "write_1h": 4}

    def ledger_row(self, price):
        with tempfile.TemporaryDirectory() as tmp:
            book = Path(tmp) / "帳本.jsonl"
            with patch.object(wb, "API_LEDGER", book), patch.object(wb, "PRICE", price), patch.object(wb, "_log"):
                wb.ApiBrain()._ledger("回話", self.USAGE, 1.0)
            return json.loads(book.read_text(encoding="utf-8"))

    def test_nothing_is_filled_in_out_of_the_box(self):
        self.assertEqual((wb.DEFAULTS["API"]["模型"], wb.DEFAULTS["API"]["價目表"]), ("", {}))
        self.assertIsNone(wb.price_table(wb.DEFAULTS["API"]))

    def test_no_model_name_is_written_in_the_source(self):
        """註解裡也不寫：寫了就會被當成現在的事實照抄。"""
        text = Path(wb.__file__).read_text(encoding="utf-8")
        for name in ("opus", "sonnet-", "haiku"):
            self.assertNotIn("claude-" + name, text)

    def test_blank_price_table_means_no_money_figure(self):
        row = self.ledger_row(None)
        self.assertNotIn("usd_est", row, "沒填價目表不能寫 0，會被當成這一次免費")
        self.assertEqual((row["in"], row["out"]), (1_000_000, 1_000_000))

    def test_filled_price_table_is_used(self):
        self.assertEqual(self.ledger_row(wb.price_table({"價目表": self.FILLED}))["usd_est"], 3.0)

    def test_half_filled_price_table_is_not_used(self):
        for bad in ({"in": 1}, {**self.FILLED, "out": "很貴"}, {**self.FILLED, "read": None}, {**self.FILLED, "in": -1}, "見官網", None):
            with self.subTest(bad=bad):
                self.assertIsNone(wb.price_table({"價目表": bad}))

    def test_blank_model_does_not_call_out(self):
        """模型沒填就不開工、不去拿金鑰，回 None 讓外面退回原本那條路。"""
        said = []
        with patch.object(wb, "API_MODEL", ""), patch.object(wb, "_log", side_effect=said.append), \
                patch.dict("sys.modules", {"anthropic": None, "keyring": None}):
            self.assertIsNone(wb.ApiBrain().ask("我剛回來", "（身體）", "（記憶）"))
        self.assertTrue(any("模型" in s and "官方" in s for s in said), said)


class PrewarmTest(unittest.TestCase):
    def test_prewarm_starts_exactly_like_the_real_question(self):
        """快取只認從頭開始一模一樣的那一段。預熱少帶了工具，第一句就整包重寫，白花一次錢，也沒有任何錯誤。"""
        sent = []
        usage = SimpleNamespace()
        reply = SimpleNamespace(content=[SimpleNamespace(type="text", text="好")], usage=usage, stop_reason="end_turn", model="x")
        client = SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(create=lambda **kw: sent.append(json.loads(json.dumps(kw, default=str))) or reply)))
        with patch.object(wb, "_log"), patch.object(wb.ApiBrain, "_client", return_value=client), patch.object(wb.ApiBrain, "_ledger"):
            b = wb.ApiBrain()
            b.prewarm("（記憶）")
            b.ask("我剛回來", "（身體）", "（記憶）")
        warm, real = sent
        for part in ("model", "tools", "system", "output_config"):
            with self.subTest(part=part):
                self.assertEqual(warm[part], real[part])
        self.assertTrue(real["tools"])
        self.assertEqual(warm["max_tokens"], 0, "預熱只寫快取，不要它回話")
        self.assertNotIn("cache_control", warm, "自動快取會記在「（預熱）」那句後面，正式問的時候用不到")
        self.assertIn("cache_control", warm["system"][-1])


if __name__ == "__main__":
    unittest.main()
