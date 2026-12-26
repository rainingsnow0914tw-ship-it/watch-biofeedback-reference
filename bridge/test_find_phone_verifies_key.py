"""找手機要驗鑰匙：同一個網路上另一支也裝了橋接 App 的手機（鑰匙不同）不能被當成自己的。
用本機起兩個假的 8788：一個認我們的鑰匙、一個不認。不連真的手機。跑：python -X utf8 test_find_phone_verifies_key.py"""
import json, sys, threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import call_phone as C
import watch_puller as W

OURS = "our-test-key"
ok = fail = 0
def check(name, cond):
    global ok, fail
    ok, fail = ok + bool(cond), fail + (not cond)
    print("PASS" if cond else "FAIL", name)

def serve(accept):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a): pass
        def do_GET(self):
            good = self.headers.get("Authorization") == f"Bearer {accept}"
            body = json.dumps({"lines": []} if good else {"error": "token"}).encode()
            self.send_response(200 if good else 401); self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
    s = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    return s

mine, other = serve(OURS), serve("someone-elses-key")
W._token = lambda: OURS
try:
    C.PORT = W.PORT = mine.server_port
    check("call_phone：自己的手機 → 沒有被拒絕", C._rejects_us("127.0.0.1", OURS) is False)
    check("watch_puller：自己的手機 → 算我們的", W._ours("127.0.0.1") is True)
    C.PORT = W.PORT = other.server_port
    check("call_phone：別人的手機（鑰匙不同）→ 明確被拒絕", C._rejects_us("127.0.0.1", OURS) is True)
    check("watch_puller：別人的手機 → 不算我們的（以前只看連接埠會認錯）", W._ours("127.0.0.1") is False)
    check("watch_puller：連接埠是開的（舊檢查會放行）", W._alive("127.0.0.1") is True)
    check("watch_puller：有人應門但不認鑰匙 → 記下來，找不到手機時才講得出原因", W._rejected == {"127.0.0.1"})
    said = W._why_not_found()
    check("watch_puller：說的是「不認這把鑰匙」，不是「沒人應」", "不認這把鑰匙" in said and "沒人應" not in said)
    check("watch_puller：鑰匙字數不對也講出來", f"只有 {len(OURS)} 個字" in said)
    other.shutdown(); other.server_close()
    check("call_phone：沒人應門 → 不算被拒絕（手機出門或 Wi-Fi 晃，不是認錯門）", C._rejects_us("127.0.0.1", OURS) is False)
    check("watch_puller：沒人應門 → 不算我們的", W._ours("127.0.0.1", 0.5) is False)
finally:
    mine.shutdown()
print(f"{ok} PASS / {fail} FAIL")
sys.exit(1 if fail else 0)
