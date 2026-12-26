# -*- coding: utf-8 -*-
"""safe_settings 的測試。例子一律用「通知開關」：預設是開，使用者關掉了，讀不到的那一下不准自己打開。
一邊寫一邊讀、很多程序同時改、改到一半被砍，都是真的開別的程序去做，全部在暫存資料夾裡。
跑：python -X utf8 test_safe_settings.py（約 15 秒）"""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import atomic_swap
import safe_settings

DEFAULT = {"notify": True}                 # 沒設定過的人：通知是開的
SAFE = {"notify": False}                   # 不確定的時候：先不要響
SAVED = {"notify": False, "token": "假鑰匙", "ip": "192.0.2.10"}   # 使用者關掉了，同一個檔裡還有鑰匙
ENOUGH = {"straight": 100, "update": 3}    # 兩支搶著寫的程式，各要寫到幾次才算真的在搶


# ── 被另外開起來的程序做的事 ───────────────────────────────────────────
def child_writer(path: str, seconds: str, how: str) -> None:
    """一直改同一個檔。how=straight 像舊程式那樣直接寫在正本上（清空再填），how=update 用新的改法。通知開關從頭到尾都是關的。
    寫夠次數才停：電腦慢或正在忙的時候，幾秒鐘寫不了幾次，等於沒在搶。"""
    end, n = time.time() + float(seconds), 0
    print("ready", flush=True)
    while time.time() < end or (n < ENOUGH[how] and time.time() < end + 30):
        n += 1
        with contextlib.suppress(safe_settings.NotChanged, OSError):
            if how == "update":
                safe_settings.update(path, {"n": n})
            else:
                Path(path).write_text(json.dumps({**SAVED, "n": n, "pad": "x" * 3000}, ensure_ascii=False), encoding="utf-8")
    print(n, flush=True)


def child_adder(path: str, who: str, times: str) -> None:
    """每次加一格新的。少了任何一格，就是被別的程序蓋掉了。"""
    failed = 0
    for i in range(int(times)):
        try:
            safe_settings.update(path, {f"{who}{i}": i})
        except safe_settings.NotChanged as e:
            failed += 1
            print(e, file=sys.stderr)
    print(failed, flush=True)


def child_dies_holding_the_lock(path: str) -> None:
    def stuck(cfg):
        print("locked", flush=True)
        time.sleep(60)
    safe_settings.update(path, stuck)


def spawn(name: str, *args) -> subprocess.Popen:
    return subprocess.Popen([sys.executable, "-X", "utf8", __file__, "--child", name, *map(str, args)],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8")


def old_way(path: Path) -> dict:
    """以前到處都這樣寫：讀不到就當成沒有設定。"""
    try:
        return {**DEFAULT, **json.loads(path.read_text(encoding="utf-8"))}
    except Exception:
        return dict(DEFAULT)


class Base(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup)
        self.dir = Path(t.name)
        self.file = self.dir / "settings.json"
        self.file.write_text(json.dumps(SAVED, ensure_ascii=False), encoding="utf-8")
        self.said = io.StringIO()
        c = contextlib.redirect_stderr(self.said); c.__enter__(); self.addCleanup(c.__exit__, None, None, None)

    def read(self):
        return safe_settings.read(self.file, DEFAULT, SAFE)

    def saved(self):
        return json.loads(self.file.read_text(encoding="utf-8"))

    @contextlib.contextmanager
    def unreadable(self, times=10 ** 6, error=PermissionError(13, "別的程式正開著")):
        """接下來 times 次讀都失敗。回一個計數，看總共讀了幾次。"""
        real, count = Path.read_text, [0]

        def read_text(p, *a, **k):
            if p == self.file:
                count[0] += 1
                if count[0] <= times:
                    raise error
            return real(p, *a, **k)
        with mock.patch.object(Path, "read_text", read_text):
            yield count


class ReadTest(Base):
    def test_no_file_yet_means_default(self):
        self.file.unlink()
        self.assertEqual(self.read(), DEFAULT)
        self.assertEqual(self.said.getvalue(), "")

    def test_what_the_user_saved_wins(self):
        self.assertEqual(self.read(), SAVED)

    def test_a_short_hiccup_is_waited_out(self):
        with self.unreadable(times=3) as count:
            self.assertEqual(self.read(), SAVED)
        self.assertEqual((count[0], self.said.getvalue()), (4, ""))

    def test_still_unreadable_keeps_the_last_known_answer(self):
        self.read()
        with self.unreadable() as count:
            for _ in range(5):
                self.assertEqual(self.read(), SAVED)
            self.assertEqual(count[0], 4 + 4, "第一次等滿四次；已經知道壞著，之後每次只試一次，不讓呼叫的人一直等")
        self.assertEqual(self.said.getvalue().count("⚠"), 1, "同一次讀不到只講一次")
        self.file.write_text(json.dumps({**SAVED, "ip": "192.0.2.11"}), encoding="utf-8")
        self.assertEqual(self.read()["ip"], "192.0.2.11")

    def test_never_read_since_start_picks_the_safe_side(self):
        with self.unreadable():
            self.assertEqual(self.read(), {"notify": False})
        self.assertIn("比較安全的那一邊", self.said.getvalue())

    def test_never_read_and_nobody_said_what_is_safe(self):
        with self.unreadable(), self.assertRaises(safe_settings.Unreadable):
            safe_settings.read(self.file, DEFAULT)

    def test_file_that_vanishes_is_not_the_same_as_never_set(self):
        self.read()
        self.file.unlink()
        self.assertEqual(self.read(), SAVED)

    def test_half_a_file_and_other_broken_contents(self):
        for text in ('{"notify": false, "tok', "", "[1, 2]", "null"):
            with self.subTest(text=text):
                self.file.write_text(json.dumps(SAVED), encoding="utf-8"); self.read()
                self.file.write_text(text, encoding="utf-8")
                self.assertEqual(self.read(), SAVED)

    def test_message_points_at_the_spot_but_never_prints_the_contents(self):
        self.file.write_text('{\n  "token": "假鑰匙"\n  "notify": false\n}', encoding="utf-8")   # 少一個逗號：手改設定最常見的錯
        self.assertEqual(self.read(), {"notify": False})
        self.assertIn("第 3 行", self.said.getvalue())
        self.assertNotIn("假鑰匙", self.said.getvalue())

    def test_file_saved_by_notepad_with_a_bom(self):
        self.file.write_text(json.dumps(SAVED), encoding="utf-8-sig")
        self.assertEqual(self.read(), SAVED)

    def test_changing_the_answer_does_not_change_the_next_one(self):
        self.read()["notify"] = True
        with self.unreadable():
            self.assertIs(self.read()["notify"], False)


class UpdateTest(Base):
    def test_only_the_given_keys_change(self):
        self.assertEqual(safe_settings.update(self.file, {"ip": "192.0.2.77"}), {**SAVED, "ip": "192.0.2.77"})
        self.assertEqual(self.saved(), {**SAVED, "ip": "192.0.2.77"})
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), ["settings.json", "settings.json.lock"])

    def test_a_function_can_remove_a_key(self):
        safe_settings.update(self.file, lambda cfg: cfg.pop("ip"))
        self.assertEqual(self.saved(), {"notify": False, "token": "假鑰匙"})

    def test_first_setting_creates_the_file(self):
        new = self.dir / "還沒有的資料夾" / "a.json"
        safe_settings.update(new, {"ip": "192.0.2.5"})
        self.assertEqual(json.loads(new.read_text(encoding="utf-8")), {"ip": "192.0.2.5"})

    def test_unreadable_means_not_one_byte_is_written(self):
        for text in ('{"notify": false, "token": "假鑰', "", '["不是一份設定"]'):
            with self.subTest(text=text):
                self.file.write_bytes(text.encode("utf-8"))
                with self.assertRaises(safe_settings.NotChanged):
                    safe_settings.update(self.file, {"ip": "192.0.2.77"})
                self.assertEqual(self.file.read_bytes(), text.encode("utf-8"))

    def test_file_that_vanished_is_not_recreated_from_nothing(self):
        self.read()
        self.file.unlink()
        with self.assertRaises(safe_settings.NotChanged):
            safe_settings.update(self.file, {"ip": "192.0.2.77"})
        self.assertFalse(self.file.exists())

    @unittest.skipUnless(os.name == "nt", "獨佔開檔是 Windows 的做法")
    def test_file_really_locked_by_another_program(self):
        """真的用 Windows 的獨佔方式把檔開著（有些防毒和備份就是這樣），不是假裝丟例外。"""
        import ctypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateFileW.restype = ctypes.c_void_p
        before = self.file.read_bytes()
        handle = k32.CreateFileW(str(self.file), 0x80000000, 0, None, 3, 0, None)      # 只讀、不准別人開
        self.assertNotEqual(handle, ctypes.c_void_p(-1).value)
        try:
            self.assertEqual(self.read(), {"notify": False})
            with self.assertRaises(safe_settings.NotChanged):
                safe_settings.update(self.file, {"notify": True})
        finally:
            k32.CloseHandle(ctypes.c_void_p(handle))
        self.assertEqual(self.file.read_bytes(), before)
        safe_settings.update(self.file, {"notify": True})                              # 放開之後就改得成
        self.assertEqual(self.saved(), {**SAVED, "notify": True})

    def test_disk_refuses_the_new_file(self):
        before = self.file.read_bytes()
        with mock.patch.object(atomic_swap, "swap", side_effect=PermissionError(13, "別的程式正開著")):
            with self.assertRaises(safe_settings.NotChanged):
                safe_settings.update(self.file, {"notify": True})
        self.assertEqual(self.file.read_bytes(), before)
        with self.unreadable():                           # 沒存成就不能記成「改好了」：之後剛好讀不到，要照原本的
            self.assertIs(self.read()["notify"], False)

    def test_just_saved_counts_as_last_known(self):
        self.read()
        safe_settings.update(self.file, {"notify": True})
        with self.unreadable():
            self.assertIs(self.read()["notify"], True)

    def test_same_contents_are_not_written_again(self):
        with mock.patch.object(atomic_swap, "write_text") as w:
            safe_settings.update(self.file, {"notify": False})
        w.assert_not_called()


class RealRaceTest(Base):
    """真的開別的程序去搶。"""
    @contextlib.contextmanager
    def two_writers(self, seconds):
        """兩支別的程式同時在寫。離開時確認它們真的寫了，不然等於沒在搶。"""
        writers = [spawn("writer", self.file, seconds, how) for how in ENOUGH]
        try:
            for w in writers:
                self.assertEqual(w.stdout.readline().strip(), "ready")
            yield lambda: any(w.poll() is None for w in writers)
        finally:
            wrote = [int(w.communicate(timeout=60)[0]) for w in writers]
        for n, enough in zip(wrote, ENOUGH.values()):
            self.assertGreaterEqual(n, enough)

    def test_reading_while_someone_keeps_writing(self):
        self.read()
        total = old_wrong = new_wrong = 0
        with self.two_writers(3) as busy:
            while busy():
                total += 1
                old_wrong += old_way(self.file)["notify"] is not False
                cfg = self.read()
                new_wrong += cfg["notify"] is not False or cfg.get("token") != "假鑰匙"
        print(f"\n    讀了 {total} 次：舊寫法 {old_wrong} 次變回「通知開」，新寫法 {new_wrong} 次", file=sys.__stderr__)
        self.assertGreater(old_wrong, 0, "舊寫法一次都沒錯，代表這次沒有真的撞上，不算測到")
        self.assertEqual(new_wrong, 0)

    def test_starting_up_while_someone_keeps_writing(self):
        """程式剛啟動、一次都還沒讀過，就撞上別人在寫：也不准變回「通知開」。"""
        answers = []
        with self.two_writers(2) as busy:
            while busy():
                for memory in (safe_settings._last_good, safe_settings._down, safe_settings._absent):
                    memory.clear()                        # 每次都當成剛啟動
                answers.append(self.read()["notify"])
        self.assertGreater(len(answers), 10)
        self.assertNotIn(True, answers)

    def test_many_programs_changing_different_keys_lose_nothing(self):
        people = [spawn("adder", self.file, who, 25) for who in ("a", "b", "c", "d")]
        mine = [threading.Thread(target=lambda w=w: [safe_settings.update(self.file, {f"{w}{i}": i}) for i in range(10)])
                for w in ("x", "y")]
        [t.start() for t in mine]; [t.join() for t in mine]
        for p in people:
            out, err = p.communicate(timeout=60)
            self.assertEqual(out.strip(), "0", err)
        want = {**SAVED, **{f"{w}{i}": i for w in "abcd" for i in range(25)}, **{f"{w}{i}": i for w in "xy" for i in range(10)}}
        self.assertEqual(self.saved(), want)

    def test_killed_while_holding_the_lock_does_not_block_others(self):
        p = spawn("dies", self.file)
        self.assertEqual(p.stdout.readline().strip(), "locked")
        with mock.patch.object(safe_settings, "QUEUE_S", 0.3), self.assertRaises(safe_settings.NotChanged):
            safe_settings.update(self.file, {"ip": "192.0.2.77"})        # 他還活著、還佔著：排不到就老實說沒改成
        self.assertEqual(self.saved(), SAVED)
        p.kill(); p.communicate(timeout=30)
        safe_settings.update(self.file, {"ip": "192.0.2.77"})            # 他被砍了：鎖自己放開
        self.assertEqual(self.saved(), {**SAVED, "ip": "192.0.2.77"})


if __name__ == "__main__":
    if sys.argv[1:2] == ["--child"]:
        {"writer": child_writer, "adder": child_adder, "dies": child_dies_holding_the_lock}[sys.argv[2]](*sys.argv[3:])
    else:
        unittest.main(verbosity=1)
