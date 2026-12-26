# -*- coding: utf-8 -*-
"""說明書裡的站內連結、錨點、圖片，每一個都要點得到。

改標題、搬檔、刪掉一節，連過來的地方不會報錯，只有點下去的讀者才會發現。這支替讀者先點一遍。
只看倉庫裡的檔，不連網路，對外的網址不查。
跑：python -X utf8 test_docs_links.py"""
import posixpath
import re
import tempfile
import unicodedata
import unittest
import urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKIP = {".git", ".gradle", "build", "node_modules", "__pycache__", "生理資料"}


def slug(heading: str) -> str:
    """GitHub 替標題取的錨點名：小寫、空格換成減號、標點和表情符號拿掉，中文留著。"""
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", re.sub(r"<[^>]+>", "", heading)).replace("`", "").replace("*", "")
    return "".join("-" if c == " " else c for c in text.strip().lower() if c in " -_" or unicodedata.category(c)[0] in "LMN")


def without_code(md: Path) -> str:
    """去掉程式碼區塊：裡面的「#」是註解不是標題，括號也不是連結。換行照舊，報錯才指得到行。"""
    return re.sub(r"^( *)```.*?^\1```", lambda m: "\n" * m[0].count("\n"), md.read_text(encoding="utf-8"), flags=re.M | re.S)


def anchors(md: Path) -> set[str]:
    text, seen = without_code(md), {}
    found = set(re.findall(r'<a (?:id|name)="([^"]+)"', text))
    for heading in re.findall(r"^#{1,6} +(.+?) *#*$", text, re.M):
        name = slug(heading)
        n = seen[name] = seen.get(name, -1) + 1
        found.add(f"{name}-{n}" if n else name)        # 同名的標題，第二個起 GitHub 會加 -1、-2
    return found


def check(root: Path) -> tuple[int, list[str]]:
    """回（看了幾個站內連結, 點不到的清單）。"""
    # 檔名拿硬碟上真正的寫法來比：GitHub 分大小寫，Windows 不分，用 exists() 或 resolve() 都會放過大小寫寫錯的
    files = {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file() and not SKIP & set(p.relative_to(root).parts)}
    folders = {parent.as_posix() for f in files for parent in Path(f).parents}
    known: dict[str, set[str]] = {}
    count, bad = 0, []
    for page in sorted(f for f in files if f.endswith(".md")):
        for i, line in enumerate(without_code(root / page).split("\n"), 1):
            for target in re.findall(r"\]\(([^)\s]+)\)", line) + re.findall(r'<img [^>]*src="([^"]+)"', line):
                if re.match(r"[a-z]+:", target):
                    continue
                count += 1
                path, _, anchor = map(urllib.parse.unquote, target.partition("#"))
                where = posixpath.normpath(posixpath.join(posixpath.dirname(page), path)) if path else page
                if where.startswith(".."):
                    bad.append(f"{page}:{i} 連到倉庫外面：{target}")
                elif where not in files and where not in folders:
                    bad.append(f"{page}:{i} 沒有這個檔：{target}")
                elif anchor and where.endswith(".md"):
                    if where not in known:
                        known[where] = anchors(root / where)
                    if anchor not in known[where]:
                        bad.append(f"{page}:{i} 沒有這一節：{target}")
    return count, bad


class DocsLinksTest(unittest.TestCase):
    def test_every_link_in_the_docs_can_be_clicked(self):
        count, bad = check(ROOT)
        self.assertEqual(bad, [], "\n" + "\n".join(bad))
        self.assertGreater(count, 100, "幾乎沒有找到連結，多半是找法壞了，不是說明書都沒有連結")

    def test_it_notices_every_kind_of_broken_link(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "docs").mkdir()
            (root / "docs" / "Guide.md").write_text(
                '# 怎麼裝：第一次\n<a id="key"></a>\n## 一樣的標題\n## 一樣的標題\n## `run` 和 **粗體**\n```\n# 這是註解\n```\n', encoding="utf-8")
            good = ("docs/Guide.md", "docs/Guide.md#怎麼裝第一次", "docs/Guide.md#key", "docs/Guide.md#一樣的標題-1", "docs/Guide.md#run-和-粗體",
                    "docs/", "#自己這一頁", "https://example.com/nope")
            wrong = {"docs/guide.md": "沒有這個檔", "docs/Gone.md": "沒有這個檔", "docs/Guide.md#keys": "沒有這一節", "docs/Guide.md#一樣的標題-2": "沒有這一節",
                     "docs/Guide.md#這是註解": "沒有這一節", "#別頁才有": "沒有這一節", "../outside.md": "連到倉庫外面"}
            (root / "README.md").write_text("# 自己這一頁\n" + "\n".join(f"[x]({t})" for t in good), encoding="utf-8")
            self.assertEqual(check(root), (len(good) - 1, []))
            (root / "README.md").write_text("\n".join(f"[x]({t})" for t in wrong) + '\n<img src="docs/gone.png">\n```\n[x](在程式碼裡的不算.md)\n```\n', encoding="utf-8")
            count, bad = check(root)
            self.assertEqual(count, len(wrong) + 1)
            self.assertEqual(bad, [f"README.md:{i} {why}：{t}" for i, (t, why) in enumerate([*wrong.items(), ("docs/gone.png", "沒有這個檔")], 1)])


if __name__ == "__main__":
    unittest.main()
