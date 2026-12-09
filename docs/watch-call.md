# Talking to your AI on the watch (錶上講電話)

Speak into the watch, hear the answer from the watch speaker, interrupt whenever you like.
The watch is only the handset; the phone does the realtime voice session (OpenAI `gpt-realtime-2.1`), and your own
"brain" on the PC still owns memory and actions — same rules as [`realtime-voice.md`](realtime-voice.md).

對著錶講、錶上直接聽到回答、可以隨時插話。錶只當話筒；手機負責即時語音；記憶和動手的事照舊在你家電腦那個腦。

```
your voice → watch mic →(Bluetooth)→ phone →(internet)→ OpenAI Realtime
the answer ← watch speaker ←(Bluetooth)← phone ←(internet)←
```

## Pieces

| Where | File | What it does |
|---|---|---|
| Watch | `watch-app/wear/.../Call.kt` | `CallActivity` (screen), `CallService` (record / play, foreground service), `CallStage` (the animated screen), `Pets` |
| Watch | `watch-app/wear/src/main/assets/pets/*.json` | the little pixel pet that walks around the call screen — swap in your own |
| Phone | `watch-app/mobile/.../WatchCall.kt` | receives the audio stream, runs the WebSocket session, barge-in, tools, transcript |
| PC | `bridge/即時語音.py` → `mint_batch()` | mints the session passes (your API key never leaves the PC) |

## Design choices, and why

- **Bluetooth `ChannelClient`, path `/call`** — a channel is bidirectional. A 13.8 MB APK goes over the same link at ~170 KB/s; a call needs 32 KB/s.
- **16 kHz μ-law, 40 ms frames** — halves the traffic with no codec latency. The phone resamples 16 k ↔ 24 k (Realtime only takes 24 kHz PCM).
- **WebSocket on the phone, not WebRTC** — the audio is data coming from the watch, not the phone's own microphone.
- **Passes are single-use over WebSocket.** The second session opened with the same ephemeral secret is refused
  (`Ephemeral token already used`). So the PC mints one pass plus a few spares; the phone uses one per call and reports
  how many are left (`rt_left` in its `/home` sync reply). Minting is free.
- **Barge-in is the client's job over WebSocket.** On `input_audio_buffer.speech_started` the phone drops queued audio,
  tells the watch to flush its speaker, and sends `conversation.item.truncate`. The phone paces audio at playback
  speed (at most ~0.45 s ahead), so there is little stale audio in the pipe when you interrupt.
- **Echo** (the watch is both microphone and speaker): record with `VOICE_COMMUNICATION` and play with
  `USAGE_VOICE_COMMUNICATION` in `MODE_IN_COMMUNICATION`, so the system echo canceller knows what the speaker is playing.
  Measured on a Galaxy Watch Ultra 2: microphone RMS during playback was 0. A half-duplex fallback exists
  (`call_half` / `call_full` via the watch diag commands).
- **Call volume is stored per output device, and switching to the speaker is asynchronous.** Set the voice-call
  volume only after the route has really switched, and don't "restore" it at hang-up — otherwise the speaker ends up
  at minimum and the call looks connected but silent. (We hit exactly this.)
- **Foreground service (`microphone`) + wakelock** on the watch, and the call screen keeps the display on; a dark
  screen during a call reads as "it hung up".
- **It ends** on the red button, after the pass's `max_min` (20 min), after 3 minutes of silence, or when Bluetooth drops.

## What we measured (one person, one watch, 2026-12-09)

A 4 min 23 s real conversation, 13 turns, including a time lookup, a weather lookup and a web search:

- end of speech → answer starts in the speaker: 1.7–2.4 s (0.5 s of that is server VAD waiting for silence)
- Bluetooth did not drop; 9 short playback underruns
- watch battery: about 116 mA average with the screen on and the animation running
- tokens: 393 k in (388 k cached), 4.6 k out — roughly US$0.10–0.13 per minute at the list price that day.
  The first turns of a call are the expensive ones (the memory pack is not cached yet).

## The network detour (only if you need it)

If the phone cannot reach `api.openai.com` directly from where you are (see the region note in `realtime-voice.md`),
the phone sends the WebSocket through your own relay when one is configured (`/rt/ws`, with the pass in `X-RT-Key`);
otherwise it connects straight to OpenAI. The relay is a dumb pipe: it holds no API key and stores nothing.
A minimal Flask version:

```python
from flask_sock import Sock                      # flask-sock + websockets
from websockets.sync.client import connect
sock = Sock(app)

@sock.route("/rt/ws")
def rt_ws(ws):
    key = request.headers.get("X-RT-Key", "")
    if request.headers.get("Authorization") != f"Bearer {RELAY_TOKEN}" or not key.startswith("ek_"):
        ws.close(1008); return
    up = connect("wss://api.openai.com/v1/realtime?model=" + request.args.get("model", ""),
                 additional_headers={"Authorization": f"Bearer {key}"}, max_size=None)
    def down():
        for m in up: ws.send(m)
        ws.close()
    threading.Thread(target=down, daemon=True).start()
    while True:
        m = ws.receive(timeout=30)
        if m is None:
            if not ws.connected: break
            continue
        up.send(m)
    up.close()
```

On Cloud Run, raise the request timeout (the default cuts the call off) and run gunicorn with threads.

## Starting a call

- The app list: **阿寶電話** (its own icon).
- Inside the push-to-talk screen there is a green 📞 next to the face.
- A watch face can launch it directly (Watch Face Format: `<Launch target="<package>/<package>.CallActivity"/>`).
- From the PC, for testing: the diag command `call_start` (the watch lights up and buzzes; it never opens the microphone silently).

## Put your own pet on the call screen 🐾

The pet is data, not code. One file per pet in `watch-app/wear/src/main/assets/pets/`; the repo ships `cat.json`
(a grey-blue pixel cat) and `dog.json` (a pixel shiba), both drawn by us. Drop in another file and it joins the
rotation — no code change.

```json
{
  "id": "cat", "name": "pixel cat",
  "cols": 16, "rows": 8, "width_pct": 30,
  "palette": { "O": "#F0A24B", "E": "#111111" },
  "frames": {
    "stand": ["................", "..."],
    "step":  ["..."],
    "blink": ["..."]
  },
  "listen_bubble": "♪",
  "think": { "intro": [["stand", 400], ["blink", 200]], "loop": [["wash1", 220], ["wash2", 220]], "bubble": "✨" }
}
```

- Every frame is `rows` strings of `cols` characters; a character that is not in `palette` is transparent.
- `stand`, `step` and `blink` are required. `think.intro` plays once, then `think.loop` repeats — that is what the pet
  does while the AI is thinking (ours washes its face). Frame names in `think` are whatever you defined in `frames`.
- `width_pct` is the pet's width as a percentage of the watch face.
- `head_left: true` if the head is drawn on the left of the grid (the sprite is mirrored when it walks right).
- `toy` (optional) gives the pet something to do while the AI talks or listens: `"ball"` — it chases a tennis ball
  and kicks it away when it gets there; `"fish"` — it strolls over to a little fish, carries it around, sits down and
  eats it, and a new one shows up a few seconds later (uses the frames `sit` and `wash1`). `speed` scales how fast it moves
  (the cat is 0.5, the dog 1.6). No `toy` → it just wanders.
- Which pet shows up (`CallPrefs.petMode`): `abao` (default — the PC may put `"pet": "<id>"` in the pass; otherwise one
  pet per day), `daily`, `random`, or a fixed id. To set it: `am start -n <package>/.CallActivity --es pet <id-or-mode>`.
- The walking is in code and shared by all pets: random speed per leg, sudden stops, never over the face, never
  squarely on the hang-up button (and the buttons sit above the pet, so a tap always reaches them).

## Not done yet

- The PC side does not choose a pet yet (so it is one per day).
- The voice model cannot hang up by itself.
- Only tested on a Galaxy Watch Ultra 2 with one phone.
