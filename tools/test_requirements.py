# -*- coding: utf-8 -*-
"""寫給別人照著準備的兩張單子（requirements.txt、config/environment.example），要跟程式真的在用的對得上。

清單是人寫的，程式一直在改。多用了一個套件卻忘了寫，作者的電腦上永遠是好的（他早就裝了），只有別人一裝就壞。
反過來，單子上留著一格早就沒有人讀的，別人會花半天去找那一格該填什麼。
跑：python -X utf8 test_requirements.py"""
import ast
import re
import subprocess
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
import run_tests

IMPORT_NAME = {"scikit-learn": "sklearn", "faster-whisper": "faster_whisper"}      # pip 的名字跟 import 的名字不一樣的


def listed(file: Path, also_commented: bool = False) -> set[str]:
    """清單裡的套件，換成 import 的名字。also_commented：連「要的話自己把 # 拿掉」那種也算。"""
    names = re.findall(r"^(?:# )?([a-z][\w-]*)(?=>=)" if also_commented else r"^([a-z][\w-]*)(?=>=)", file.read_text(encoding="utf-8"), re.M)
    return {IMPORT_NAME.get(n, n) for n in names}


def used(*folders: str) -> dict[str, set[str]]:
    """真的有 import 的外部套件 → 哪幾支在用。程式字串裡的（另外開一個 Python 去跑的那段）也看。"""
    files = [p for f in folders for p in sorted((ROOT / f).rglob("*.py")) if not p.name.startswith("test_")]
    own = {p.stem for f in ("bridge", "tools", "chores-helper") for p in (ROOT / f).rglob("*.py")}
    found: dict[str, set[str]] = {}

    def look(source: str, name: str) -> None:
        for node in ast.walk(ast.parse(source)):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module] if isinstance(node, ast.ImportFrom) and not node.level else []
            for top in {n.split(".")[0] for n in names if n}:
                if top not in sys.stdlib_module_names and top not in own:
                    found.setdefault(top, set()).add(name)
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and re.search(r"^(?:from \w+ )?import \w+", node.value, re.M) and "\n" in node.value:
                try:
                    look(node.value, name)
                except (SyntaxError, ValueError):
                    pass          # 是說明文字，不是程式
    for f in files:
        look(f.read_text(encoding="utf-8-sig"), f.name)
    return found


class RequirementsTest(unittest.TestCase):
    def test_everything_imported_is_listed(self):
        need, have = used("bridge", "tools"), listed(ROOT / "requirements.txt", also_commented=True)
        self.assertGreater(len(need), 5)
        self.assertEqual({k: v for k, v in need.items() if k not in have}, {}, "用到了卻沒寫進 requirements.txt")
        self.assertEqual(have - set(need), set(), "清單上有、已經沒有人在用")

    def test_chores_helper_has_its_own_list(self):
        have = listed(ROOT / "chores-helper/server/requirements.txt")
        self.assertEqual({k for k in used("chores-helper") if k not in have}, set())

    def test_the_test_runner_knows_them_too(self):
        """它不認得的套件少了，會說成「測試沒過」，而不是「少了什麼」。"""
        self.assertEqual({k for k in used("bridge", "tools", "chores-helper") if k not in run_tests.PACKAGES} - {"faster_whisper"}, set())

    def test_without_the_package_it_says_what_to_install(self):
        """假裝沒裝，真的去跑那一支。只丟一句 No module named 'sklearn' 的話，照著裝會裝不到：pip 上不叫這個名字。"""
        for script, module, pip in (("ble_probe.py", "bleak", "bleak"), ("heartrate.py", "bleak", "bleak"), ("notify_bridge.py", "websockets", "websockets"),
                                    ("care.py", "websockets", "websockets"), ("動作學習.py", "numpy", "numpy")):
            with self.subTest(script=script):
                code = "import runpy, sys; sys.modules[sys.argv[2]] = None; sys.path.insert(0, sys.argv[1]); sys.argv = [sys.argv[3]]; runpy.run_path(sys.argv[0], run_name='__main__')"
                r = subprocess.run([sys.executable, "-X", "utf8", "-B", "-c", code, str(ROOT / "bridge"), module, str(ROOT / "bridge" / script)], capture_output=True, timeout=60)
                self.assertNotEqual(r.returncode, 0)
                self.assertIn(f"python -m pip install {pip}", r.stderr.decode("utf-8").strip().splitlines()[-1])


class EnvironmentExampleTest(unittest.TestCase):
    NOT_LISTED = {"OPENAI_API_KEY": "是金鑰，不該跟其他設定一起存成檔案，只在 docs/BUILD.md 講", "LOCALAPPDATA": "Windows 自己設的"}

    def test_the_example_lists_what_the_programs_read(self):
        example = {line.split("=")[0]: line.split("=", 1)[1] for line in (ROOT / "config/environment.example").read_text(encoding="utf-8").splitlines() if "=" in line and line[0] != "#"}
        self.assertEqual({k: v for k, v in example.items() if v}, {}, "範例裡不要先填值：照抄的人會拿到一個不是他的位置")
        python = "\n".join(p.read_text(encoding="utf-8-sig") for p in (ROOT / "bridge").glob("*.py") if not p.name.startswith("test_"))
        shell = "\n".join(p.read_text(encoding="utf-8") for p in (ROOT / "bridge").glob("*.sh"))
        read = set(re.findall(r"""environ(?:\.get\(|\[)["']([A-Z_]+)""", python))
        self.assertGreater(len(read), 5)
        self.assertEqual(read - set(example) - set(self.NOT_LISTED), set(), "程式在讀，單子上沒寫")
        self.assertEqual({k for k in example if k not in read and not re.search(rf"\$\{{?{k}\b", shell)}, set(), "單子上有，已經沒有人在讀")
        guide = (ROOT / "docs/BUILD.md").read_text(encoding="utf-8")
        self.assertEqual({k for k in {*example, "OPENAI_API_KEY"} if f"`{k}`" not in guide}, set(), "docs/BUILD.md 的表少了")


if __name__ == "__main__":
    unittest.main()
