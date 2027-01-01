# 即時語音（陪伴聊天）／ Realtime voice companion

手機首頁按「聊」（側臉＋聲波圖示）直接跟 AI 講話：聽得到語氣、可以插話。用的是 OpenAI Realtime（WebRTC）。
Tap the talk button on the phone home screen and just talk — it hears tone, and you can interrupt.

在手錶上打電話是另一條路，寫在 [`watch-call.md`](watch-call.md)。兩邊用同一批通行證、同一份記憶。

## 這裡附了什麼、還缺什麼 What is (and isn't) in this repo

| | 有沒有附 |
|---|---|
| 電腦：做通行證、定義工具、收逐字稿（`bridge/即時語音.py`） | 有 |
| 手機：「聊」的畫面、接通、講完把逐字稿留著（`index.html`、`Voice.kt`） | 有 |
| **把通行證送進手機的程式** | **沒有。** 下面附十幾行，可以直接用 |
| **雲端中轉站的伺服器** | **沒有。** 不一定需要，看下面「什麼時候需要中轉站」 |
| 查天氣、查記憶、上網查這三個工具的內容 | 沒有，要放在你的中轉站裡。沒有中轉站時，它會說「中轉站沒設定，查不到」 |

只有手機 App、什麼都沒送的話，按「聊」只會看到「還沒拿到通行證」。

The PC side (minting passes) and the phone side are here. The small script that delivers a pass to the phone, the relay server, and the look-up tools behind it are not; the first one is a dozen lines, below.

<p align="center">
  <img src="img/features/three-routes.png" width="640" alt="示意圖：三條說話的路，第 2 條是講電話，缺的是把通行證送進手機的程式">
</p>
<p align="center"><sub>三條說話的路，這一頁講的是第 2 條（電腦畫的示意圖）。Route 2 in this picture is what this page covers.</sub></p>

## 十分鐘先跑起來 Try it

1. 先照 [`BUILD.md`](BUILD.md#token) 把手機 8788 的設定檔填好，`python bridge\watch_puller.py --once` 要通。
2. 確定你的地區在 [OpenAI 的支援清單](https://developers.openai.com/api/docs/supported-countries)裡，並把金鑰放進環境變數 `OPENAI_API_KEY`。**金鑰只留在電腦上**，手機拿到的是兩小時就過期的通行證。
3. 寫一個 `memory.txt`，放你想讓它記得的事。
4. 在倉庫的最上層存成 `send_pass.py`，跑 `python -X utf8 send_pass.py`：

```python
import sys
sys.path.insert(0, "bridge")
import call_phone
import 即時語音 as voice

memory = open("memory.txt", encoding="utf-8").read()
one = voice.mint_batch(voice.instructions(memory))     # 一張主要的，再加四張給錶上打電話用
reply = call_phone.send("/home", {"rt": one})
print("手機收到了，錶上還能打", reply.get("rt_left"), "通")

for turn in reply.get("rt_log") or []:                 # 上次講電話的逐字稿，手機交出來就刪掉了，要自己存
    print("你：", turn.get("her"), "　它：", turn.get("abao"))
```

欄位名是歷史留下來的：`her` 是使用者說的，`abao` 是 AI 說的。

5. 手機打開 App，按「聊」。

要知道的兩件事：

- 做通行證不收錢，**開口講話才收錢**。
- `/home` 會把手機首頁「今天」那一頁的資料**整份換掉**。你已經有在送首頁資料的話，把 `"rt"` 加進那一包一起送，不要分開送。

這段範例只用假的手機和假的通行證跑過，還沒有拿它真的接上 OpenAI 打一通。

## 記憶不能亂掉：四條規矩 Memory rules

1. **一個大腦說了算**：即時語音只是嘴巴和耳朵。它拿到的是記憶包的**唯讀副本**，跟手錶那邊用的是同一份。
2. **即時語音不寫記憶**：講完的逐字稿帶回電腦，當成一般的對話存起來（`save_turns()`）。
3. **要查就用工具查**：`look`、`recall`、`search_web`，不准自己猜。
4. **要動手就交回去**：`hand_to_home` 把原話交給原本的流程，該有的確認照樣要有。

為什麼這麼囉嗦：打電話和對手錶講話是兩個入口，背後要是兩份記憶，人就得把同一件事講兩次，兩邊還會說出互相矛盾的話。只讓一個地方寫，另一個地方只讀，就不會亂。

## 路 The path

```
PC (即時語音.py): memory pack + body summary → OpenAI /v1/realtime/client_secrets → ephemeral key (2 h)
   → your script: POST /home {"rt": …} → the phone keeps it (Voice.savePass)
Phone (index.html "聊"): getUserMedia + RTCPeerConnection + data channel "oai-events"
   → SDP handshake, straight to OpenAI, or through your relay (/rt/sdp) if one is configured
   → audio goes phone ⇄ OpenAI directly either way
   → transcripts (only completed responses) → Voice.log → handed back as rt_log in the next /home reply
     (or sent to the relay's /rt/turn as they happen, if one is configured)
Tools: phone → relay /rt/tool (look / recall / search_web) → result → function_call_output
```

## 時間會過期 The clock goes stale

`instructions()` 會把「現在幾點」寫進提示詞，寫的是**做通行證的那一刻**。通行證最多用兩小時，所以它講的時間最多可能差兩小時。三種做法，選一種：

- 每 10 分鐘重做一次通行證（用工作排程器跑上面那支），最多差 10 分鐘。
- 有中轉站的話，讓它用 `look(what="time")` 現查，並在人設裡寫「要講時間，先查再說」。
- 把那一行拿掉，在人設裡寫「你不知道現在幾點，不要猜」。

它也**不會數秒**。請它陪你數一分鐘，幾秒就唸完了。計時要交給程式，做法見[踩坑筆記 C4](PITFALLS.md#c4)。

## 什麼時候需要中轉站 When you need a relay

手機直接連得到 OpenAI，就不需要。手機有設定中轉站時，「聊」的握手會改由你自己架的中轉站代轉（`/rt/sdp`）：**聲音不經過中轉站**，中轉站也不需要 OpenAI 的金鑰。接不通又看到 `403 unsupported_country_region_territory` 的話，先看 OpenAI 的支援清單；你的地區不在清單上，請換一家能用的。

[`watch-call.md`](watch-call.md) 裡有一支最小的中轉站，六十行，代轉握手和錶上通話都有。自己寫的話，要加的兩個路由都要檢查 `Authorization: Bearer <你的鑰匙>`：

- `POST /rt/sdp`，收 `{"sdp","key"}`：只收 `v=` 開頭的 sdp 和 `ek_` 開頭的 key，轉給 `https://api.openai.com/v1/realtime/calls`（`Content-Type: application/sdp`），回 `{"sdp": 對方的回答}`。
- `POST /rt/tool`，收 `{"name","args"}`：`look`（天氣、身體、在哪、幾點）、`recall`（在記憶包裡找）、`search_web`，回 `{"text":"三到五句口語"}`。

**先讀過[安全頁的中轉站那一節](SECURITY.md)再設定**：設定之後，手機會開始每 5 分鐘把身體現況和位置送上去。其他要回應的門，列在[架構頁](ARCHITECTURE.md#relay)。

## 細節 Notes

- 工具名稱只能用英文字母、數字、底線（OpenAI 規定），中文名會 400。
- 只存「回應完成」的字幕；被打斷的半句不存。
- **很短、又沒有中文字的轉寫，會被當成雜音不存**（少於 12 個字元）。因為清喉嚨、碰到東西的聲音，常被聽成別國的短句。你不講中文的話，這一條要改：`index.html` 的 `vmsg()` 和 `WatchCall.kt`。
- 一次最多 20 分鐘，到點自動掛斷。這是錢的保險。
- 作者量過一通 10 分鐘的：流暢、插話接得住。費用估約每 10 分鐘 US$0.6～1.1，用當時的牌價算的，沒有對過帳單。價錢會變，請自己查。
- 模型和聲音的名字寫在 `即時語音.py` 最上面，是寫的時候的名字，用之前對一下官方文件。

## 已經知道、還沒修的 Known issues

- 「聊」只會用主要的那一張通行證，用過就作廢。**馬上再打第二通會接不通**，要等電腦送新的來。錶上打電話沒有這個問題，它會換下一張。
- **離開畫面之前，請先按掛斷。** 程式沒有在離開時主動結束通話：聲音會停，但那一通在伺服器那邊有沒有真的結束，我們沒有查證。
- 接不通的時候，畫面只顯示英文錯誤的前 80 個字。
- 接通之後它不會先開口，要你先講第一句。

這不是醫療器材；健康相關的話只是陪伴，不是診斷。
