# Watch Biofeedback → AI Companion ／ 手錶生理資料 AI 判讀

[繁體中文 →](README.zh-TW.md)

A Samsung watch measures heart rate, skin temperature and motion. The readings travel through the phone back to your own PC, where they are turned into a log with one line per hour. In the other direction, the PC can send one sentence to the watch: it buzzes, shows the text, and reads it aloud. Speak to the watch and that sentence becomes text sent to the PC, where you can connect a language model to answer (the wiring included here is for Claude).

<p align="center">
  <img src="docs/img/watchfaces/newyear-unboxing.gif" width="360" alt="Animation of the New Year watch face: a countdown 3, 2, 1 on a gift box, the lid flips away, cats jump out one by one, fireworks go off in the sky">
</p>
<p align="center"><sub>One of the watch faces, during the ten-odd seconds around midnight on New Year's Eve (frames computed on a PC from the watch face's rules; the numbers are for demonstration; this was not filmed on a real watch). More pictures in <a href="docs/watchfaces.en.md">docs/watchfaces.en.md</a>; six short videos are <a href="#see">below</a>.</sub></p>

This was made by a non-engineer working with their own AI. What is here is the source code, for people who want to read it, copy from it, or turn it into their own.

> **This is not a product. It is one person's experiment.** It was written around the author's own Samsung watch, Android phone and Windows PC, and may not work on other devices. **Please do not buy anything for the sake of it.**
>
> **It is not a medical device and makes no diagnosis of any kind.** It has had no clinical validation. The way it decides that something is "off" is still experimental; it will miss things and it will get things wrong.
>
> The code is shared as is. You are welcome to take it and make it your own; if something goes wrong, the responsibility is yours.

**A note on language.** The other documentation pages are currently in Traditional Chinese; your browser's translate feature works on them. The watch face page has an English version: [`docs/watchfaces.en.md`](docs/watchfaces.en.md).

[What's here, what's only half here](#have) · [Fastest way to try something](#try) · [What you need](#need) · [How to install](#install) · [Where your data goes](#data) · [When nothing happens](docs/PITFALLS.md) · [Changelog](CHANGELOG.md)

<a id="have"></a>
## Read this table first: what's here, and what's only half here

| What you want | Where it stands now |
|---|---|
| Getting your body data back onto your own PC | ✅ **Yes.** When you are out, it is stored on the watch and the phone first, and filled in when you get home |
| Hourly summaries, and a judgment of "how urgent" | ✅ **Yes.** The judgment is only written to the log; **it does not notify you**. The part that calls for a person is not connected yet |
| Sending one sentence from the PC to the watch | ✅ **Yes.** One command |
| Reminding family members to do chores | ✅ **Yes.** [`chores-helper/`](chores-helper/README.md) is a separate small tool. It needs no watch and collects no body data |
| Talking to the watch and having it answer | 🟡 **Half.** Receiving, sending and the brain that writes the reply are all here. The piece in the middle that "keeps listening and keeps answering" is not included as a program; a sample of twenty-odd lines is in [`FOR-AI.md`](FOR-AI.md#talk-loop) |
| Voice calls (on the watch, and 「聊」 ("Chat") on the phone app's home screen) | 🟡 **Half.** The phone and watch apps are both done; **what is missing is the program that delivers the pass to the phone**. A sample of a dozen or so lines is in [`docs/realtime-voice.md`](docs/realtime-voice.md). Without it, pressing the button only shows 「還沒拿到通行證」 ("haven't got the pass yet") |
| Talking to it while you are out | 🟡 **Half.** The phone half is here; **the server for the cloud relay is not included**. Before you configure it, read [Where your data goes](#data): once it is configured, the phone automatically sends your current body state up every 5 minutes |
| It notices something is off and speaks first | ⬜ **No.** That part has not been put in this repo. A generic version that is not tied to a particular watch is at [watch-companion-brain](https://github.com/rainingsnow0914tw-ship-it/watch-companion-brain) |
| Watch faces | 🟡 **Two holiday ones.** Christmas (three looks that take turns every hour on the hour) and New Year (a gift box before New Year's midnight, which opens by itself when the new year arrives). The source files and build steps are here; you have to build them yourself. The tap targets on them only respond if the watch app from this repo is installed. See [`docs/watchfaces.en.md`](docs/watchfaces.en.md). The one the author uses day to day is not included |
| An APK you can just download | ⬜ **No** |
| Automatically raising an alarm or phoning someone when something happens | ⬜ **No, and please do not wire it up that way** |
| ECG, body fat | 🧪 **An experiment only, not a feature.** The watch has an icon called 「感測器測試」 ("Sensor test"). Its only purpose is to confirm whether a third-party app can get data from these two sensors: the screen only shows how many samples arrived; it draws no waveform and interprets nothing. The raw numbers it measures travel back to the PC by the same route as heart rate. This is not a medical device |

**Pictures for the rows above:** [data coming home](#how) · [one line per hour](#hourly) · [the card on the watch](#use) · [the four "how urgent" answers](docs/ARCHITECTURE.md#triage) · [the chores card](chores-helper/README.md#looks) · [three ways to talk to it, and the piece each one is missing](docs/ARCHITECTURE.md#talk-routes). They are drawn on a PC, not photographed, and the numbers in them are demo values.

**This version (watch 1.41.1, phone 0.66.1) has not yet been installed on a real phone and watch.** After the changes, it was only tested against a fake phone and a fake watch. Where the table above says "Yes", it means the code is there and has been tested, not that this version has been verified while worn. Details are in the [changelog](CHANGELOG.md).

The only things the phone and watch will remind you about on their own are a few small matters, for example: the watch's data has stopped, you left home without the watch or the phone, or the once-a-week weigh-in.

## Who it is for

- **A good fit**: you have a Samsung Galaxy Watch and an Android phone, you want to do the work yourself, and you have an AI or a friend who can code at your side.
- **Also a good fit**: you don't plan to install it and only want to see how a watch, a phone and a PC are connected. The [pitfall notes](docs/PITFALLS.md) are useful without installing anything.
- **Not a fit**: you want something that works as soon as it is downloaded, you use an iPhone or another brand of watch, or you want to use it for medical care, for saving a life, or for looking after someone else.

The whole set is not easy to install. Installing from scratch with an AI at your side takes about five hours. So try the small things first, and install the whole set if you like them.

<a id="try"></a>
## Fastest way to try something

Start with the least effort; the first five need no watch. First click the green **Code → Download ZIP** at the top right of this page (about 30 MB), unzip it somewhere whose path has no Chinese characters and no spaces (for example `C:\watch\`), and open PowerShell in that folder. On Mac and Linux, replace `\` with `/`; we have only run the PC side on Windows.

| Roughly how long | What you need | What to do | What you will see |
|---|---|---|---|
| 1 minute | Python 3.11 or later | `python bridge\canary.py -v` | A dozen or so made-up situations, and how "how urgent" is judged for each: everything normal, watch taken off, no heartbeat readable, data stopped |
| 1 minute | Python 3.11 or later | Go to the other repo, [watch-companion-brain](https://github.com/rainingsnow0914tw-ship-it/watch-companion-brain), and follow its "one-minute try-out" (「一分鐘試玩」) | A fake watch. You type to talk to it, and it also speaks first on its own |
| 5 minutes | Plus one phone, any brand, on the same Wi-Fi as the PC | `python -m pip install websockets`<br>`python bridge\care.py` | Open the URL it prints on the phone and you receive a sentence on the spot, then one every 45 minutes. No app needs to be installed on the phone |
| 10 minutes | Claude Code (the `claude` command-line tool), logged in | `python bridge\watch_brain.py` | The reply brain answers three sentences in a row. This uses a little of your own quota |
| 30–60 minutes | An Android phone, Android Studio | [`chores-helper/`](chores-helper/README.md) | The PC assigns a chore to the phone; the person doing it taps ✅ or 🙅 to report back. If you have a Samsung watch, it pops up on the watch too |
| Half a day or more | [Everything](#need) | [Install the whole set](#install) | Your own heart rate arriving on your own PC |

The first time `care.py` runs, Windows may ask whether to let Python through the firewall; choose "Private networks". That web page has no lock: anyone on the same Wi-Fi can open it. Press Ctrl+C to close it when you are done trying.

<a id="need"></a>
## What you need for the whole set

| Item | Notes |
|---|---|
| Samsung Galaxy Watch | Watch4 or later, the generations that run Wear OS. We have only run it on [two watches](#tested); the emulator does not work |
| Samsung Health Sensor SDK | A single `.aar` file. Its license does not allow redistribution; you have to [download](https://developer.samsung.com/health/sensor) it yourself with a Samsung account and put it in `watch-app/wear/libs/`. Without it, the watch app will not compile |
| A phone with Android 11 or later | Install `watch-app/mobile` on it |
| An always-on Windows PC | On the same Wi-Fi as the phone, with Python 3.11 or later installed. Collecting data and judging need no packages; for the rest, see [`requirements.txt`](requirements.txt) |
| Android Studio, JDK 21 | For building. JDK 17–24 work, but the guided setup script only accepts 21; the Java 25 bundled with recent Android Studio does not work |
| A language model (optional) | Replies use Claude Code (the `claude` command-line tool), or an Anthropic API key. Voice calls need an OpenAI key, and your region has to be on its supported list |
| Sleep, steps (optional) | Sleep as judged by Samsung can be read by the phone app itself; you first have to grant the permission in Health Connect. Steps need a separate third-party app called HC Webhook |

Whichever item is missing, that part will not run. If you have no Samsung account and only want to try talking to the watch, [`FOR-AI.md`](FOR-AI.md#no-samsung-sdk) has two small files that can stand in for now; swap them in and it compiles.

## Before you install: where you are most likely to get stuck

In order of "most likely to block you":

1. **Realtime voice cannot be used in some regions.** OpenAI returns `403 unsupported_country_region_territory`. Check the [supported list](https://developers.openai.com/api/docs/supported-countries) first: OpenAI states that using it from an unsupported region may get the account suspended. If you are not on the list, the safest course is to switch to a realtime voice provider that works where you are and wire it up yourself; **that code is not in this repo**.
2. **Without Samsung's sensor SDK, the watch app will not compile.** You can swap in empty stubs first, get the talking part running, and add the SDK later. You have to download the SDK yourself, and Health Sensor developer mode also has to be turned on on the watch; the reasons are in [Why there is no one-click install](#no-installer).
3. **The "keep listening, keep answering" program is not included.** You have to write one yourself that asks every 2 seconds; [`FOR-AI.md`](FOR-AI.md#talk-loop) has one you can use as is.
4. **Java is too new.** Recent Android Studio bundles Java 25, which the Gradle here (8.14.3) cannot run on. Switch to JDK 21 and it passes.
5. **The watch keeps answering 「這個我會，可是剛剛那句我沒接好」 ("I can do that, but I didn't handle what you just said properly").** `watch_brain.py` has a rule: anything it agrees to do must really have code that does it; if there is none, it honestly says it was not handled. This is what happens when the "capability table" lists things that this repo does not include. Slots A and B of the sample are empty by default; add a line to `config/brain.local.json` only when your own code can do one more thing.
6. **Ask realtime voice about your own affairs and it may go and search the web**, then talk with great confidence about something that just happens to share the name. Spell it out in the prompt: for your own affairs, answer only from memory, and say you don't know when you don't; go online only for things in the outside world.
7. **A few small pitfalls.** The first time, the watch has to go through wireless debugging: the watch must be on Wi-Fi, you read the pairing code off the watch, and the address changes afterwards. A "current time" hard-coded into the prompt goes stale; how to handle it is in [`docs/realtime-voice.md`](docs/realtime-voice.md). When `claude -p` shows `OAuth session expired`, the AI cannot log in by itself; the person has to run `claude` in a terminal and then type `/login`.

If you get stuck too, you are welcome to write it down in the format of [`chores-helper/stuck-log.md`](chores-helper/stuck-log.md).

<a id="install"></a>
## How to install

From here on, this is written for your AI, or for a friend who can code; words like adb, port and log will appear. The 「阿寶」 (A-Bao) on the icon is the name the author gave their own AI; you can change it to your own.

1. **First hand [`FOR-AI.md`](FOR-AI.md) to your AI.** That file is written for an AI to read: what to ask you first, where to stop when something is missing, and which things it must not do.
2. **See what is missing.** There is a guided setup script for the phone and the watch (Windows). This line only checks; it does not build and does not install:

   ```powershell
   powershell -ExecutionPolicy Bypass -File tools\setup_phone_watch.ps1 -CheckOnly
   ```

3. **Install the phone app.** Replace `-CheckOnly` with `-PhoneOnly` and run it again. It looks for adb and Java 21 (and asks whether to install them if they are missing), builds, installs, and grants the permissions it is able to grant for you. Where you have to tap something, it stops and says where to tap; it asks you first before the location permission.
4. **Connect the PC, and do it as soon as the phone app is installed.** Follow section 2 of [`docs/BUILD.md`](docs/BUILD.md#pc) and put the phone's key into the config file. **The key is printed to the log only once, the first time the app is opened on the phone**; leave it too long and it gets washed out of the log.
5. **Install the watch app.** Switch to `-WatchOnly`. After it is installed, wait ten minutes, open the 「阿寶」 (A-Bao) icon on the phone and tap 「今天」 ("Today"). If you can see a heart rate, the watch-to-phone leg is working.
6. **Try one line at a time**, moving to the next only when the previous one works:

   ```powershell
   python bridge\watch_puller.py --once             # find the phone and fetch today's data
   python bridge\call_phone.py --say "你好"         # the watch buzzes, shows the text, reads it aloud
   python bridge\call_phone.py --said               # what you have said to the watch
   python bridge\call_phone.py --watch-diag status  # ask the watch: is it being worn, battery level, how many seconds ago heart rate was measured
   python bridge\最近身體.py                        # the last three hours, one line per hour
   ```

7. Once all of it works, [keep the collector running](docs/DEVELOPMENT.md#keep-running).

### Everything looks right, but nothing happens? Read the pitfall notes first

The pitfalls that cost the most time in this setup almost never come with an error message. [`docs/PITFALLS.md`](docs/PITFALLS.md) opens with a table you look up by symptom. Each entry says what you will see, why, and how to fix it, and is marked as either confirmed or our guess.

<a id="data"></a>
## Where your data goes

With none of the optional parts turned on, the measured data only travels between your own watch, phone and PC. There are no usage statistics, and nothing is reported back to the author.

**Three things connect out even with nothing turned on:**

- When you press the microphone and speak, the audio of that sentence is handed to the device's built-in speech recognition, which in most cases sends it to a remote server.
- When Bluetooth between the watch and the phone drops and both sides have a network connection, the system switches to Google's relay. Google says it is end-to-end encrypted; the app cannot turn it off.
- Opening the home screen of the phone app fetches a Chinese font from Google.

**Turn on any of the following, and more is sent out:**

| What you turn on | What is sent | To whom | How to turn it off |
|---|---|---|---|
| The reply brain | The sentence you just said, the body summary for the past two hours at one line per hour, the memory you wrote for it, and the city and latitude/longitude in the config file | Anthropic. If you switch to another provider's model, then that provider | Stop that program |
| Asking about the weather | The latitude/longitude in the config file | open-meteo.com | Enter the city centre, not your home |
| Realtime voice | The audio of the call, and the memory written into the pass | OpenAI | Don't create a pass |
| **Cloud relay** | **One batch automatically every 5 minutes**: heart rate, skin temperature, motion, whether the watch is being worn, whether you are at home. If you granted the permissions, also location (accurate to about ten metres) and the app currently in use. Plus every sentence you say, and the content of calls | The server you set up yourself | **There is no separate switch**; the only way is to clear the phone app's data |

In addition, the traffic between the phone and the PC is **unencrypted HTTP**, with one key keeping others out; use it only on Wi-Fi you trust. The full list and how to turn each item off are in [`docs/SECURITY.md`](docs/SECURITY.md). Read it before turning any of them on.

<a id="use"></a>
## What it is like to use

In words: tap the microphone on the watch and say a sentence. The watch buzzes, shows the reply as a card, and reads it aloud at the same time. A reply is about two or three sentences.

<p align="center">
  <img src="docs/img/features/say-card.png" width="600" alt="Mock-up: one command on the PC sends a sentence, and the watch shows it as a card with a button to answer by voice, a button to hear it again and a button to dismiss">
</p>
<p align="center"><sub>The same card, sent from the PC with one command (a mock-up drawn on a PC from the card layout in the watch app; not a photo of a real watch).</sub></p>

How it usually replies, and why it replies that way: [`docs/demo-conversation.md`](docs/demo-conversation.md) has seven sample exchanges (the people and the conversations are made up).

<a id="see"></a>
### See it in action

Six of the short videos in the A-Bao Channel (阿寶台) series "Eighty-One Trials of a Watch" (「手錶八十一難」); clicking a thumbnail opens YouTube. The videos are in Mandarin. What they show is the setup the author uses day to day, which is not exactly the same as what this repo publishes; for what has actually been included, go by the [table at the top](#have).

<table>
<tr>
<td align="center" valign="top" width="16%"><a href="https://youtube.com/shorts/Ye3p--FHaF4"><img src="https://img.youtube.com/vi/Ye3p--FHaF4/hqdefault.jpg" width="150" alt="#3 My name is A-Bao, not Apple (我叫阿寶，不叫 Apple)"></a><br><b>#3 My name is A-Bao, not Apple</b> (我叫阿寶，不叫 Apple)<br>Call its name, and it hears "Apple"</td>
<td align="center" valign="top" width="16%"><a href="https://youtube.com/shorts/5l3NI5tBY4c"><img src="https://img.youtube.com/vi/5l3NI5tBY4c/hqdefault.jpg" width="150" alt="#4 I want a Christmas feeling (我想要聖誕的感覺)"></a><br><b>#4 I want a Christmas feeling</b> (我想要聖誕的感覺)<br>Describe only a feeling, and it picks the light colours itself</td>
<td align="center" valign="top" width="16%"><a href="https://youtube.com/shorts/Fq6YeMIie9Q"><img src="https://img.youtube.com/vi/Fq6YeMIie9Q/hqdefault.jpg" width="150" alt="#5 I want something romantic (我想要浪漫的)"></a><br><b>#5 I want something romantic</b> (我想要浪漫的)<br>Say "romantic", and it turns the room pink</td>
<td align="center" valign="top" width="16%"><a href="https://youtube.com/shorts/QQr6hmxYeWA"><img src="https://img.youtube.com/vi/QQr6hmxYeWA/hqdefault.jpg" width="150" alt="#6 She is fighting the air (她在跟空氣打架)"></a><br><b>#6 She is fighting the air</b> (她在跟空氣打架)<br>Throw a punch to wake it up</td>
<td align="center" valign="top" width="16%"><a href="https://youtube.com/shorts/PC74iyvyFkA"><img src="https://img.youtube.com/vi/PC74iyvyFkA/hqdefault.jpg" width="150" alt="#7 We have no sponsors (我們沒有業配)"></a><br><b>#7 We have no sponsors</b> (我們沒有業配)<br>Three AIs inside one watch</td>
<td align="center" valign="top" width="16%"><a href="https://youtube.com/shorts/Sdjb-czpzSw"><img src="https://img.youtube.com/vi/Sdjb-czpzSw/hqdefault.jpg" width="150" alt="#8 This time it isn't the AI that is hallucinating (這次有幻覺的不是 AI)"></a><br><b>#8 This time it isn't the AI that is hallucinating</b> (這次有幻覺的不是 AI)<br>Set timers and reminders just by speaking</td>
</tr>
</table>

#### Two things still on the way

The two below are in daily use in the author's own setup, but **their code has not yet been put in this repo**. The screens are shown first so you can see what else a watch can be used for; for what has already been included, still go by the [table at the top](#have).

<table>
<tr>
<td align="center" valign="top" width="50%"><img src="docs/img/features/brush-coach.gif" width="260" alt="Animation of the toothbrushing coach: the watch face shows, zone by zone, where to brush now; the outer ring is the progress"><br><b>Toothbrushing coach</b><br>Reads out, zone by zone, where to brush now, buzzes when it is time to move on; four minutes in all</td>
<td align="center" valign="top" width="50%"><img src="docs/img/features/exercise-coach.gif" width="260" alt="Animation of the guided exercise: the watch face shows which move you are on; the outer ring is the progress"><br><b>Guided exercise</b><br>Say 「帶我做上半身」 ("lead me through an upper-body set") and it calls out the cues and leads you through all five moves</td>
</tr>
</table>

<sub>The screens are a PC re-creation of the watch face, and they are sped up; on the real thing the watch reads the cues aloud.</sub>

## Watch faces

The repo has two holiday watch faces, both in Watch Face Format (no code, only images and one xml):

- **Christmas**: three looks bundled together. It switches look by itself every hour on the hour, and you can also pin one of the looks on the watch.
- **New Year**: a wrapped gift box before New Year's midnight, which opens by itself when the new year arrives; after that, the seven cats take turns sitting at the front, one cat per day.

Both show the time, the date, the temperature and the battery level, and both have two tap areas: one for calling, one for talking. The taps open the watch app from this repo; if it is not installed, nothing happens. Which parts move, how to build, how to install, and how far it has been verified on a real watch are all in [`docs/watchfaces.en.md`](docs/watchfaces.en.md). **The install files built from this repo have not yet been installed on a real watch.**

The one the author uses day to day (you can put your own picture in the middle) is not included. If you want to open a call directly from a watch face you made yourself, how to write it is in [`docs/watch-call.md`](docs/watch-call.md#starting-a-call).

The seven days of cats, the three Christmas looks, what it looks like when the screen dims, and how to read the battery and the steps: the pictures are all in [`docs/watchfaces.en.md`](docs/watchfaces.en.md).

<a id="how"></a>
## How it works

<p align="center">
  <img src="docs/img/features/data-flow.png" width="600" alt="Diagram: the watch sends its readings to the phone over Bluetooth every 10 minutes, the PC fetches them from the phone over home Wi-Fi every 10 minutes, and one sentence can go back to the watch">
</p>
<p align="center"><sub>The same thing as the text diagram below, drawn as a picture (drawn on a PC; not a photo).</sub></p>

```
Watch (Wear OS app) ──Bluetooth──▶ Phone (Android app, small server) ──Wi-Fi──▶ PC (Python)
Watch ◀──Bluetooth── Phone ◀──Wi-Fi── PC: buzz / show text / read aloud

Optional; nothing connects unless you set it up:
Replies             PC ◀─network─▶ language model
Voice calls         Watch ◀─Bluetooth─▶ Phone ◀─network─▶ OpenAI realtime voice
Talking while out   Phone ◀─network─▶ the relay you set up yourself ◀─network─▶ PC
```

- **Collecting**: the watch records heart rate, beat-to-beat intervals and skin temperature, plus the amount of motion per minute, ambient light and air pressure, and stores them on the watch first. The watch sends to the phone every 10 minutes and the PC comes to fetch every 10 minutes, so what the PC sees is normally ten to twenty minutes behind.
- **Summarising**: `摘要層.py` squeezes a day's tens of thousands of readings into 24 lines, one line per hour. Each line starts by stating "how many minutes of this hour count".
- **Judging**: `triage.py` returns only four answers: normal, a bit off, confirm right now, can't tell. No data counts as "can't tell", not as "fine".
- **Testing itself**: while the collector is running, it runs `canary.py` every 6 hours, deliberately feeding it made-up anomalies to confirm that the alert part really does still go off. Only then, when it has been quiet for a long time, can you tell whether things are really fine or it stopped long ago.
- **Walkie-talkie**: tap once on the watch and say a sentence; it becomes text sent to the phone's `/said`, and the PC comes to get it. The PC uses `POST /say` to send a sentence back to the watch.
- **The reply brain**: `bridge/watch_brain.py`. It puts what you said, the recent body summary and the memory you wrote for it together into a prompt and asks the language model. A few rules are hard-coded into it: what the person says ranks ahead of the sensors; if it doesn't know, it says it doesn't know; it may only say it did something if it really did it. For the name, the city and what it can do, copy [`config/brain.example.json`](config/brain.example.json) to `config/brain.local.json` and edit that. Sample conversations are in [`docs/demo-conversation.md`](docs/demo-conversation.md) (the people and the conversations are made up).
- **Voice calls**: the watch side is in [`docs/watch-call.md`](docs/watch-call.md); 「聊」 ("Chat") on the phone's home screen is in [`docs/realtime-voice.md`](docs/realtime-voice.md).
- **A few handy extras**: a 「記一筆」 ("Note it") button on the watch (feeling unwell, got up, exercise…), recordings transcribed to text on your own PC, [a card that counts the seconds along with you](CHANGELOG.md#timer-card), and a button that switches one smart light on and off.

<a id="hourly"></a>
<p align="center">
  <img src="docs/img/features/hourly-summary.png" width="560" alt="Ten sample hours, one line each: minutes worn, heart rate low, middle and high, amount of motion, and a verdict such as ok, flag, no_data, unknown, off or charging">
</p>
<p align="center"><sub>What "one line per hour" looks like. The values were computed on a PC by this repo's own summary code from made-up readings; every number is a demo value. The four "how urgent" answers are pictured in <a href="docs/ARCHITECTURE.md#triage">docs/ARCHITECTURE.md</a>, and the three ways of talking to it, with the piece each one is missing, <a href="docs/ARCHITECTURE.md#talk-routes">here</a>.</sub></p>

Who contacts whom, and through which door, is drawn in [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

## How this differs from the usual "wristband plus AI"

| | The usual approach | What we want to reach | This repo now |
|---|---|---|---|
| Who speaks first | The person opens an app and asks the AI | The watch sees a body signal and speaks up on its own | Not yet |
| How you talk to it | Typing on the phone | Speaking directly to the watch | Yes |
| Where it answers | A chat window | Shown on the watch, and read aloud | Yes |
| What it bases its words on | Synced historical data | Your body state just now, plus what you just said | The summary of the last two hours, plus what you just said |
| After being corrected | There is no such step | Admit the mistake, change its answer, write it down | What the person says takes priority; this is written in the prompt. "Write it down" is not there yet |

<a id="no-installer"></a>
## Why there is no "one-click install"

It is not laziness; it cannot be done. The reasons are spelled out here to save you some wasted effort:

- **Samsung's sensor SDK may not be publicly distributed to users.** For ordinary people to install it directly, the app first has to apply to Samsung to become a partner, and have its package name and signature registered in Samsung's system and approved (see Samsung's official document [How Samsung Health Sensor SDK verifies your app](https://developer.samsung.com/health/sensor/guide/app-verification.html)). This is a personal experiment, and no application was made.
- **Developer mode is for development and testing only.** Samsung says plainly that it is not for the users of an app, so the steps to turn it on are not reproduced here; please read the [official instructions](https://developer.samsung.com/health/sensor/guide/developer-mode.html) yourself.
- **It is not one program; it is four pieces joined together**: the watch app, the phone app, an always-on PC, and your own language model account. You have to prepare each piece yourself.

So this repo positions itself as a **reference implementation**: for people who can code (or who have an AI at their side) to read, copy from, and turn into their own.

<a id="tested"></a>
## Tested on these two watches only

| Watch | Battery (copied from the spec sheet; not re-checked for this version) | Status |
|---|---|---|
| Samsung Galaxy Watch5 Pro | 590 mAh | The previous main watch; most of the features grew up on it |
| Samsung Galaxy Watch Ultra 2 | 800 mAh | The current main watch |

The supported range Samsung officially states is "Galaxy Watch4 and later, Wear OS powered by Samsung", but **we have only verified the two above**; whether other models can run it is unknown. On other brands' watches (Apple Watch, Pixel Watch, Garmin…), this watch-side code cannot be used.

## Battery: what it is actually like when worn

Measured by the author while wearing it, not taken from a spec sheet. The method is crude: it was worn for a few days on the two watches above and worked out from how much the battery dropped, with no instruments. With a different watch or different usage, yours will differ:

- Continuously collecting heart rate, beat-to-beat intervals, motion, skin temperature and ambient light: **about 2% per hour**.
- Between the two modes, "collect continuously" and "collect once every 10 minutes", **no difference in battery drain could be seen**.
- That works out to about 20% used over 10 hours of wear, so **you have to find time to charge every day**.
- To make the data more current, you can tell the watch to send a round right away: `python bridge\call_phone.py --watch-diag send_now`. The author tried calling it every 5 minutes, and no difference in battery drain could be seen there either. The script that calls it automatically is not included.

## A few more things to say up front

- **No data does not mean nothing is wrong.** Bluetooth dropped, the watch not being worn, data still on its way: they all look like "complete quiet". Telling these apart is where this whole codebase spends most of its effort.
- **Bluetooth and Wi-Fi give way to each other on the watch.** While the watch is on Bluetooth, the PC cannot reach it with adb. That is not a fault.
- **As soon as the screen dims, the app may be frozen.** A watch is not a small phone; it takes separate arrangements to keep collecting.
- **The only thing that costs money is the language model**: the reply brain, realtime voice, and the on-watch Q&A in [`chores-helper/`](chores-helper/README.md) (at most 50 sentences a day by default). If the relay or the `chores-helper` mailbox is hosted in the cloud, add the cost of that host.

## Where to read more

| You want to know | Read |
|---|---|
| Everything looks right but nothing moves; it won't compile; the data stopped | [`docs/PITFALLS.md`](docs/PITFALLS.md) |
| Who contacts whom, and what each door does | [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) |
| Building step by step; where the config files go | [`docs/BUILD.md`](docs/BUILD.md) |
| Where to start reading if you want to change the code; how to keep it running | [`docs/DEVELOPMENT.md`](docs/DEVELOPMENT.md) |
| What leaves your devices, and how to turn it off | [`docs/SECURITY.md`](docs/SECURITY.md) |
| How much data is enough to draw a conclusion; how to compute HRV without getting it wrong | [`docs/DATA-QUALITY.md`](docs/DATA-QUALITY.md) |
| Voice calls on the watch; 「聊」 ("Chat") on the phone's home screen | [`docs/watch-call.md`](docs/watch-call.md), [`docs/realtime-voice.md`](docs/realtime-voice.md) |
| How it usually replies, and why it replies that way | [`docs/demo-conversation.md`](docs/demo-conversation.md) |
| Updating the watch app over Bluetooth, without a cable | [`docs/bluetooth-update.md`](docs/bluetooth-update.md) |
| What to check first if you want to publish your own modified version | [`docs/RELEASE.md`](docs/RELEASE.md) |

## Tests

```powershell
python tools\run_tests.py                # PC side, two to four minutes. If optional packages are not installed, it says which ones are missing
python tools\run_app_tests.py --build    # the phone and watch apps; get everything needed for building ready first
```

Only exit code 0 means everything passed. 2 means something was missing and some tests did not run; it says what is missing. **Do not use `gradlew test`**: it runs none of the tests here, and still reports success. All the test data is made up, and the tests never touch your phone, your watch or your settings.

## Changelog

The current versions are watch 1.41.1 and phone 0.66.1. This version has no new features; it fixes places that looked fine but had in fact quietly broken, and it **has not yet been verified on a real phone and watch**.

**If you have already installed an older version, updating is recommended.** The PC side of older versions could lose the key in the config file, and `chores-helper` could wipe the task book clean; neither gave any error message. Before upgrading, read the three items at the very top of [`CHANGELOG.md`](CHANGELOG.md).

## Layout

```
watch-app/        The watch (wear/) and phone (mobile/) apps; the package is com.example.watchbridge
bridge/           PC-side Python: collecting, summarising, judging, walkie-talkie, the reply brain, diagnostic tools, and their tests
chores-helper/    Chore assignment: a separate small tool with its own app, mailbox server and manual
docs/             Every page in the table above
config/           Config file templates (real settings are not under version control)
tools/            Running the tests, the checks before pushing, the guided install for phone and watch
requirements.txt  The Python packages the PC side can use; each one notes what happens without it
FOR-AI.md         Install instructions for your AI to read
CHANGELOG.md      What changed, why, and how it was confirmed
```

`bridge/` also contains some files with Chinese names.

**Not in this repo, and never going to be**: anyone's physiological data, personal records, phone snapshots, memory files, the Samsung SDK, or any real configuration values.

## License

MIT (see [`LICENSE`](LICENSE)). Take it, change it, use it, no need to ask; if something goes wrong, the responsibility is yours.
