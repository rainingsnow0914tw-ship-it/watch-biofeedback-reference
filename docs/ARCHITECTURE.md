# 架構與資料責任

對的是這個倉庫現在的程式：手錶 App 1.41.x、手機 App 0.66.x、`bridge/` 裡的 Python。

**English.** Watch app → phone app (a small HTTP server on port 8788) → PC (Python). The PC asks, the phone answers. The parts that send your data out (a relay you host yourself, OpenAI Realtime, an LLM of your choice) are optional; what leaves in each case is listed in SECURITY.md.

## 一張圖

```
手錶 App（Wear OS）    收心率、心跳間隔、動作、皮膚溫度、光、氣壓，先存在錶上
   │  ▲
   │  │   Wearable Data Layer（平常走藍牙）
   ▼  │
手機 App（Android）    小伺服器，埠 8788；也能讀 Health Connect 的睡眠
   ▲  │
   │  │   同一個 Wi-Fi，HTTP 加一把鑰匙。都是電腦來問，手機不會自己去找電腦
   │  ▼
電腦（bridge/）        收集 → 每小時摘要 → 判斷 → 一句話送回手機、手錶
```

<p align="center">
  <img src="img/features/data-flow.png" width="600" alt="示意圖：手錶每 10 分鐘經藍牙把量到的資料送到手機，電腦每 10 分鐘經家裡的 Wi-Fi 向手機拿，電腦也能送一句話回錶上">
</p>
<p align="center"><sub>同一件事畫成圖（電腦畫的示意圖，不是實拍）。Drawn on a PC; not a photo.</sub></p>

下面三條是選配，不設定就不會連：

- 手機 → **你自己架的雲端中轉站**：出門也能說話、錶上打電話。
- 手機 → **OpenAI 即時語音**：手機首頁的「聊」、錶上打電話。
- 電腦 → **你選的語言模型**：回話的腦 `bridge/watch_brain.py`。

打開哪一條、會有哪些資料離開你的裝置，列在 [`SECURITY.md`](SECURITY.md)。三條都不開，也還有三件小事會連出去，那裡一起寫了。

<a id="talk-routes"></a>
<p align="center">
  <img src="img/features/three-routes.png" width="640" alt="示意圖：三條說話的路。對著錶講話缺電腦上一直聽一直回的那支程式；講電話缺把通行證送進手機的程式；出門說話缺你自己架的中轉站伺服器">
</p>
<p align="center"><sub>三條說話的路。橘色虛線框是這個倉庫沒有附、要自己補的那一段（電腦畫的示意圖）。Three ways to talk to it; the dashed orange boxes are the pieces this repo does not include.</sub></p>

## 誰去找誰

| 從 → 到 | 走什麼 | 什麼時候 | 送什麼 |
|---|---|---|---|
| 手錶 → 手機 | Data Layer 的 `/bio`、`/audio` | 有新資料時；錶上的鬧鐘每 10 分鐘再叫一次 | 量到的原始紀錄、錄音。一塊一塊送，帶著「從檔案的第幾個位元組開始」 |
| 手錶 → 手機 | `/said`、`/lamp`、`/call` | 使用者按了、說了 | 那一句話、開關燈、通話的聲音 |
| 手機 → 手錶 | `/say`、`/call`、`/diag`、`/apk` | 電腦或中轉站叫手機送 | 一句話（顯示、震動、唸出來）、通話的聲音、問狀態、更新檔 |
| 電腦 → 手機 | HTTP，埠 8788 | `watch_puller.py` 預設每 10 分鐘 | 拿當天的原始紀錄 |
| 電腦 → 手機 | HTTP，埠 8787 | `hc_puller.py` 預設每 10 分鐘 | 拿睡眠、步數。8787 是**另外裝的第三方 Health Connect 橋接 App** 開的，不是這個倉庫的程式 |

手錶斷線沒關係：資料先存在錶上，接回來再補。手機照位元組位置寫檔，同一塊送兩次也不會重複。為什麼這樣設計，見[踩坑筆記 S3](PITFALLS.md#s3)。

## 手機 8788 的門

每一道門都要帶 `Authorization: Bearer <鑰匙>`，不對就回 401。鑰匙是手機 App 第一次啟動時自己產生的（怎麼拿見 [`BUILD.md`](BUILD.md#token)）。

| 門 | 做什麼 |
|---|---|
| `GET /status` | 有哪幾天的檔案、各多大 |
| `GET /day?d=日期` | 那一天的原始紀錄。非主錶是 `日期_錶名` |
| `GET /summary?d=日期` | 手機算好的每小時摘要；加 `&build=1` 當場重算 |
| `GET /sleep?days=1～30` | App 自己從 Health Connect 讀的睡眠。沒授權會說缺什麼，不回空的 |
| `GET /body/now` | 現在的心率、皮膚溫度、有沒有戴 |
| `GET /context/now`、`GET /context?d=日期` | 手機情境：在不在家、螢幕亮不亮、電量、在用哪個 App |
| `GET /notes` | 使用者自己記的對照筆記 |
| `GET /recordings`、`GET /recordings/檔名`、`DELETE /recordings/檔名` | 錶上的錄音：列出、下載、轉成文字存好之後刪掉 |
| `GET /said?since=毫秒` | 使用者對錶說過的話 |
| `POST /say` | 送一句話到錶上（1～300 字）。錶沒連上回 409 |
| `POST /notify`、`POST /ring` | 手機跳通知、手機響鈴（1～30 秒） |
| `POST /home` | 換掉手機首頁的資料，也用來交付即時語音的通行證 |
| `GET /sweep` | 叫手機把還沒收走的資料回頭掃一遍 |
| `GET /watchdog` | 手機看門狗自己的紀錄 |
| `/watch_diag?cmd=…` | 不插線，走藍牙問手錶狀態。`status`、`log` 是讀的；會改東西的（例如 `restart_collector`、`send_now`）只收 POST |
| `/lamp/toggle` | 開關燈 |
| `POST /context_config` | 告訴手機「家裡的網段長什麼樣」 |
| `POST /relay_config` | 設定雲端中轉站。**設定了就會開始往外送資料** |

「在不在家」是看手機拿到的 IP。預設認 `192.168.0.` 和 `192.168.1.`，你家不是這兩段就要改一次：

```python
import sys; sys.path.insert(0, "bridge")
import call_phone
call_phone.send("/context_config", {"home_prefix": "192.168.50."})
```

## 電腦端怎麼接起來

1. **收**：`watch_puller.py`（手錶）、`hc_puller.py`（睡眠、步數）。兩支都會一直跑，怎麼掛起來見 [`DEVELOPMENT.md`](DEVELOPMENT.md#keep-running)。
2. **壓**：`摘要層.py` 把一天幾萬筆壓成 24 筆小時摘要加 1 筆日摘要，每一筆都先寫涵蓋率。
3. **判斷**：`triage.py` 分急和不急。預設只寫進日誌，不通知人（影子模式）。`canary.py` 定期故意餵一筆異常，證明它真的還會叫。
4. **說話**：`watch_brain.py` 收一句文字、回一句文字。
5. **送回去**：`call_phone.py` 把一句話送到錶上、叫手機響。

<p align="center">
  <img src="img/features/hourly-summary.png" width="560" alt="十個示範的小時，一小時一行：戴了幾分鐘、心率的低中高、動作量，和這一小時的結論">
</p>
<p align="center"><sub>第 2 步壓出來的「一小時一行」。數值是 <code>摘要層.py</code> 從編出來的資料算的，全部是示範數字。</sub></p>

<a id="triage"></a>
<p align="center">
  <img src="img/features/triage-levels.png" width="560" alt="示意圖：判斷只有四種答案，green 正常、yellow 有點不對、red 要立刻確認、unknown 說不準，各附一句 canary.py 對編出來的情況印的話">
</p>
<p align="center"><sub>第 3 步只回四種答案。圖上四句是 <code>python bridge/canary.py -v</code> 對編出來的情況印的，數字是示範；結果只寫進日誌，不會通知人。Only four answers; the result is only written to a log.</sub></p>

都放在電腦的 `生理資料/` 底下，不進版控：

| 資料夾或檔案 | 內容 |
|---|---|
| `生理資料/手錶橋接/日期.jsonl` | 手錶的原始紀錄，一行一筆 |
| `生理資料/手錶橋接/判斷日誌.jsonl` | 每次判斷的結果和理由 |
| `生理資料/series/` | Health Connect 來的睡眠、步數、心率 |
| `生理資料/摘要/` | 每小時、每日摘要 |
| `生理資料/語音筆記/` | 錄音和轉好的文字 |
| `生理資料/備份/日期/` | `hc_puller.py` 每天把 `series/` 整份再複製一份。**留 60 天，更舊的整個資料夾會被刪掉。** 不要自己放東西進去：名字排在 60 天前那個日期之前的資料夾，都會被當成舊備份刪掉 |

程式不會刪舊的原始紀錄；會自己刪的只有上面那個備份資料夾裡過期的。

## 沒資料，不等於沒事

每一分鐘只有三種狀態：**有效**、**確定沒戴**、**不知道**。斷線、還沒送到、手機沒電，全部是「不知道」，不能算成「很平靜」，也不能沿用上一筆。測試用的合成資料不准混進真的紀錄。規則在 [`DATA-QUALITY.md`](DATA-QUALITY.md)。

Health Connect 和手錶直接量的是兩個來源，時間和涵蓋範圍都不一樣，不能只看名字就當成同一份。

<a id="relay"></a>
## 選配：雲端中轉站

手機離開家裡的 Wi-Fi，電腦就摸不到它。中轉站是一支放在雲端、你自己架的小伺服器，兩邊都去找它。**這個倉庫只有手機那一半，沒有附伺服器。** 想自己寫的話，手機會敲這些門，每次都帶 `Authorization: Bearer <你設定的鑰匙>`：

| 門 | 手機什麼時候敲 | 至少要回什麼 |
|---|---|---|
| `POST /body` | 一設定好就每 5 分鐘一次，使用者一開口也送一次 | `{"ok":true}` |
| `POST /said` | 使用者每說一句 | `{"ok":true}` |
| `GET /say?since=編號` | 平常每 60 秒，剛說完話每 2 秒 | `{"lines":[],"now":現在的毫秒}`。有話要說時，`lines` 裡每一則至少要有 `id`（一直變大的數字）和 `text`。可以加 `kind`，寫「提醒」「叫醒」「警報」其中一個：錶一時收不到，手機會先跳一則通知，也會多試一陣子。寫別的字（例如「回話」）都當一般訊息 |
| `POST /rt/turn` | 通話中每一輪，帶 `her`（使用者說的）、`abao`（AI 說的）、`src` | 任何 2xx |
| `POST /rt/tool` | 通話中模型要查東西，帶 `name`、`args` | `{"text":"查到的結果"}` |
| `POST /rt/sdp` | 手機的「聊」接通時，帶 `sdp`、`key` | `{"sdp":"v=0…"}`。只代轉一次握手，聲音不經過中轉站 |
| `WS /rt/ws?model=…` | 錶上打電話時，通行證放在 `X-RT-Key` | 兩邊的訊息原樣轉給即時語音，**整條聲音都會經過這裡** |

設定了中轉站，「聊」和錶上打電話就會自動改走這裡，沒有另外的開關。

一支最小的、只夠打電話的中轉站，六十行，在 [`watch-call.md`](watch-call.md)。只想用它打電話，也要把前三道門補上最小的回答，不然手機會一直重試。`/said` 只回 `{"ok":true}` 的話，那句話就停在中轉站：人在家時，電腦還能從 8788 的 `/said` 讀到；出了門就沒有人接。

## 還沒附在這裡的

- **一直聽、一直回的迴圈**：讀 `/said` → 問 `watch_brain.py` → `POST /say`。二十幾行，[`FOR-AI.md`](../FOR-AI.md#talk-loop) 裡有一份可以直接用。
- **決定什麼時候主動開口的那一層。** 不綁特定手錶的通用版在另一個倉庫：[watch-companion-brain](https://github.com/rainingsnow0914tw-ship-it/watch-companion-brain)。
- **把每天的資料和語音通行證送進手機 `/home` 的程式。** 通行證怎麼送見 [`realtime-voice.md`](realtime-voice.md)。
- **雲端中轉站的伺服器。**
