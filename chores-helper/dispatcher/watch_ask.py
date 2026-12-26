#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""
⌚ Claude Code 問你的事，丟到錶上 —— 給 Claude Code 的 hook 用（PermissionRequest、PreToolUse、Stop）。

他人不在電腦前，Claude 想要執行指令、改檔、或出選擇題 → 錶震、跳卡片、唸出來：
    「Claude 想要執行 npm install，可以嗎？」 ✅ 可以／🙅 不行（也可以 🎤 講）→ 答案回到 Claude Code。

規矩（寫在程式裡）：
    · **人在電腦前就不打擾**：鍵盤／滑鼠 ask_when_idle_min 分鐘內動過（預設 3）→ 這支什麼都不回，Claude Code 照平常在螢幕上問你。
    · 錶上按「可以」只放行**那一次**。
    · 等 ask_wait_s 秒（預設 110）沒回 → 權限一律回「不行」，並告訴 Claude「他沒在錶上回答，不要自己做，等他回電腦問他」。
      選擇題沒回 → 什麼都不回，照平常在螢幕上等。
    · 信箱連不上 → 什麼都不回（照平常）。

照官方文件（https://code.claude.com/docs/en/hooks.md）：
    PermissionRequest 回 {"hookSpecificOutput": {"hookEventName": "PermissionRequest", "decision": {"behavior": "allow"|"deny", ...}}}
    選擇題（AskUserQuestion）要代答：回 allow＋updatedInput 裡放 answers（題目 → 選的選項）。
    Stop 有 last_assistant_message：他不在時，把 Claude 最後一句唸到錶上（選配）。

設定（貼進 ~/.claude/settings.json 的 "hooks"，路徑換成你的；README 有完整一段）：
    "PermissionRequest": [{"matcher": "*", "hooks": [{"type": "command", "command": "python C:/…/dispatcher/watch_ask.py", "timeout": 130}]}]
自我測試（不用 Claude Code）：python watch_ask.py --selftest
"""
from __future__ import annotations
import argparse, json, secrets, sys, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import chores as C

ASK_DEFAULTS = {"ask_when_idle_min": 3, "ask_wait_s": 110, "ask_on_stop": True}
YES = ("✅", "可以", "好", "ok", "OK", "Ok", "yes", "Yes", "行", "對", "沒問題", "繼續")


def acfg() -> dict:
    return {**ASK_DEFAULTS, **C.cfg()}


def idle_seconds() -> float:
    """鍵盤滑鼠多久沒動（Windows）。別的系統拿不到 → 當作人不在（一律丟到錶）。"""
    try:
        import ctypes
        class LASTINPUTINFO(ctypes.Structure):
            _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]
        li = LASTINPUTINFO(); li.cbSize = ctypes.sizeof(li)
        if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(li)):
            return 1e9
        return (ctypes.windll.kernel32.GetTickCount() - li.dwTime) / 1000.0
    except Exception:
        return 1e9


def away() -> bool:
    m = float(acfg()["ask_when_idle_min"])
    return m <= 0 or idle_seconds() >= m * 60


def summarize(tool: str, ti: dict) -> str:
    """把 Claude 想做的事講成一句人話（會被唸出來，不要太長）。"""
    if tool == "Bash":
        what = ti.get("description") or ti.get("command") or ""
        return f"執行：{str(what)[:80]}"
    if tool in ("Edit", "Write", "MultiEdit", "NotebookEdit"):
        return f"改檔案 {Path(str(ti.get('file_path') or ti.get('notebook_path') or '')).name}"
    if tool in ("WebFetch",):
        return f"打開網頁 {str(ti.get('url', ''))[:60]}"
    return f"用 {tool}"


def post_ask(ask_id: str, text: str, choices: list[str]) -> None:
    C._req("/talk/out", {"kind": "ask", "ask_id": ask_id, "text": text, "choices": choices,
                         "speak": not C._in_window(C._now(), acfg()["quiet"])})


def wait_answer(ask_id: str, wait_s: float) -> str | None:
    deadline = time.time() + wait_s
    while time.time() < deadline:
        w = int(max(1, min(20, deadline - time.time())))
        try:
            r = C._req(f"/talk/answers?since=0&wait={w}", timeout=w + 15)
        except Exception:
            time.sleep(2); continue
        for a in r.get("answers") or []:
            if a.get("ask_id") == ask_id:
                return a.get("answer") or ""
    return None


def is_yes(ans: str) -> bool:
    a = ans.strip()
    return any(a.startswith(y) or a == y for y in YES) and not a.startswith(("不", "🙅"))


def out(obj: dict) -> None:
    sys.stdout.write(json.dumps(obj, ensure_ascii=False))
    sys.stdout.flush()


def on_permission(d: dict) -> dict | None:
    tool, ti = d.get("tool_name") or "", d.get("tool_input") or {}
    if tool == "AskUserQuestion":
        return on_question(d, event="PermissionRequest")
    ask_id = "p" + secrets.token_hex(4)
    text = f"Claude 想要{summarize(tool, ti)}，可以嗎？"
    post_ask(ask_id, text, ["✅ 可以", "🙅 不行"])
    ans = wait_answer(ask_id, float(acfg()["ask_wait_s"]))
    if ans is None:
        decision = {"behavior": "deny", "message": "他兩分鐘沒在手錶上回答。不要自己做、也不要換別的方法繞過去；停下來，等他回到電腦，在對話裡直接問他。"}
    elif is_yes(ans):
        decision = {"behavior": "allow"}
    else:
        decision = {"behavior": "deny", "message": f"他在手錶上回答：「{ans}」。照他的意思，不要做這件事。"}
    return {"hookSpecificOutput": {"hookEventName": "PermissionRequest", "decision": decision}}


def on_question(d: dict, event: str) -> dict | None:
    ti = d.get("tool_input") or {}
    qs = ti.get("questions") or []
    if not qs:
        return None
    answers = {}
    for q in qs[:4]:
        qt = str(q.get("question") or q.get("header") or "")
        opts = [str(o.get("label") if isinstance(o, dict) else o) for o in (q.get("options") or [])][:4]
        ask_id = "q" + secrets.token_hex(4)
        post_ask(ask_id, f"Claude 問你：{qt}", opts)
        ans = wait_answer(ask_id, float(acfg()["ask_wait_s"]))
        if ans is None:
            return None            # 沒回：什麼都不給，照平常在螢幕上問
        pick = next((o for o in opts if o and (o == ans or o in ans or ans in o)), ans)
        answers[qt] = pick
    upd = {**ti, "answers": answers}
    if event == "PermissionRequest":
        return {"hookSpecificOutput": {"hookEventName": "PermissionRequest",
                                       "decision": {"behavior": "allow", "updatedInput": upd}}}
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "allow", "updatedInput": upd}}


def on_stop(d: dict) -> None:
    if not acfg().get("ask_on_stop"):
        return
    msg = " ".join(str(d.get("last_assistant_message") or "").split())
    if not msg:
        return
    cut, n = "", 0
    for ch in msg:
        cut += ch
        if ch in "。！？!?":
            n += 1
            if n == 2:
                break
    cut = cut[:110] + ("…" if len(cut) > 110 else "")
    C._req("/talk/out", {"kind": "note", "text": f"Claude 做完了：{cut}",
                         "speak": not C._in_window(C._now(), acfg()["quiet"])})


def handle(d: dict) -> dict | None:
    """主流程。回要印到 stdout 的 JSON（None＝什麼都不回，照平常）。"""
    ev = d.get("hook_event_name") or ""
    try:
        if not away():
            return None
        if ev == "PermissionRequest":
            return on_permission(d)
        if ev == "PreToolUse" and d.get("tool_name") == "AskUserQuestion":
            return on_question(d, event="PreToolUse")
        if ev == "Stop":
            on_stop(d)
    except Exception as e:     # 信箱連不上、設定檔讀不到之類：不擋路，照平常
        C.log(kind="watch_ask_錯誤", ev=ev, err=str(e)[:200])
    return None


def main(argv=None):
    for pipe in (sys.stdin, sys.stdout):     # Claude Code 送進來、收回去都是 UTF-8。中文 Windows 預設用 cp950 讀，指令說明有中文就整個讀壞，錶上不會跳
        try:
            pipe.reconfigure(encoding="utf-8")
        except Exception:
            pass
    p = argparse.ArgumentParser(description="⌚ Claude Code 問你的事丟到錶上（hook）")
    p.add_argument("--selftest", action="store_true", help="假裝 Claude 要執行 echo hi，丟到錶上問你")
    o = p.parse_args(argv)
    if o.selftest:
        print(f"鍵盤滑鼠 {idle_seconds():.0f} 秒沒動；自我測試不看這個，一定丟到錶上。去錶上按 ✅ 或 🙅（{acfg()['ask_wait_s']} 秒內）…")
        r = on_permission({"hook_event_name": "PermissionRequest", "tool_name": "Bash",
                           "tool_input": {"command": "echo hi", "description": "印一句 hi（自我測試）"}})
        print(json.dumps(r, ensure_ascii=False, indent=1))
        return
    try:
        d = json.loads(sys.stdin.read() or "{}")
    except Exception:
        return
    r = handle(d)
    if r:
        out(r)


if __name__ == "__main__":
    main()
