# -*- coding: utf-8 -*-
"""隱私檢查工具：真的要抓得到，範例寫法不要亂叫，結果裡不能把祕密印出來。

這種工具有兩種壞法，兩種都等於沒有。放過真的，是白檢查；動不動報幾百條，就不會有人看。
下面的「祕密」都是編的，而且拆開來寫、跑的時候才接起來：整串寫在這裡的話，這支自己就會被抓。
跑：python -X utf8 test_privacy_check.py"""
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import privacy_check as pc

REAL = {      # 長得跟真的一樣 → 一定要抓到
    "LOCAL_PATH": ["C:/" + "Users/amy/app.apk", "D:\\" + "Users\\amy.lin\\x", "/c/" + "Users/amy/x", "/home/" + "amy/x", "/mnt/c/" + "Users/amy/x", '"' + "/Users/" + 'amy/Library"'],
    "PRIVATE_IP": ["192.168." + "1.37", "http://10." + "20.30.40:8788/said", "172.20." + "3.4"],
    "DEVICE_ID": ["R9ZZ" + "10ABCDE", "RZZ9" + "123456W", "adb-RZZ9" + "123456W-aBc9Xy"],
    "DEVICE_MAC": ["3C:5A" + ":B4:01:02:03", "3c-5a" + "-b4-01-02-03"],
    "BRIDGE_TOKEN": ["token=" + "9f3a1c5e" * 3 + "07d2b6c4"],
    "KEY": ["sk-" + "ant-" + "a1B2c3D4" * 5, "AIza" + "Sy12345" * 5, "ghp_" + "a1B2c3D4e5" * 4, "-----BEGIN RSA " + "PRIVATE KEY-----"],
    "ENDPOINT": ["https://mailbox-1234567890" + ".us-central1.run.app/say"],
    "EMAIL": ["amy.lin" + "@gmail.com"],
    "LOCATION": ['"緯度": 25.0' + "3396", "longitude=121.5" + "644"],
}
PRETEND = [   # 一看就知道要換掉的，或只是剛好長得像 → 不要叫
    "C:/Users/you/app.apk", "C:\\Users\\<you>\\x", "C:\\Users\\你\\.claude", "電腦上的 `/c/Users/…` 也不會轉", "C:/Users/%USERNAME%/x", "$env:USERPROFILE",
    "watch-app/mobile/src/main/assets/home/index.html", "file:///android_asset/home/index.html", "~" + "/home/" + "x",
    "192.168.x.x", "192.168.0.X:8788", '{"家": ["192.168.0."]}', "192.0.2.7", "127.0.0.1:18788", "版本 10.0.26300.1",
    "HardAct.RECONNECT", "GradientDrawable.RECTANGLE", "adb-XXXXXXXXXXX-xxxxxx (2)._adb-tls-connect._tcp", "adb-tls-pairing", "RUN_TESTS_2026",
    "XX:XX:XX:XX:XX:XX", "00:00:00:00:00:00", "AA:BB:CC:DD:EE:FF", "0000180d-0000-1000-8000-00805f9b34fb", "2026-01-05T10:20:30",
    "0" * 32, "sk-ant-" + "x" * 40, "https://chores-mailbox-xxxx.run.app", "https://….run.app",
    "someone@example.com", "@users.noreply.github.com", '"緯度": 0.0', "latitude=0.0", "lat = 緯度",
]


def exif(gps: bool) -> bytes:
    """照片裡記拍攝資料的那一段，編的。gps=True 時，裡面指到一區記著位置的資料。"""
    entries = [struct.pack("<HHII", 0x0112, 3, 1, 1)] + ([struct.pack("<HHII", 0x8825, 4, 1, 8 + 2 + 24 + 4)] if gps else [])
    ifd = struct.pack("<H", len(entries)) + b"".join(entries) + struct.pack("<I", 0)
    return b"II*\0" + struct.pack("<I", 8) + ifd + (struct.pack("<H", 1) + struct.pack("<HHII", 1, 2, 2, 0x4E) + struct.pack("<I", 0) if gps else b"")


class PrivacyCheckTest(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)

    def put(self, name, content):
        p = self.root / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))
        return p

    def codes(self, *terms):
        return sorted((f["code"], f["where"]) for f in pc.inspect(self.root, terms)["findings"])

    def test_things_that_look_real_are_found(self):
        expected = []
        for code, samples in REAL.items():
            for i, text in enumerate(samples):
                self.put(f"{code}-{i}.md", f"第一行\n前面 {text} 後面\n")
                expected.append((code, f"{code}-{i}.md:2"))
        self.assertEqual(self.codes(), sorted(expected))

    def test_examples_are_left_alone(self):
        self.put("a.md", "\n".join(PRETEND))
        lines = [PRETEND[int(w.rsplit(":", 1)[1]) - 1] for _, w in self.codes()]
        self.assertEqual(lines, [])

    def test_an_example_does_not_hide_a_real_one_on_the_same_line(self):
        self.put("a.md", "把 192.168.x.x 換成 " + "192.168." + "1.37\n")
        self.assertEqual(self.codes(), [("PRIVATE_IP", "a.md:1")])

    def test_the_secret_itself_is_never_printed(self):
        """這份結果常常會被貼給別人看、貼給 AI 看。"""
        secret = REAL["KEY"][0]
        self.put("a.md", secret)
        for extra in ([], ["--json"]):
            r = subprocess.run([sys.executable, str(HERE / "privacy_check.py"), str(self.root), *extra], capture_output=True)
            said = (r.stdout + r.stderr).decode("utf-8")
            self.assertEqual(r.returncode, 1, said)
            self.assertIn("a.md:1", said)
            self.assertNotIn(secret[:12], said)
        (self.root / "a.md").unlink()
        self.assertEqual(subprocess.run([sys.executable, str(HERE / "privacy_check.py"), str(self.root)], capture_output=True).returncode, 0)

    def test_a_whole_private_folder_is_one_line(self):
        for i in range(30):
            self.put(f"生理資料/手錶橋接/{i}.txt", "x")
        self.put("bridge/__pycache__/a.pyc", b"\0")
        self.assertEqual(self.codes(), [("PRIVATE_FOLDER", "生理資料/（30 個檔）"), ("TOOL_FOLDER", "__pycache__/（1 個檔）")])

    def test_files_that_should_not_leave(self):
        for name in ("notes/2026-01-05.jsonl", "app.apk", "config/brain.local.json", "生.bak-1", ".env"):
            self.put(name, "x")
        self.put("bridge/fixtures/two-synthetic.json", "{}")
        self.put("config/brain.example.json", "{}")
        self.assertEqual({c for c, _ in self.codes()}, {"PRIVATE_FILE"})
        self.assertEqual(len(self.codes()), 5)

    def test_pictures_are_counted_for_you_to_look_at_not_reported(self):
        self.put("a.png", b"\x89PNG\r\n\x1a\n" + b"\xff" * 50)
        self.put("b.mp4", b"\0\0\0\x18ftypmp42" + b"\xff" * 50)
        result = pc.inspect(self.root)
        self.assertEqual((result["high"], result["look_yourself"]), (0, {"圖片和影片": 2}))

    def test_a_photo_that_remembers_where_it_was_taken(self):
        gps, plain = exif(True), exif(False)
        size = lambda b: struct.pack("<I", len(b))
        self.put("where.jpg", b"\xff\xd8\xff\xe1\0\0Exif\0\0" + gps)
        self.put("where.png", b"\x89PNG\r\n\x1a\n" + b"\0" * 8 + b"eXIf" + gps)
        self.put("where.webp", b"RIFF\0\0\0\0WEBPVP8X" + b"\0" * 14 + b"EXIF" + size(gps) + gps)
        self.put("where.mp4", b"\0\0\0\x18ftypmp42" + b"\0" * 20 + b"\xa9xyz\0\x12\x15\xc7+25.0000+121.0000/")
        self.put("fine.jpg", b"\xff\xd8\xff\xe1\0\0Exif\0\0" + plain)
        self.put("fine.webp", b"RIFF\0\0\0\0WEBPVP8 " + b"\0" * 40)
        self.assertEqual(self.codes(), [("PHOTO_LOCATION", f"where.{x}") for x in ("jpg", "mp4", "png", "webp")])

    def test_a_file_it_cannot_read_is_said_not_skipped(self):
        self.put("strange.bin", b"\x00\x01\x02\xff\xfe" * 20)
        self.put("big5.txt", "中文".encode("cp950"))
        self.assertEqual([c for c, _ in self.codes()], ["UNREADABLE", "UNREADABLE"])
        self.assertEqual(pc.inspect(self.root)["files"], 2)

    def test_your_own_words(self):
        self.put("小美的筆記.md", "今天去了好喝咖啡店\n")
        self.assertEqual(self.codes("小美", "咖啡店"), [("FORBIDDEN_TERM", "小美的筆記.md"), ("FORBIDDEN_TERM", "小美的筆記.md:1")])

    @unittest.skipUnless(shutil.which("git"), "這台沒有 git")
    def test_in_a_repository_only_what_would_leave_is_checked(self):
        """自己的設定檔一定有真的位址，.gitignore 已經擋掉了，不用每次都叫。忘了擋的才要叫。"""
        subprocess.run(["git", "init", "-q"], cwd=self.root, check=True, capture_output=True)
        real = "192.168." + "1.37"
        self.put(".gitignore", "mine.txt\n__pycache__/\n")
        self.put("mine.txt", real)
        self.put("__pycache__/a.pyc", b"\0")
        self.put("忘了擋.txt", real)
        self.assertEqual(self.codes(), [("PRIVATE_IP", "忘了擋.txt:1")])

    def test_this_repository(self):
        """現在公開的這一份要是乾淨的。只看已經加進 git 的檔，自己放在旁邊的東西不算。"""
        root = HERE.parent
        r = subprocess.run(["git", "-c", "core.quotepath=false", "ls-files", "-z"], cwd=root, capture_output=True) if shutil.which("git") else None
        if r is None or r.returncode:
            self.skipTest("這裡不是 git 倉庫，分不出哪些是自己放進來的")
        tracked = set(r.stdout.decode("utf-8").split("\0"))
        bad = [f for f in pc.inspect(root)["findings"] if f["where"].rsplit(":", 1)[0] in tracked or f["where"] in tracked]
        self.assertEqual(bad, [])


if __name__ == "__main__":
    unittest.main()
