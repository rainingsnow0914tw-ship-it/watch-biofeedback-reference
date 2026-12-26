# -*- coding: utf-8 -*-
"""atomic_swap 的測試：真的開別的程序來讀、來搶、來被砍，全部在暫存資料夾裡。
跑：python -X utf8 test_atomic_swap.py（約 8 秒）"""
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

WINDOWS = os.name == "nt"
PAD = "x" * 4000          # 讓檔案有一點份量，寫到一半的那一下才看得出來


def body(n) -> str:
    return json.dumps({"n": n, "pad": PAD, "end": n})


# ── 被另外開起來的程序做的事 ───────────────────────────────────────────
def child_reader(path: str, stop_file: str) -> None:
    """一直讀到有人放下 stop_file。回報：讀到幾次整份、幾次半份、幾次被擋。"""
    seen = {"whole": 0, "half": 0, "blocked": 0}
    print("ready", flush=True)
    while not os.path.exists(stop_file):
        try:
            d = json.loads(Path(path).read_text(encoding="utf-8"))
            seen["whole" if d["n"] == d["end"] else "half"] += 1
        except OSError:
            seen["blocked"] += 1          # Windows：正在換檔的那一瞬間打不開，不算讀到壞的
        except ValueError:
            seen["half"] += 1
        time.sleep(0.02)
    print(json.dumps(seen))


def child_writer(path: str, who: str, times: str) -> None:
    """兩條執行緒各存幾次，每次都是一份完整的內容。"""
    lost = []

    def work(name):
        for i in range(int(times)):
            try:
                atomic_swap.write_text(path, body(f"{name}-{i}"))
            except PermissionError:       # 撐了八次還是被擋：這裡不算壞，壞的是混在一起
                pass
            except Exception as e:
                lost.append(type(e).__name__)
            time.sleep(0.01)
    ts = [threading.Thread(target=work, args=(f"{who}{k}",)) for k in range(2)]
    [t.start() for t in ts]; [t.join() for t in ts]
    print(json.dumps(lost))


def child_stuck(path: str) -> None:
    """暫存檔寫了一半就停住不動，等著被砍。"""
    def stuck(fd):
        print("half", flush=True)
        time.sleep(60)
    os.fsync = stuck
    atomic_swap.write_text(path, body("new"))


def spawn(name: str, *args) -> subprocess.Popen:
    return subprocess.Popen([sys.executable, "-X", "utf8", __file__, "--child", name, *map(str, args)],
                            stdout=subprocess.PIPE, text=True, encoding="utf-8")


class AtomicSwapTest(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(); self.addCleanup(t.cleanup)
        self.dir = Path(t.name)
        self.file = self.dir / "settings.json"
        self.file.write_text(body("old"), encoding="utf-8")

    def now(self):
        return json.loads(self.file.read_text(encoding="utf-8"))["n"]

    def leftovers(self):
        return [p.name for p in self.dir.iterdir() if p != self.file]

    def test_refused_a_few_times_then_saved(self):
        real, refused = os.replace, []

        def replace(a, b):
            if len(refused) < 5:
                refused.append(1)
                raise PermissionError(13, "別的程式正開著")
            real(a, b)
        with mock.patch.object(os, "replace", replace):
            atomic_swap.write_text(self.file, body("new"))
        self.assertEqual((self.now(), len(refused), self.leftovers()), ("new", 5, []))

    def test_gives_up_loudly_and_leaves_the_old_file_whole(self):
        tried = []

        def replace(a, b):
            tried.append(1)
            raise PermissionError(13, "別的程式一直開著")
        with mock.patch.object(os, "replace", replace), mock.patch.object(atomic_swap, "STEP_S", 0.001):
            with self.assertRaises(PermissionError):
                atomic_swap.write_text(self.file, body("new"))
        self.assertEqual((self.now(), len(tried), self.leftovers()), ("old", 8, []))

    def test_other_errors_are_not_retried(self):
        with mock.patch.object(os, "replace", side_effect=FileNotFoundError(2, "資料夾不見了")) as r:
            with self.assertRaises(FileNotFoundError):
                atomic_swap.write_text(self.file, body("new"))
        self.assertEqual((r.call_count, self.leftovers()), (1, []))

    @unittest.skipUnless(WINDOWS, "只有 Windows 會因為別人開著檔而拒絕換檔")
    def test_real_open_handle_blocks_then_releases(self):
        """真的有人把檔開著 0.2 秒：等他放開就存進去了。"""
        real, refused = os.replace, []

        def counted(a, b):
            try:
                real(a, b)
            except PermissionError:
                refused.append(1)
                raise
        opened = threading.Event()

        def hold():
            with open(self.file, encoding="utf-8"):
                opened.set()
                time.sleep(0.2)
        t = threading.Thread(target=hold); t.start(); opened.wait()
        with mock.patch.object(os, "replace", counted):
            atomic_swap.write_text(self.file, body("new"))
        t.join()
        self.assertGreater(len(refused), 0, "這次根本沒有被擋到，等於沒測到重試")
        self.assertEqual((self.now(), self.leftovers()), ("new", []))

    @unittest.skipUnless(WINDOWS, "只有 Windows 會因為別人開著檔而拒絕換檔")
    def test_real_open_handle_that_never_lets_go(self):
        with open(self.file, encoding="utf-8"):
            with self.assertRaises(PermissionError):
                atomic_swap.write_text(self.file, body("new"))
        self.assertEqual((self.now(), self.leftovers()), ("old", []))

    def test_readers_in_other_processes_never_see_half_a_file(self):
        stop, wrote = self.dir / "stop", 0
        readers = [spawn("reader", self.file, stop) for _ in range(2)]
        try:
            for p in readers:                    # 等它們真的開始讀才寫，不然只是自己寫給自己看
                self.assertEqual(p.stdout.readline().strip(), "ready")
            start = time.time()
            while time.time() < start + 2.5 or (wrote <= 20 and time.time() < start + 30):
                try:
                    atomic_swap.write_text(self.file, body(wrote))
                    wrote += 1
                except PermissionError:          # 電腦很忙時，讀的人開著檔被晾在那裡，撐了八次還是換不過去。
                    pass                         # 照說好的丟例外，不算壞；這裡要看的是：讀的人有沒有讀到半個檔
        finally:
            stop.write_text("", encoding="utf-8")
            reports = [json.loads(p.communicate(timeout=30)[0]) for p in readers]
        stop.unlink()
        for r in reports:
            self.assertGreater(r["whole"], 20, f"讀的人沒讀到幾次，等於沒測到：{r}")
            self.assertEqual(r["half"], 0, r)
        self.assertGreater(wrote, 20)
        self.assertEqual((self.now(), self.leftovers()), (wrote - 1, []))

    def test_many_writers_never_mix_their_contents(self):
        """三個程序、每個兩條執行緒，同時存同一個檔。最後要是其中一份完整的，不能混在一起。"""
        writers = [spawn("writer", self.file, who, 25) for who in "ABC"]
        reports = [json.loads(p.communicate(timeout=60)[0]) for p in writers]
        self.assertEqual(reports, [[], [], []])  # 沒有人踩到別人的暫存檔
        d = json.loads(self.file.read_text(encoding="utf-8"))
        self.assertEqual(d["n"], d["end"])
        self.assertRegex(d["n"], r"^[ABC][01]-\d+$")
        self.assertEqual(self.leftovers(), [])

    def test_killed_halfway_leaves_the_old_file_whole(self):
        p = spawn("stuck", self.file)
        self.assertEqual(p.stdout.readline().strip(), "half")
        p.kill(); p.communicate(timeout=30)
        self.assertEqual(self.now(), "old")


if __name__ == "__main__":
    if sys.argv[1:2] == ["--child"]:
        {"reader": child_reader, "writer": child_writer, "stuck": child_stuck}[sys.argv[2]](*sys.argv[3:])
    else:
        unittest.main(verbosity=2)
