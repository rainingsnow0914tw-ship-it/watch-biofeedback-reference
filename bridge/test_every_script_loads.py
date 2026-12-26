"""bridge 裡的每一支都要能載入。

別支的函式改了名字，用到它的那支要等到真的有人去跑，才會在第一行就炸掉。
真的發生過：手錶一亮就收.py 要的函式早就改名了，它一啟動就停，而沒有任何測試是紅的。
"""
import contextlib
import importlib
import io
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
EXTRA = {"anthropic", "bleak", "keyring", "numpy", "sklearn", "websockets"}      # 要另外裝的套件，沒裝就跳過那一支


class EveryScriptLoadsTest(unittest.TestCase):
    def test_every_script_can_be_imported(self):
        names = sorted(f.stem for f in HERE.glob("*.py") if not f.stem.startswith("test_"))
        self.assertGreater(len(names), 30)
        for name in names:
            with self.subTest(script=name), contextlib.redirect_stdout(io.StringIO()):
                try:
                    importlib.import_module(name)
                except ModuleNotFoundError as e:
                    if (e.name or "").split(".")[0] not in EXTRA:
                        raise


if __name__ == "__main__":
    unittest.main()
