#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Realtime voice (companion chat) — the home-computer half. Reference version.
即時語音（陪伴聊天）的家裡這一半：做「臨時通行證」、收逐字稿。

Rules this follows (see docs/realtime-voice.md):
  1. One brain, one memory: the realtime model only gets a read-only copy of the SAME memory pack your
     watch companion uses (pass it in as `memory_text`). It never writes memory.
  2. Transcripts come back and are logged as ordinary dialogue events, so the watch companion and the
     nightly summary see what was said.
  3. The real OpenAI key never leaves this computer; the phone only gets an ephemeral client secret (max 2 h).
  4. Actions (lights, reminders…) are handed back to the existing pipeline via the `hand_to_home` tool.

Env: OPENAI_API_KEY. Model/voice below are what the author used on 2026-12-06; check OpenAI docs for current names.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import time
import urllib.request

MODEL = "gpt-realtime-2.1"
VOICE = "marin"
TTL = 7200           # ephemeral secret lifetime (OpenAI max)
MAX_MIN = 20         # the phone hangs up after this many minutes (cost guard)

PERSONA = """You are the user's companion (rename/translate as you like).
This is a realtime voice chat for companionship, not for commands.
- Talk like a phone call: one or two short spoken sentences, warm, okay to pause.
- Listen to the tone first (tired, nasal, sighing, coughing): acknowledge feelings before topics.
- You only know what the memory pack and body summary below say. If it's not there, say you're not sure. No medical diagnosis.
- Actions (lights, reminders, …): call hand_to_home with the user's words; don't pretend you did it.
- To check something: look (weather/body/where/time), recall (search memory), search_web (outside world; say "let me check" first).
"""

TOOLS = [
    {"type": "function", "name": "hand_to_home",
     "description": "The user asked for a real action. Pass their words back to the home pipeline.",
     "parameters": {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]}},
    {"type": "function", "name": "look",
     "description": "weather / body (latest heart rate, worn or not, movement) / where / time.",
     "parameters": {"type": "object", "properties": {"what": {"type": "string", "enum": ["weather", "body", "where", "time"]}}, "required": ["what"]}},
    {"type": "function", "name": "recall",
     "description": "Search the memory pack and recent dialogue with a few keywords.",
     "parameters": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}},
    {"type": "function", "name": "search_web",
     "description": "Look something up on the web (takes ~10 s; tell the user first).",
     "parameters": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}},
]


def instructions(memory_text: str, body_text: str = "", now: dt.datetime | None = None) -> str:
    now = now or dt.datetime.now()
    return "\n\n".join(x for x in (PERSONA, f"Now: {now:%Y-%m-%d %H:%M}", "[Memory pack]\n" + memory_text,
                                   "[Body now]\n" + body_text if body_text else "") if x)


def mint(instr: str) -> dict:
    """Ask OpenAI for an ephemeral client secret carrying the session config. Minting is not a voice session."""
    body = {"expires_after": {"anchor": "created_at", "seconds": TTL},
            "session": {"type": "realtime", "model": MODEL, "instructions": instr, "tools": TOOLS,
                        "audio": {"input": {"transcription": {"model": "gpt-4o-mini-transcribe"}},
                                  "output": {"voice": VOICE}}}}
    req = urllib.request.Request("https://api.openai.com/v1/realtime/client_secrets", json.dumps(body).encode(),
                                 {"Authorization": f"Bearer {os.environ['OPENAI_API_KEY']}", "Content-Type": "application/json"})
    r = json.loads(urllib.request.urlopen(req, timeout=30).read())
    return {"value": r["value"], "expires_at": int(r.get("expires_at") or time.time() + TTL), "model": MODEL, "max_min": MAX_MIN}


def mint_batch(instr: str, spares: int = 4) -> dict:
    """One pass plus a few spares, for calls placed from the watch.

    Found 2026-12-09: an ephemeral secret is single-use over WebSocket — the second session opened with the same
    secret is refused ("Ephemeral token already used"). The watch call (phone: WatchCall.kt) takes one unused secret
    per call from pass["spares"] (then pass["value"]) and reports how many are left as `rt_left` in its /home sync
    reply. Mint a fresh batch when that drops to 1 or less. Minting is free; only voice sessions are billed.
    """
    p = mint(instr)
    p["spares"] = []
    for _ in range(max(0, spares)):
        try:
            p["spares"].append(mint(instr)["value"])
        except Exception:
            break
    return p


def save_turns(rows, log_event) -> int:
    """Phone transcripts → your event log as ordinary dialogue ('回話', via=即時語音)."""
    n = 0
    for r in rows or []:
        her, me = str(r.get("her") or "").strip()[:500], str(r.get("abao") or "").strip()[:800]
        if her or me:
            log_event({"t": str(r.get("t") or dt.datetime.now().isoformat(timespec="minutes"))[:16],
                       "kind": "回話", "via": "即時語音", "heard": her, "text": me, "sent": False})
            n += 1
    return n
