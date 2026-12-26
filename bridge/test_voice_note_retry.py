# -*- coding: utf-8 -*-
"""語音筆記：轉文字失敗會再試（最多三次），沒轉成之前，手機上那份一律不刪。
假的手機、假的 Whisper、暫存資料夾；不連網、不碰 adb、不會真的去跑辨識模型。
「兩支同時在撈」那一條是真的開兩個程序。跑：python -X utf8 test_voice_note_retry.py"""
import contextlib
import importlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
V = importlib.import_module("語音筆記撈回來")

NAME = "語音_20260102_030405.m4a"       # 編的
NEXT_DAY = "語音_20260103_030405.m4a"   # 編的，隔天的另一段
DAY = "2026-01-02.jsonl"


class VoiceNoteTest(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup)
        self.dir = Path(t.name)
        self.phone = {NAME: b"x" * 50}      # 手機上有哪些錄音
        self.answers = []                   # 接下來每次辨識的結果；例外就是失敗。用完之後一律成功
        self.heard = []                     # 真的送去辨識的檔名
        self.ready = True
        self.swap("OUT_TEXT", self.dir)
        self.swap("OUT_AUDIO", self.dir / "原始錄音")
        self.swap("CORRECTIONS", self.dir / "沒有這個檔.json")
        self.swap("list_http_recordings", lambda: [
            {"name": n, "path": n, "size": len(b), "mtime": datetime(2026, 1, 2, 3, 5).timestamp(), "on_http": True}
            for n, b in self.phone.items()])
        self.swap("http_download", lambda n, local: bool(local.write_bytes(self.phone[n])))
        self.swap("http_delete", lambda n: self.phone.pop(n, None) is not None)
        self.swap("duration_sec", lambda p: 5.0)
        self.swap("whisper_ready", lambda: self.ready)
        self.swap("transcribe", self.transcribe)
        p = mock.patch.object(V.subprocess, "run", side_effect=AssertionError("這支測試不准叫外部程式"))
        p.start(); self.addCleanup(p.stop)

    def swap(self, name, value):
        p = mock.patch.object(V, name, value); p.start(); self.addCleanup(p.stop)

    def transcribe(self, local):
        self.heard.append(local.name)
        answer = self.answers.pop(0) if self.answers else "今天的測試句子"
        if isinstance(answer, Exception):
            raise answer
        return answer, 5.0

    def go(self, times=1) -> str:
        out = io.StringIO()
        with mock.patch.object(sys, "argv", ["x"]), contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            for _ in range(times):
                V.main()
        return out.getvalue()

    def rows(self):
        f = self.dir / DAY
        return [json.loads(x) for x in f.read_text(encoding="utf-8").splitlines()] if f.exists() else []

    def test_goes_well_the_first_time(self):
        self.go()
        self.assertEqual(([r["text"] for r in self.rows()], self.phone), (["今天的測試句子"], {}))
        self.assertTrue((self.dir / "原始錄音" / NAME).exists(), "電腦這份要留著")
        self.assertEqual((self.rows()[0]["t"], self.rows()[0]["t_src"]), ("2026-01-02T03:04:05", "檔名"))

    def test_failed_once_is_tried_again_and_nothing_is_deleted_before_that(self):
        self.answers = [V.TranscribeFailed("記憶體不夠")]
        self.go()
        self.assertEqual((len(self.phone), len(self.rows())), (1, 1))
        self.go()
        self.assertEqual((len(self.heard), [r["text"] for r in self.rows()], self.phone), (2, ["今天的測試句子"], {}))
        self.go(3)
        self.assertEqual(len(self.heard), 2, "轉好的不再重轉")

    def test_broken_recording_stops_after_three_tries_and_stays_on_the_phone(self):
        self.answers = [V.TranscribeFailed("壞檔")] * 20
        said = self.go(7)
        self.assertEqual((len(self.heard), len(self.phone), len(self.rows())), (3, 1, 1))
        self.assertIn("不再試", said)

    def test_rows_left_by_the_old_version_are_not_taken_as_done(self):
        """舊版把失敗也記成一行（沒有 ok 這一格）。升級之後要重轉，不是把手機那份刪掉。"""
        for text in ("（轉錄失敗：CUDA out of memory）", "（找不到本機 Whisper，沒有轉錄）", ""):
            with self.subTest(text=text):
                self.phone[NAME] = b"x" * 50
                (self.dir / "原始錄音").mkdir(exist_ok=True)
                (self.dir / "原始錄音" / NAME).write_bytes(b"x" * 50)
                (self.dir / DAY).write_text(json.dumps({"t": "2026-01-02T03:04:05", "text": text, "src": NAME}, ensure_ascii=False) + "\n", encoding="utf-8")
                self.answers = [V.TranscribeFailed("還是不行")]
                self.go()
                self.assertEqual(len(self.phone), 1)
                self.go()
                self.assertEqual(([r["text"] for r in self.rows()], self.phone), (["今天的測試句子"], {}))

    def test_stopped_in_the_middle_carries_on(self):
        (self.dir / "原始錄音").mkdir()
        (self.dir / "原始錄音" / NAME).write_bytes(b"x" * 50)      # 檔在、沒有紀錄：上次轉到一半被關掉
        self.go()
        self.assertEqual((len(self.heard), len(self.rows()), self.phone), (1, 1, {}))

    def test_still_growing_is_left_for_the_next_round(self):
        whole = self.phone[NAME]
        self.swap("http_download", lambda n, local: bool(local.write_bytes(whole[:20])))      # 傳到一半
        self.assertIn("沒撈完整", self.go())
        self.assertEqual((self.heard, len(self.phone), self.rows()), ([], 1, []))

    def test_no_whisper_yet_does_not_use_up_the_three_tries(self):
        self.ready = False
        self.assertIn("還不能轉文字", self.go(5))
        self.assertEqual((self.heard, len(self.phone)), ([], 1))
        self.ready = True                                          # 裝好了
        self.go()
        self.assertEqual((len(self.heard), self.phone), (1, {}))

    def test_similar_names_are_not_mixed_up(self):
        """錄音1 還沒轉成、錄音10 轉好了：不能因為名字像就把 錄音1 當成做完了。"""
        self.phone.clear()
        self.phone.update({"錄音10.m4a": b"y" * 60, "錄音1.m4a": b"x" * 50})
        self.answers = ["第十段", V.TranscribeFailed("記憶體不夠")]
        self.go()
        self.assertEqual(list(self.phone), ["錄音1.m4a"])
        self.go()
        self.assertEqual((self.heard, self.phone), (["錄音10.m4a", "錄音1.m4a", "錄音1.m4a"], {}))

    def test_day_file_that_cannot_be_read_is_not_overwritten(self):
        (self.dir / DAY).write_text(json.dumps({"t": "2026-01-02T01:00:00", "text": "早一點的一段", "src": "早.m4a"}, ensure_ascii=False) + "\n", encoding="utf-8")
        before, real = (self.dir / DAY).read_bytes(), Path.read_text

        def locked(p, *a, **k):
            if p.name == DAY:
                raise PermissionError(13, "別的程式正開著")
            return real(p, *a, **k)
        with mock.patch.object(Path, "read_text", locked):
            self.assertIn("沒處理完", self.go())
        self.assertEqual(((self.dir / DAY).read_bytes(), len(self.phone)), (before, 1))
        self.go()
        self.assertEqual([r["text"] for r in self.rows()], ["早一點的一段", "今天的測試句子"])

    def test_one_ruined_day_does_not_block_the_others(self):
        """其中一天的紀錄檔壞成亂碼：那一段留著不動，別天的錄音照樣要轉。"""
        (self.dir / DAY).write_bytes(b"\xff\xfe\x00broken")
        self.phone[NEXT_DAY] = b"y" * 60
        self.assertIn("沒處理完", self.go())
        self.assertEqual((self.heard, list(self.phone)), ([NEXT_DAY], [NAME]))
        self.assertEqual((self.dir / DAY).read_bytes(), b"\xff\xfe\x00broken")


class WhichPhoneTest(unittest.TestCase):
    """電腦接著兩支手機，兩支都裝了這個 App：只撈指定的那一支。"""
    def setUp(self):
        t = tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup)
        self.root = Path(t.name)
        (self.root / "手錶橋接").mkdir()
        self.config = self.root / "手錶橋接" / "puller_config.json"
        listing = "List of devices attached\nOTHER device model:SM_S000\nMINE device model:SM_S000\n\n"
        for p in (mock.patch.object(importlib.import_module("手機在哪"), "ROOT", self.root), mock.patch.dict(os.environ),
                  mock.patch.object(V.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0, listing, ""))):
            p.start(); self.addCleanup(p.stop)
        os.environ.pop("PHONE_SERIAL", None)

    def test_only_the_phone_you_named(self):
        self.assertEqual(V.phone_serial(), "OTHER", "沒有指定：名單上的第一支")
        self.config.write_text(json.dumps({"serial": "MINE"}), encoding="utf-8")
        self.assertEqual(V.phone_serial(), "MINE")
        os.environ["PHONE_SERIAL"] = "NOT-PLUGGED-IN"
        self.assertIsNone(V.phone_serial(), "指定的那支沒接上，不能拿別支頂替")

    def test_cannot_tell_which_one(self):
        self.config.write_text('{"serial": "MI', encoding="utf-8")          # 設定檔寫到一半，之前也沒讀到過
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertIsNone(V.phone_serial())


class RealProcessTest(unittest.TestCase):
    """真的開別的程序。"""
    def setUp(self):
        t = tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup)
        self.dir = Path(t.name)

    def fake_whisper(self, code):
        for name, value in (("WHISPER_PY", sys.executable), ("TRANSCRIBE", code)):
            p = mock.patch.object(V, name, value); p.start(); self.addCleanup(p.stop)
        return V.transcribe(self.dir / "a.m4a")

    def test_transcribe_reads_utf8_from_the_child(self):
        code = "import sys, json; sys.stdout.buffer.write(json.dumps({'text': ' 測試，許蓋功 ', 'dur': 2.5}, ensure_ascii=False).encode('utf-8'))"
        self.assertEqual(self.fake_whisper(code), ("測試，許蓋功", 2.5))

    def test_a_failure_is_an_error_not_a_sentence(self):
        for code, reason in (("raise SystemExit('CUDA out of memory')", "CUDA out of memory"),
                             ("print('{\"text\": \"  \", \"dur\": 1}')", "一個字都沒聽出來"),
                             ("pass", "沒有說原因")):
            with self.subTest(reason=reason), self.assertRaisesRegex(V.TranscribeFailed, reason):
                self.fake_whisper(code)

    @unittest.skipUnless(os.name == "nt", "「只准一支在撈」的鎖是 Windows 的")
    def test_two_started_together_transcribe_only_once(self):
        """兩支同時起跑、轉一段要兩秒：只准有一支在轉，另一支說一聲就退下。用真的鎖，名字換成這支測試自己的。"""
        code = f"""
import sys, time, importlib, pathlib
sys.path.insert(0, {str(HERE)!r})
V = importlib.import_module("語音筆記撈回來"); lock = importlib.import_module("照鏡子")
d = pathlib.Path({str(self.dir)!r}); phone = d / "phone.m4a"
lock.__file__ = str(d / "照鏡子.py")          # 它退下時會在自己旁邊寫一行紀錄，改寫到暫存資料夾
V.LOCK = {f"語音筆記測試-{os.getpid()}"!r}; V.OUT_TEXT, V.OUT_AUDIO = d, d / "audio"; V.CORRECTIONS = d / "no.json"
V.list_http_recordings = lambda: [{{"name": {NAME!r}, "path": {NAME!r}, "size": 50, "mtime": 1767323100, "on_http": True}}] if phone.exists() else []
V.http_download = lambda n, local: bool(local.write_bytes(phone.read_bytes()))
V.http_delete = lambda n: phone.unlink() is None
V.whisper_ready = lambda: True
def slow(local):
    with (d / "heard.txt").open("a") as f: f.write("1")
    time.sleep(2)
    return "只有一次", 5.0
V.transcribe = slow
sys.argv = ["x"]; print("ready", flush=True); sys.stdin.readline(); V.start()
"""
        (self.dir / "phone.m4a").write_bytes(b"x" * 50)
        ps = [subprocess.Popen([sys.executable, "-X", "utf8", "-B", "-c", code], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                               text=True, encoding="utf-8") for _ in range(2)]
        for p in ps:
            self.assertEqual(p.stdout.readline().strip(), "ready")
        for p in ps:                       # 都準備好了才一起放
            p.stdin.write("\n"); p.stdin.flush()
        said = [p.communicate(timeout=60)[0] for p in ps]
        self.assertEqual((self.dir / "heard.txt").read_text(), "1")
        self.assertEqual(sum("已經有一支在撈" in s for s in said), 1, said)
        rows = (self.dir / DAY).read_text(encoding="utf-8").splitlines()
        self.assertEqual([json.loads(r)["text"] for r in rows], ["只有一次"])


if __name__ == "__main__":
    unittest.main(verbosity=1)
