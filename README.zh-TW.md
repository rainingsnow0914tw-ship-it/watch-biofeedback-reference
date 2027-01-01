# 手錶生理資料 AI 判讀 ／ Watch Biofeedback → AI Companion

[English →](README.md)

三星手錶量到的心率、皮膚溫度、動作，經過手機送回你自己的電腦，整理成一小時一行的紀錄。反過來，電腦也能送一句話到錶上：震一下、顯示、唸出來。對著錶講話，那句話會變成文字送到電腦，可以接上語言模型來回答（附的是 Claude 的接法）。

<p align="center">
  <img src="docs/img/watchfaces/newyear-unboxing.gif" width="360" alt="新年錶面的動圖：禮物盒上倒數 3、2、1，蓋子翻走，貓一隻一隻跳出來，天上放煙火">
</p>
<p align="center"><sub>其中一套錶面，跨年那十幾秒（電腦照錶面的規則算出來的畫面，數字是示範用的，不是真錶拍的）。更多圖在 <a href="docs/watchfaces.md">docs/watchfaces.md</a>，六支短片在<a href="#see">下面</a>。</sub></p>

這是一個非工程師帶著自己的 AI 做出來的。這裡放的是原始碼，給想讀、想抄、想改成自己的人。

> **這不是產品，是一個人的實驗。** 照著作者自己的三星手錶、Android 手機、Windows 電腦寫的，別的裝置未必能用。**請不要為了它去買任何東西。**
>
> **不是醫療器材，不做任何診斷**，沒有臨床驗證。它判斷「不對勁」的方式還在實驗，會漏、會錯。
>
> 程式碼照原樣分享。拿去改成你自己的，歡迎；出了事請自己負責。

**English.** Source code, not an app you can download. It links a Samsung Galaxy Watch (Wear OS) → an Android phone → a Windows PC. The watch records heart rate, beat intervals, skin temperature and motion; the PC turns them into hourly summaries and can send one sentence back to the wrist. Talking to the watch and voice calls are half there: the big pieces are here, two small connecting scripts are only samples in the docs. The cloud relay, the watch face and the part that decides when to speak first are not here. One person's experiment, not a medical device. Quickest look, Python only: `python bridge/canary.py -v`.

[什麼有、什麼只有一半](#have) · [最快試到東西](#try) · [要準備什麼](#need) · [怎麼裝](#install) · [資料去了哪裡](#data) · [沒有反應怎麼辦](docs/PITFALLS.md) · [更新紀錄](CHANGELOG.md)

<a id="have"></a>
## 先看這張：什麼有，什麼只有一半

| 你想要的 | 現在的樣子 |
|---|---|
| 把身體資料收回自己的電腦 | ✅ **有。** 出門時先存在手錶和手機裡，回家再補齊 |
| 每小時的摘要，和「急不急」的判斷 | ✅ **有。** 判斷只寫進紀錄，**不會通知你**，叫人那一段還沒接 |
| 從電腦送一句話到錶上 | ✅ **有。** 一行指令 |
| 提醒家人做家事 | ✅ **有。** [`chores-helper/`](chores-helper/README.md) 是獨立的小工具，不用手錶、不收身體資料 |
| 對著錶講話，它回你 | 🟡 **一半。** 收、送、回話的腦都有。中間「一直聽、一直回」的那支沒附成程式，二十幾行的範例在 [`FOR-AI.md`](FOR-AI.md#talk-loop) |
| 講電話（手錶上，和手機首頁的「聊」） | 🟡 **一半。** 手機和手錶的 App 都做好了，**缺一支把通行證送進手機的程式**，十幾行的範例在 [`docs/realtime-voice.md`](docs/realtime-voice.md)。沒有它，按下去只會看到「還沒拿到通行證」 |
| 出門也能跟它說話 | 🟡 **一半。** 手機那一半有，**雲端中轉站的伺服器沒有附**。設定它之前先看[資料去了哪裡](#data)：一設定，手機就每 5 分鐘自動把身體現況送上去 |
| 它看出不對勁，自己先開口 | ⬜ **沒有。** 這一段沒有放進這個倉庫。不綁特定手錶的通用版在 [watch-companion-brain](https://github.com/rainingsnow0914tw-ship-it/watch-companion-brain) |
| 錶面 | 🟡 **有兩套節日的。** 聖誕（三款每個整點輪流）和新年（跨年前是禮物盒，到了新年自己拆開）。有原始檔和編法，要自己編；上面的點擊要裝了這裡的錶 App 才有反應。見 [`docs/watchfaces.md`](docs/watchfaces.md)。作者平常用的那一套沒有附 |
| 可以直接下載的 APK | ⬜ **沒有** |
| 出事時自動發警報、打電話叫人 | ⬜ **沒有，也請不要這樣接** |
| 心電圖、體脂 | 🧪 **只是實驗，不是功能。** 錶上有一個叫「感測器測試」的圖示，只用來確認第三方 App 拿不拿得到這兩種感測器的資料：畫面只顯示收到幾筆，不畫波形、不判讀。量到的原始數字跟心率走同一條路存回電腦。這不是醫療器材 |

**上面幾列長什麼樣，有圖：**[資料怎麼回到電腦](#how) · [一小時一行](#hourly) · [錶上那張卡片](#use) · [「急不急」的四種答案](docs/ARCHITECTURE.md#triage) · [家務的卡片](chores-helper/README.md#looks) · [三條說話的路，和各缺哪一段](docs/ARCHITECTURE.md#talk-routes)。都是電腦畫的示意圖，不是實拍，上面的數字是示範。

**這一版（手錶 1.41.1、手機 0.66.1）還沒有裝到真的手機和手錶上。** 改完之後，只用假的手機、假的錶測過。上面寫「有」的，指的是程式在、測試過，不是這一版戴著驗過。細節在[更新紀錄](CHANGELOG.md)。

手機和手錶自己就會提醒的，只有幾件小事，例如手錶的資料斷了、出門忘了帶錶或手機、每週量一次體重。

## 適合誰

- **適合**：有三星 Galaxy Watch 和 Android 手機，想自己動手，旁邊有 AI 或懂程式的朋友。
- **也適合**：不打算裝，只想看手錶、手機、電腦是怎麼接起來的。[踩坑筆記](docs/PITFALLS.md)不用裝任何東西就有用。
- **不適合**：想下載就能用、用 iPhone 或別家手錶，或想拿來看病、救命、看護別人。

整套不好裝。帶著 AI 從零裝，大約要五個小時。所以先試小的，喜歡再裝整套。

<a id="try"></a>
## 最快試到東西

從最省事的開始，前五個都不用手錶。先按這個頁面右上角綠色的 **Code → Download ZIP**（大約 30 MB），解壓縮到一個路徑沒有中文和空白的地方（例如 `C:\watch\`），在那個資料夾打開 PowerShell。Mac 和 Linux 把 `\` 換成 `/`；電腦端我們只在 Windows 上跑過。

| 大約多久 | 要有什麼 | 做什麼 | 會看到 |
|---|---|---|---|
| 1 分鐘 | Python 3.11 以上 | `python bridge\canary.py -v` | 十幾種編出來的情況，「急不急」各怎麼判：一切正常、錶拿下來、量不到心跳、資料斷掉 |
| 1 分鐘 | Python 3.11 以上 | 到另一個倉庫 [watch-companion-brain](https://github.com/rainingsnow0914tw-ship-it/watch-companion-brain)，照它的「一分鐘試玩」 | 一隻假手錶。打字跟它說話，它也會自己先開口 |
| 5 分鐘 | 再加一支手機，什麼牌子都可以，跟電腦同一個 Wi-Fi | `python -m pip install websockets`<br>`python bridge\care.py` | 用手機打開它印的網址，當場收到一句話，之後每 45 分鐘一句。手機不用裝 App |
| 10 分鐘 | Claude Code（`claude` 命令列工具），登入好了 | `python bridge\watch_brain.py` | 回話的腦連答三句。會用掉一點你自己的額度 |
| 30～60 分鐘 | 一支 Android 手機、Android Studio | [`chores-helper/`](chores-helper/README.md) | 電腦派一件家務到手機上，做的人按 ✅ 或 🙅 回報。有三星錶的話，錶上也會跳 |
| 半天以上 | [全部](#need) | [整套裝起來](#install) | 自己的心率回到自己的電腦 |

`care.py` 第一次跑，Windows 可能會問要不要讓 Python 通過防火牆，選「私人網路」。那個網頁沒有鎖，同一個 Wi-Fi 的人都打得開，試完按 Ctrl+C 關掉。

<a id="need"></a>
## 整套要準備什麼

| 東西 | 說明 |
|---|---|
| 三星 Galaxy Watch | Watch4 以後、跑 Wear OS 的那幾代。我們只在[兩支](#tested)上跑過，模擬器不行 |
| 三星 Health Sensor SDK | 一個 `.aar` 檔。授權不准轉發，要自己用三星帳號[下載](https://developer.samsung.com/health/sensor)，放進 `watch-app/wear/libs/`。沒有它，手錶 App 編不過 |
| Android 11 以上的手機 | 裝 `watch-app/mobile` |
| 常開的 Windows 電腦 | 跟手機同一個 Wi-Fi，裝好 Python 3.11 以上。收資料和判斷不用裝任何套件，其他的看 [`requirements.txt`](requirements.txt) |
| Android Studio、JDK 21 | 編譯用。JDK 17～24 可以，但引導腳本只認 21；新版 Android Studio 內建的 Java 25 不行 |
| 語言模型（選配） | 回話用 Claude Code（`claude` 命令列工具），或 Anthropic 的 API 金鑰。講電話要 OpenAI 的金鑰，而且你的地區要在它的支援清單上 |
| 睡眠、步數（選配） | 三星判的睡眠，手機 App 自己讀得到，要先到 Health Connect 開權限。步數要另外裝一個第三方 App，叫 HC Webhook |

少了哪一樣，那一段就不會動。沒有三星帳號、只想試對錶講話的話，[`FOR-AI.md`](FOR-AI.md#no-samsung-sdk) 有兩個小檔可以先頂著，換掉就編得過。

## 想裝之前先看：最容易卡住的地方

照「最可能卡你」排：

1. **即時語音在有些地區不能用。** OpenAI 會回 `403 unsupported_country_region_territory`。先查[支援清單](https://developers.openai.com/api/docs/supported-countries)：OpenAI 寫明，在不支援的地區使用，帳號可能被停用。不在清單上，最安心的是換一家當地能用的即時語音，自己接；**那段程式不在這個倉庫**。
2. **沒有三星的感測器套件，手錶 App 編不過。** 可以先換成空殼，把講話那一段跑起來，之後再補套件。套件要自己下載，錶上還要開 Health Sensor 開發者模式，原因在[為什麼沒有一鍵安裝](#no-installer)。
3. **「一直聽、一直回」的程式沒有附。** 要自己寫一支每 2 秒問一次的；[`FOR-AI.md`](FOR-AI.md#talk-loop) 有一份可以直接用。
4. **Java 太新。** 新版 Android Studio 內建 Java 25，這裡的 Gradle（8.14.3）跑不動，換 JDK 21 就過。
5. **錶一直回「這個我會，可是剛剛那句我沒接好」。** `watch_brain.py` 有一條規矩：答應要做的事，要真的有程式去做，沒有就老實說沒接好。「能力表」上寫了這個倉庫沒有附的事，就會這樣。範例的 A、B 兩格預設是空的；你自己的程式多會一件事，才在 `config/brain.local.json` 加一行。
6. **問即時語音你自己的事，它可能跑去上網搜**，再把一個剛好同名的東西講得頭頭是道。在提示詞寫清楚：自己的事只照記憶回答，不知道就說不知道；外面的事才上網。
7. **幾個小坑。** 手錶第一次要走無線偵錯：錶要連 Wi-Fi，配對碼看著錶唸，位址之後會變。寫死在提示詞裡的「現在幾點」會過期，做法在 [`docs/realtime-voice.md`](docs/realtime-voice.md)。`claude -p` 出現 `OAuth session expired` 時，AI 自己登不了，要本人在終端機跑 `claude` 再打 `/login`。

你也卡住的話，歡迎照 [`chores-helper/stuck-log.md`](chores-helper/stuck-log.md) 的格式記下來。

<a id="install"></a>
## 怎麼裝

從這裡開始，是寫給你的 AI、或懂程式的朋友看的，會出現 adb、埠、日誌這些詞。圖示上的「阿寶」是作者替自己的 AI 取的名字，改成你自己的也可以。

1. **先把 [`FOR-AI.md`](FOR-AI.md) 丟給你的 AI。** 那一份是寫給 AI 看的：該先問你什麼、缺什麼就停在哪、哪些事不准做。
2. **看缺什麼。** 手機和手錶有一支引導腳本（Windows）。這一行只檢查，不編譯也不安裝：

   ```powershell
   powershell -ExecutionPolicy Bypass -File tools\setup_phone_watch.ps1 -CheckOnly
   ```

3. **裝手機。** 把 `-CheckOnly` 換成 `-PhoneOnly` 再跑一次。它會找 adb 和 Java 21（沒有就問你要不要裝）、編譯、安裝、代開能代開的權限。要你按的地方，會停下來說按哪裡；位置權限會先問過你。
4. **接電腦，手機一裝好就馬上做。** 照 [`docs/BUILD.md`](docs/BUILD.md#pc) 的第二節，把手機的鑰匙填進設定檔。**鑰匙只在手機第一次打開 App 時，往日誌裡印一次**，拖久了會被洗掉。
5. **裝手錶。** 換成 `-WatchOnly`。裝好等十分鐘，手機打開「阿寶」那個圖示，按「今天」，看得到心率，手錶到手機這一段就通了。
6. **一行一行試**，前一行通了再試下一行：

   ```powershell
   python bridge\watch_puller.py --once             # 找到手機，把今天的資料拿回來
   python bridge\call_phone.py --say "你好"         # 手錶震一下、顯示、唸出來
   python bridge\call_phone.py --said               # 你對手錶說過的話
   python bridge\call_phone.py --watch-diag status  # 問手錶：有沒有戴、電量、心率是幾秒前量的
   python bridge\最近身體.py                        # 最近三小時，一小時一行
   ```

7. 都通了，再[讓收集器一直跑](docs/DEVELOPMENT.md#keep-running)。

### 看起來都對，可是沒有反應？先看踩坑筆記

這一套最花時間的坑，幾乎都沒有錯誤訊息。[`docs/PITFALLS.md`](docs/PITFALLS.md) 最前面有一張照症狀找的表，每一條都寫了你會看到什麼、為什麼、怎麼修，也標明是證實過的，還是我們猜的。

<a id="data"></a>
## 資料去了哪裡

選配都沒開的時候，量到的資料只在你自己的手錶、手機、電腦之間走。沒有使用統計，也不會回報給作者。

**有三件事，什麼都沒開也會連出去：**

- 按麥克風講話時，那一句的聲音會交給裝置內建的語音辨識，多半會送到遠端的伺服器。
- 手錶和手機的藍牙斷了、兩邊又都有網路時，系統會改走 Google 的轉送。Google 說有端對端加密，App 關不掉。
- 打開手機 App 的首頁，會去 Google 拿一套中文字型。

**打開下面這些，就會多送出一些：**

| 你打開的 | 送出去的 | 給誰 | 怎麼關 |
|---|---|---|---|
| 回話的腦 | 你剛說的那句、過去兩小時每小時一行的身體摘要、你寫給它的記憶、設定檔裡的城市和經緯度 | Anthropic。你換成別家的模型，就是那一家 | 停掉那支程式 |
| 問天氣 | 設定檔裡的經緯度 | open-meteo.com | 填市中心，不要填住家 |
| 即時語音 | 通話的聲音，和寫進通行證的記憶 | OpenAI | 不要做通行證 |
| **雲端中轉站** | **每 5 分鐘自動一份**：心率、皮膚溫度、動作、有沒有戴、在不在家。給過權限的話，還有位置（準到大約十公尺）和正在用的 App。再加上你說的每一句話，和通話的內容 | 你自己架的那台 | **沒有單獨的開關**，只能清除手機 App 的資料 |

另外，手機和電腦之間走的是**沒有加密的 HTTP**，靠一把鑰匙擋人，只在自己信任的 Wi-Fi 用。完整的清單和關法在 [`docs/SECURITY.md`](docs/SECURITY.md)，打開任何一項之前先看。

<a id="use"></a>
## 用起來是什麼樣子

用文字說：在錶上按一下麥克風、開口說一句，錶會震一下，把回話顯示成一張卡片，同時唸出來。回話大約兩三句。

<p align="center">
  <img src="docs/img/features/say-card.png" width="600" alt="示意畫面：電腦上一行指令送出一句話，錶上跳出一張卡片，上面有用講的回它、再聽一次、收起三個鈕">
</p>
<p align="center"><sub>同一張卡片，從電腦用一行指令送過去的樣子（電腦照錶 App 裡的卡片版面畫的示意畫面，不是真錶拍的）。</sub></p>

它平常怎麼回、為什麼這樣回，[`docs/demo-conversation.md`](docs/demo-conversation.md) 有七段示範（人物和對話都是編的）。

<a id="see"></a>
### 看它動起來

阿寶台的短片「手錶八十一難」系列裡的六支，點縮圖會開 YouTube。片子裡是作者自己平常用的那一套，跟這個倉庫放出來的不完全一樣；哪些有放進來，以[最上面那張表](#have)為準。

<table>
<tr>
<td align="center" valign="top" width="16%"><a href="https://youtube.com/shorts/Ye3p--FHaF4"><img src="https://img.youtube.com/vi/Ye3p--FHaF4/hqdefault.jpg" width="150" alt="#3 我叫阿寶，不叫 Apple"></a><br><b>#3 我叫阿寶，不叫 Apple</b><br>喊它名字，它聽成 Apple</td>
<td align="center" valign="top" width="16%"><a href="https://youtube.com/shorts/5l3NI5tBY4c"><img src="https://img.youtube.com/vi/5l3NI5tBY4c/hqdefault.jpg" width="150" alt="#4 我想要聖誕的感覺"></a><br><b>#4 我想要聖誕的感覺</b><br>只講一種感覺，它自己幫燈配色</td>
<td align="center" valign="top" width="16%"><a href="https://youtube.com/shorts/Fq6YeMIie9Q"><img src="https://img.youtube.com/vi/Fq6YeMIie9Q/hqdefault.jpg" width="150" alt="#5 我想要浪漫的"></a><br><b>#5 我想要浪漫的</b><br>說「浪漫」，它把房間變成粉紅色</td>
<td align="center" valign="top" width="16%"><a href="https://youtube.com/shorts/QQr6hmxYeWA"><img src="https://img.youtube.com/vi/QQr6hmxYeWA/hqdefault.jpg" width="150" alt="#6 她在跟空氣打架"></a><br><b>#6 她在跟空氣打架</b><br>揮拳把它叫醒</td>
<td align="center" valign="top" width="16%"><a href="https://youtube.com/shorts/PC74iyvyFkA"><img src="https://img.youtube.com/vi/PC74iyvyFkA/hqdefault.jpg" width="150" alt="#7 我們沒有業配"></a><br><b>#7 我們沒有業配</b><br>一支錶裡有三個 AI</td>
<td align="center" valign="top" width="16%"><a href="https://youtube.com/shorts/Sdjb-czpzSw"><img src="https://img.youtube.com/vi/Sdjb-czpzSw/hqdefault.jpg" width="150" alt="#8 這次有幻覺的不是 AI"></a><br><b>#8 這次有幻覺的不是 AI</b><br>用講的就能計時提醒</td>
</tr>
</table>

#### 還在路上的兩樣

下面這兩樣是作者自己那一套裡天天在用的，**程式還沒放進這個倉庫**。先放畫面，讓你知道一支錶還能這樣用；哪些已經放進來，還是以[最上面那張表](#have)為準。

<table>
<tr>
<td align="center" valign="top" width="50%"><img src="docs/img/features/brush-coach.gif" width="260" alt="刷牙教練的動圖：錶面一區一區顯示現在刷哪裡，外圈是進度"><br><b>刷牙教練</b><br>一區一區唸現在刷哪裡，換地方會震，全程四分鐘</td>
<td align="center" valign="top" width="50%"><img src="docs/img/features/exercise-coach.gif" width="260" alt="帶操的動圖：錶面顯示現在做第幾個動作，外圈是進度"><br><b>帶操</b><br>說一聲「帶我做上半身」，它喊口令帶你做完五個動作</td>
</tr>
</table>

<sub>畫面是電腦重現的錶面，而且是快轉的；實際上錶會把口令唸出來。</sub>

## 錶面

倉庫裡有兩套節日錶面，都是 Watch Face Format（沒有程式碼，只有圖和一份 xml）：

- **聖誕**：三款包在一起，每個整點自己換一款，也可以在錶上固定看其中一款。
- **新年**：跨年前是一個包著的禮物盒，到了新年自己拆開，之後七隻貓一天一隻坐到前面。

兩套上面都有時間、日期、氣溫、電量，和兩個點擊區：一個打電話、一個說話。點擊開的是這個倉庫的錶 App，沒裝就沒有反應。有哪些會動、怎麼編、怎麼裝、在真錶上驗到哪，都在 [`docs/watchfaces.md`](docs/watchfaces.md)。**這個倉庫編出來的安裝檔還沒有裝到真錶上過。**

作者平常用的那一套（中間可以放自己的圖）沒有放進來。想從自己做的錶面直接打開通話，寫法在 [`docs/watch-call.md`](docs/watch-call.md#starting-a-call)。

七天的貓、聖誕三款、螢幕暗下來的樣子、電量和步數怎麼看，圖都在 [`docs/watchfaces.md`](docs/watchfaces.md)。

<a id="how"></a>
## 怎麼運作

<p align="center">
  <img src="docs/img/features/data-flow.png" width="600" alt="示意圖：手錶每 10 分鐘經藍牙把量到的資料送到手機，電腦每 10 分鐘經家裡的 Wi-Fi 向手機拿，電腦也能送一句話回錶上">
</p>
<p align="center"><sub>跟下面那張文字圖講的是同一件事，畫成圖（電腦畫的示意圖，不是實拍）。</sub></p>

```
手錶（Wear OS App）──藍牙──▶ 手機（Android App，小伺服器）──Wi-Fi──▶ 電腦（Python）
手錶 ◀──藍牙── 手機 ◀──Wi-Fi── 電腦：震一下／顯示字／唸出來

選配，不設定就不會連：
回話　　　電腦 ◀─網路─▶ 語言模型
講電話　　手錶 ◀─藍牙─▶ 手機 ◀─網路─▶ OpenAI 即時語音
出門說話　手機 ◀─網路─▶ 你自己架的中轉站 ◀─網路─▶ 電腦
```

- **收集**：手錶記心率、心跳間隔、皮膚溫度，還有每分鐘的動作量、環境光和氣壓，先存在錶上。手錶每 10 分鐘送一次到手機，電腦每 10 分鐘來拿一次，所以電腦看到的，平常會晚個十幾二十分鐘。
- **摘要**：`摘要層.py` 把一天幾萬筆壓成 24 行，一小時一行，每一行先寫「這一小時有幾分鐘算數」。
- **判斷**：`triage.py` 只回四種：正常、有點不對、要立刻確認、說不準。沒有資料算「說不準」，不算沒事。
- **考它自己**：收集器開著的時候，每 6 小時會跑一次 `canary.py`，故意餵編出來的異常，確認警報那一段真的還會叫。一直很安靜的時候，才分得出是真的沒事，還是它早就停了。
- **對講機**：錶上按一下、說一句，變成文字送到手機的 `/said`，電腦來拿。電腦用 `POST /say` 把一句話送回錶上。
- **回話的腦**：`bridge/watch_brain.py`。把你說的話、最近的身體摘要和你寫給它的記憶組成提示詞，去問語言模型。幾條規矩寫死在裡面：人說的話排在感測器前面、不知道就說不知道、真的做了才能說做了。名字、城市、它會做什麼，照 [`config/brain.example.json`](config/brain.example.json) 抄一份 `config/brain.local.json` 來改。示範對話在 [`docs/demo-conversation.md`](docs/demo-conversation.md)（人物和對話都是編的）。
- **講電話**：錶上的在 [`docs/watch-call.md`](docs/watch-call.md)，手機首頁「聊」的在 [`docs/realtime-voice.md`](docs/realtime-voice.md)。
- **幾樣順手的**：錶上「記一筆」的按鈕（不舒服、起床、運動⋯）、錄音在自己的電腦上轉成文字、[陪你數秒的卡片](CHANGELOG.md#timer-card)、開關一盞智慧燈的鈕。

<a id="hourly"></a>
<p align="center">
  <img src="docs/img/features/hourly-summary.png" width="560" alt="十個示範的小時，一小時一行：戴了幾分鐘、心率的低中高、動作量，和這一小時的結論（ok、flag、no_data、unknown、off、charging）">
</p>
<p align="center"><sub>「一小時一行」長這樣。數值是這個倉庫自己的摘要程式，從編出來的資料算的，全部是示範數字。「急不急」的四種答案畫在 <a href="docs/ARCHITECTURE.md#triage">docs/ARCHITECTURE.md</a>；三條說話的路、各缺哪一段，在<a href="docs/ARCHITECTURE.md#talk-routes">這裡</a>。</sub></p>

誰去找誰、走哪一道門，畫在 [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md)。

## 跟常見的「手環接 AI」差在哪

| | 常見做法 | 想做到的 | 這個倉庫現在 |
|---|---|---|---|
| 誰先開口 | 人打開 App 去問 AI | 手錶看到身體訊號，主動開口 | 還沒有 |
| 怎麼跟它說 | 在手機上打字 | 直接對手錶說話 | 有 |
| 它在哪裡回 | 聊天視窗 | 手錶上顯示，並唸出來 | 有 |
| 它憑什麼說 | 同步過的歷史資料 | 剛剛的身體狀況，加上你剛說的話 | 最近兩小時的摘要，加上你剛說的話 |
| 被糾正之後 | 沒有這一步 | 認錯、改口、記下來 | 人說的話優先，寫在提示詞裡。「記下來」還沒有 |

<a id="no-installer"></a>
## 為什麼沒有「一鍵安裝」

不是偷懶，是做不到，理由寫清楚讓你少走冤枉路：

- **三星的感測器套件不能公開散布給使用者。** 要讓一般人直接安裝，App 必須先向三星申請成為合作夥伴，把套件名稱與簽章登記進三星的系統並獲得批准（見三星官方文件 [How Samsung Health Sensor SDK verifies your app](https://developer.samsung.com/health/sensor/guide/app-verification.html)）。這是個人實驗，沒有申請。
- **開發者模式只給開發與測試用。** 三星明講它不是給 App 的使用者用的，所以這裡不轉貼開啟步驟，請自己讀[官方說明](https://developer.samsung.com/health/sensor/guide/developer-mode.html)。
- **它不是一個程式，是四塊接起來的**：手錶 App、手機 App、一台常開的電腦、你自己的語言模型帳號。每一塊都要自己準備。

所以這裡的定位是**參考實作**：給會寫程式的人（或帶著 AI 的人）讀、抄、改成自己的。

<a id="tested"></a>
## 只在這兩支錶上測過

| 錶 | 電池（抄自規格表，這一版沒有再查證） | 狀況 |
|---|---|---|
| 三星 Galaxy Watch5 Pro | 590 mAh | 之前的主力，大部分功能都在它上面長出來 |
| 三星 Galaxy Watch Ultra 2 | 800 mAh | 現在的主力 |

三星官方寫的支援範圍是「Galaxy Watch4 以後、Wear OS powered by Samsung」，但**我們只驗過上面兩支**，其他型號能不能跑不知道。別家的錶（Apple Watch、Pixel Watch、Garmin⋯）這套錶端程式不能用。

## 電池：實際戴起來是這樣

作者自己戴著量的，不是規格表。量法很粗：在上面兩支錶上戴了幾天，看電量掉多少來算，沒有用儀器，你的錶和用法不同就會不一樣：

- 一直收心率、心跳間隔、動作、皮膚溫度、環境光：**大約每小時 2%**。
- 「連續收」和「每 10 分鐘收一次」兩種模式，**耗電看不出差別**。
- 換算下來，戴 10 個小時大約用掉兩成，**每天都要找時間充電**。
- 想讓資料更即時，可以叫錶馬上送一輪：`python bridge\call_phone.py --watch-diag send_now`。作者試過每 5 分鐘叫一次，耗電也看不出差別。自動叫的那支沒有附。

## 還有幾件事先講

- **沒資料不等於沒事。** 藍牙斷線、錶沒戴、資料還在路上，長得都像「一片安靜」。整套程式最花力氣的地方就是分清楚這幾種。
- **藍牙和 Wi-Fi 在錶上會互相讓路。** 錶走藍牙時，電腦用 adb 連不上，這不是壞掉。
- **螢幕一暗，App 就可能被凍結。** 錶不是小手機，要另外安排才會一直收。
- **會花錢的只有語言模型**：回話的腦、即時語音，還有 [`chores-helper/`](chores-helper/README.md) 的錶上問答（預設一天最多 50 句）。中轉站或 `chores-helper` 的信箱放在雲端的話，再加上那台主機的錢。

## 想知道更多，看哪一頁

| 想知道 | 看 |
|---|---|
| 看起來都對卻不動、編譯過不了、資料停了 | [`docs/PITFALLS.md`](docs/PITFALLS.md) |
| 誰去找誰、每一道門做什麼 | [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) |
| 一步一步編譯、設定檔放哪裡 | [`docs/BUILD.md`](docs/BUILD.md) |
| 想改程式，從哪裡看起；怎麼讓它一直跑 | [`docs/DEVELOPMENT.md`](docs/DEVELOPMENT.md) |
| 什麼會離開你的裝置、怎麼關 | [`docs/SECURITY.md`](docs/SECURITY.md) |
| 資料夠不夠多才能下結論、HRV 怎麼算才不會錯 | [`docs/DATA-QUALITY.md`](docs/DATA-QUALITY.md) |
| 對著錶講電話、手機首頁的「聊」 | [`docs/watch-call.md`](docs/watch-call.md)、[`docs/realtime-voice.md`](docs/realtime-voice.md) |
| 它平常會怎麼回話，為什麼這樣回 | [`docs/demo-conversation.md`](docs/demo-conversation.md) |
| 不插線，走藍牙更新手錶的 App | [`docs/bluetooth-update.md`](docs/bluetooth-update.md) |
| 改成自己的之後想公開，要先檢查什麼 | [`docs/RELEASE.md`](docs/RELEASE.md) |

## 測試

```powershell
python tools\run_tests.py                # 電腦端，兩到四分鐘。選配的套件沒裝，會說少了哪些
python tools\run_app_tests.py --build    # 手機和手錶的 App，要先準備好編譯要的東西
```

結束碼 0 才是全過；2 是缺了東西、有的沒跑到，缺什麼會講。**不要用 `gradlew test`**：這裡的測試它一條都不會跑，卻照樣顯示成功。測試資料全部是編的，也不會碰到你的手機、手錶和設定。

## 更新紀錄

現在是手錶 1.41.1、手機 0.66.1。這一版沒有新功能，修的是看起來好好的、其實悄悄壞掉的地方，**還沒在真的手機和手錶上驗過**。

**已經裝過舊版的人，建議更新。** 舊版的電腦端有機會把設定檔裡的鑰匙弄丟，`chores-helper` 有機會把任務本清空，兩種都沒有錯誤訊息。升級之前先看 [`CHANGELOG.md`](CHANGELOG.md) 最前面那三件事。

## 目錄

```
watch-app/        手錶（wear/）和手機（mobile/）的 App，package 是 com.example.watchbridge
bridge/           電腦端 Python：收集、摘要、判斷、對講機、回話的腦、診斷工具，和它們的測試
chores-helper/    家務派工：獨立的小工具，有自己的 App、信箱伺服器和說明書
docs/             上面那張表的每一頁
config/           設定檔範本（真正的設定不進版控）
tools/            跑測試、推出去之前的檢查、手機和手錶的引導安裝
requirements.txt  電腦端用得到的 Python 套件，每一個都寫了沒裝會怎樣
FOR-AI.md         給你的 AI 看的安裝說明
CHANGELOG.md      改了什麼、為什麼、怎麼確認的
```

`bridge/` 裡還有一些中文檔名。

**不在這個倉庫裡，以後也不會有的**：任何人的生理資料、個人紀錄、手機快照、記憶檔、三星 SDK、任何真實的設定值。

## 授權

MIT（見 [`LICENSE`](LICENSE)）。拿去改、拿去用，不用問；出了事自己負責。
