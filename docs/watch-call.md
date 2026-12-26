# Talking to your AI on the watch (錶上講電話)

Speak into the watch, hear the answer from the watch speaker, interrupt whenever you like.
The watch is only the handset; the phone does the realtime voice session (OpenAI `gpt-realtime-2.1`), and your own
"brain" on the PC still owns memory and actions — same rules as [`realtime-voice.md`](realtime-voice.md).

對著錶講、錶上直接聽到回答、可以隨時插話。錶只當話筒；手機負責即時語音；記憶和動手的事照舊在你家電腦那個腦。

**要先有的東西**：手錶 App 1.41.x、手機 App 0.66.x，和電腦做好、送進手機的通行證（怎麼做、怎麼送，十幾行程式在 [`realtime-voice.md`](realtime-voice.md)）。沒有通行證，一打就會說「通行證用完了」。通話的聲音會送到 OpenAI；設了中轉站的話，整條聲音也會經過它（[`SECURITY.md`](SECURITY.md)）。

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

## What we measured (one person, one watch, one call)

A 4 min 23 s real conversation, 13 turns, including a time lookup, a weather lookup and a web search:

- end of speech → answer starts in the speaker: 1.7–2.4 s (0.5 s of that is server VAD waiting for silence)
- Bluetooth did not drop; 9 short playback underruns
- watch battery: about 116 mA average with the screen on and the animation running
- tokens: 393 k in (388 k cached), 4.6 k out — roughly US$0.10–0.13 per minute at the list price when it was measured;
  check the current one. The first turns of a call are the expensive ones (the memory pack is not cached yet).

## The network detour (only if you need it)

If the phone cannot reach `api.openai.com` directly from where you are (see the region note in `realtime-voice.md`),
the phone sends the WebSocket through your own relay when one is configured (`/rt/ws`, with the pass in `X-RT-Key`);
otherwise it connects straight to OpenAI. The relay is not part of this repo.

**Read this before you configure one.** The moment the phone knows about a relay it also starts posting body data,
the app in use and your location to it every five minutes, whether or not you ever place a call (the last two only if
you granted those permissions). There is no separate switch for that yet: see [`SECURITY.md`](SECURITY.md). And the
phone keeps knocking on three more routes, so a relay that only has `/rt/ws` makes it retry forever.

**先看完再設定。** 手機一知道有中轉站，就算你一通電話都沒打，也會開始每 5 分鐘把身體現況、正在用的 App 和位置送上去（後兩樣要給過權限才有），目前沒有單獨的開關（[`SECURITY.md`](SECURITY.md)）。另外它還會一直敲另外三道門，只做 `/rt/ws` 的話，手機會不停重試。

This one is enough for calls and nothing else. It answers those three routes, keeps nothing, and holds no API key:

```python
# relay.py — pip install flask flask-sock websockets
import contextlib, hmac, os, threading, time, urllib.request
from flask import Flask, jsonify, request
from flask_sock import Sock
from websockets.sync.client import connect

TOKEN = os.environ["RELAY_TOKEN"]                                  # 16+ characters, the same one you give the phone
CALLS_WS = "wss://api.openai.com/v1/realtime?model="               # calls from the watch
CALLS_SDP = "https://api.openai.com/v1/realtime/calls"             # the phone's own talk button (handshake only)
app = Flask(__name__)
sock = Sock(app)

def allowed():
    return hmac.compare_digest(request.headers.get("Authorization", "").encode(), f"Bearer {TOKEN}".encode())

@app.post("/body")
@app.post("/said")
def accept_and_forget():
    return jsonify(ok=True) if allowed() else ("", 401)

@app.get("/say")
def nothing_to_say():
    return jsonify(lines=[], now=int(time.time() * 1000)) if allowed() else ("", 401)

@app.post("/rt/sdp")
def rt_sdp():
    j = request.get_json(silent=True) or {}
    sdp, key = str(j.get("sdp", "")), str(j.get("key", ""))
    if not allowed() or not sdp.startswith("v=") or not key.startswith("ek_"):
        return "", 401
    up = urllib.request.Request(CALLS_SDP, sdp.encode(), {"Authorization": f"Bearer {key}", "Content-Type": "application/sdp"})
    with urllib.request.urlopen(up, timeout=20) as r:
        return jsonify(sdp=r.read().decode())

@sock.route("/rt/ws")
def rt_ws(ws):
    key = request.headers.get("X-RT-Key", "")
    if not allowed() or not key.startswith("ek_"):
        ws.close(1008); return
    up = connect(CALLS_WS + request.args.get("model", ""), additional_headers={"Authorization": f"Bearer {key}"}, max_size=None)
    def down():
        with contextlib.suppress(Exception):                       # whoever hangs up first ends it, no error to report
            for m in up: ws.send(m)
        with contextlib.suppress(Exception):
            ws.close()
    threading.Thread(target=down, daemon=True).start()
    try:
        while ws.connected:
            m = ws.receive(timeout=30)                             # None = nothing for 30 s, keep waiting
            if m is not None: up.send(m)
    finally:
        up.close()
```

- Run it with threads and no worker timeout: `gunicorn -b :$PORT --threads 8 --timeout 0 relay:app`. On Cloud Run also
  raise the request timeout (`--timeout=3600`); the default cuts every call off after five minutes.
- `/said` throws away what you say to the watch while you are out, so away from home nobody will answer. At home the PC
  still reads it from the phone.
- Without `/rt/turn` the transcript simply waits on the phone until the next `/home`. Without `/rt/tool` the look-ups fail
  and the voice says so.
- Tested against a stand-in for OpenAI on one machine. It has not been deployed as written here; the author's own relay
  is a larger one.

Then tell the phone once, from the PC, while both are on the same Wi-Fi:

```python
import sys; sys.path.insert(0, "bridge")
import call_phone
call_phone.send("/relay_config", {"url": "https://your-relay.example", "token": "the same RELAY_TOKEN"})
```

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

- The program that puts passes on the phone and the relay server are not in this repo. The first one is a dozen lines, in
  [`realtime-voice.md`](realtime-voice.md).
- **The first words can come late, or not at all if they are short.** `AudioTrack` waits until its whole buffer is full
  before it starts, and ours holds 3 seconds. Setting `setStartThresholdInFrames()` to about 60 ms of audio (Android 12+)
  fixed it on the author's own build (about 0.2 s to the first sound); the public `Call.kt` does not have it yet.
- A reminder card that arrives during a call talks over it and covers the hang-up button.
- If you hang up while it is still connecting, the phone side can stay connected until the 3-minute silence limit.
- The voice model cannot count seconds or keep a rhythm. If you want it to count along, let the program keep the time
  and feed it one line every ten seconds.
- The PC side does not choose a pet yet (so it is one per day).
- The voice model cannot hang up by itself.
- Only tested on a Galaxy Watch Ultra 2 with one phone.
