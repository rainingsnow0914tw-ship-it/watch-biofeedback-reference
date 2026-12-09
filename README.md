# 手錶生理資料 AI 判讀 ／ Watch Biofeedback → AI Companion

> **這不是產品，是一個人的實驗。** 這套程式是為作者自己的三星 Galaxy Watch（Wear OS）、自己的 Android 手機、一台常開的 Windows 電腦寫的。別的手錶、別的手機、別的作業系統**未必能用**，作者沒有測過。**請不要為了它去買任何裝置。**
>
> 它讀的是皮膚溫度、心率、心跳間隔、動作量這些訊號，**不是醫療器材，不做任何診斷**，沒有任何臨床驗證。它判斷「不對勁」的方式還在實驗（影子模式），會漏、會錯。
>
> 程式碼照原樣分享。拿去改成你自己的，歡迎；出了事請自己負責。

> **想一分鐘就試到？** 「腦」那一層已經抽成獨立的 B 版，不用手錶、不用金鑰就能玩：[watch-companion-brain](https://github.com/rainingsnow0914tw-ship-it/watch-companion-brain)。這個倉庫（A 版）是三星手錶整套的參考實作。

> **🧺 chores-helper：家務派工（[`chores-helper/`](chores-helper/)）**：獨立的小工具，不用三星 SDK、不收身體資料。電腦記住家務、推到做事的人手機和三星錶上，按 ✅／🙅＋理由／⏰，回答原話轉告。一步一步的安裝說明在 [`chores-helper/README.md`](chores-helper/README.md)。

## ⚠ 想裝之前先看：第一位路人試裝卡住的地方（2026-12-09）

第一位路人（Galaxy S24＋Galaxy Watch5 Pro、Windows 11、Python 3.13，帶著 Claude Code）照這個倉庫裝了大約五個小時，最後裝起來了。他說：「一般路人應該弄不起來。」下面是他卡住、而這份 README 原本**沒寫到或寫得不夠清楚**的地方，照「最可能卡你」排：

1. **即時語音在某些地區不能用。** OpenAI Realtime 會回 `403 unsupported_country`（他在澳門遇到）。兩條路：從 OpenAI 支援的地區連線；或改走 **Google Vertex AI 的 Gemini Live**（例如 `gemini-live-2.5-flash-native-audio`），自己架一個小中轉站（他用 Cloud Run）讓手機連過去。他走第二條，已經能通；**那段程式不在這個倉庫**。
   - 他另外遇到兩個坑：中文逐字稿字跟字之間有空格，偶爾被誤判成別的語言（空格去掉就好多了）；記憶包裡寫死的「現在幾點」會過期，要在**每通電話開始時**填當下時間，或叫模型自己去查時間。
2. **沒有三星的感測器套件，手錶 App 編不過。** 套件（`.aar`）依授權不能放進這個倉庫，要自己用三星帳號到 [三星開發者網站（Samsung Health Sensor SDK）](https://developer.samsung.com/health/sensor) 下載，放進 `watch-app/wear/libs/`；錶上要開 Health Sensor 開發者模式（見下面「為什麼沒有一鍵安裝」的官方連結）。只想先試「對錶講話」、不讀身體數據的話，可以把 `SamsungSensors.kt` 換成什麼都不做的空殼（他就是這樣先跑起來的）。
3. **倉庫沒附「一直聽、一直回」的常駐程式。** 收送管線和回話的腦都在，但「讀手機 `/said` → 交給 `watch_brain.py` → `POST /say` 回錶上」這個迴圈要自己寫（見「腦：放了一部分」）。他請 AI 寫了一支每 2 秒問一次的小程式就跑起來了。
4. **編譯要 JDK 21。** 新版 Android Studio 內建的 Java 25 跑不動這裡的 Gradle（8.14.3）。換 JDK 21 就過。
5. **錶回「沒接好、請重講」：** `watch_brain.py` 的規則要求「交代要做的事」時回話要附一個動作區塊，沒附就退回這句。如果你的電腦端不做那些動作，把這條規則改寬，或讓「交代電腦的事」一律回「收到」。
6. **即時語音問你自己的專案，它可能跑去上網搜**（他問自己的計畫，被答成一部電視劇）。在提示詞寫清楚：自己的事只照記憶回答，不知道就說不知道；外面的事才上網。
7. 其他小坑：當時資料夾還是中文名（手錶app、穿戴橋接），他預防性改成英文才建，沒驗證不改會不會壞（2026-12-09 起倉庫已經改成英文路徑 `watch-app/`、`bridge/`、`chores-helper/`）；錶的 adb 要走無線偵錯，錶要連 Wi-Fi、配對碼要看錶唸，錶的 IP 之後會變；`claude -p` 出現 `OAuth session expired` 時 AI 自己登不了，要本人在終端機跑 `claude` 再 `/login`。

**手機＋錶這一半有引導腳本了（Windows）**：`powershell -ExecutionPolicy Bypass -File tools\setup_phone_watch.ps1`。它會找 adb、找 Java 21（沒有就幫你用 winget 裝）、寫好 `local.properties`、檢查三星套件、用 `gradlew` 編譯、裝到手機和錶、代開能代開的權限；要你按的地方（允許 USB 偵錯、錶的配對碼）會停下來說按哪裡。先跑 `-CheckOnly` 只檢查不安裝。電腦端（`bridge/`）還是照下面說明自己接。

他最想改的一句話已經放在第 1 條。還有卡住的地方，歡迎照 [`chores-helper/stuck-log.md`](chores-helper/stuck-log.md) 的格式記下來。

## 先看 85 秒

[![示範影片封面](docs/demo/cover.png)](docs/demo/demo-short-85s.mp4)

- 短版（85 秒，中英字幕）：[`docs/demo/demo-short-85s.mp4`](docs/demo/demo-short-85s.mp4)
- 完整版（5 分鐘，8 幕）：[`docs/demo/demo-full-5min.mp4`](docs/demo/demo-full-5min.mp4)

畫面是直接錄手錶螢幕，聲音是手錶自己唸出來的。台詞改寫自作者和手錶真的發生過的對話。

## 真人實測（沒有劇本）

作者把錶戴在手上，一鏡到底考它：你怎麼知道我有點外賣？如果我騙你，你怎麼驗證？
它的回答不是寫好的台詞，是當場看著身體訊號和她說過的話回的。只剪掉等待的空白。

[`docs/demo/demo-real-unscripted.mp4`](docs/demo/demo-real-unscripted.mp4)（2 分 10 秒，中英字幕）

| 她按一下、開口說 | 它回話（顯示＋唸出來） |
|---|---|
| ![手錶正在聽](docs/demo/watch-on-wrist.png) | ![手錶正在回話](docs/demo/watch-talking.png) |

## 錶面

平常的錶面長這樣：時間、日期、溫度、步數、一顆麥克風鈕，中間放自己喜歡的照片（這裡是作者的貓）。錶面模組之後會放進來，照片的位置可以換成你自己的。

<img src="docs/demo/watchface-screenshot.png" width="300" alt="貓咪錶面">

## 跟常見的「手環接 AI」差在哪

| | 常見做法 | 這個專案 |
|---|---|---|
| 誰先開口 | 人打開 App 去問 AI | 手錶看到身體訊號，主動開口 |
| 怎麼跟它說 | 在手機上打字 | 直接對手錶說話 |
| 它在哪裡回 | 聊天視窗 | 手錶上顯示，並唸出來 |
| 它憑什麼說 | 同步過的歷史資料 | 幾分鐘內的心率、皮膚溫度、動作、光，加上你剛說過的話 |
| 被糾正之後 | 沒有這一步 | 認錯、改口、記下來 |

它開口時要講得出證據（「手機這小時亮了 25 分鐘，你的手卻幾乎沒動」），而不是只丟一句「該休息了」。

## 這是什麼

一個非工程師在 2026 年 8～11 月，跟自己的 AI 一起做出來的東西：

```
手錶（Wear OS app）──藍牙──▶ 手機（Android app，小伺服器）──Wi-Fi──▶ 電腦（Python 收集器＋摘要＋判讀）
手錶 ◀──藍牙── 手機 ◀──Wi-Fi── 電腦：震一下／顯示字／唸出來
```

- **收集**：手錶每秒收心率與心跳間隔、每分鐘動作量、皮膚溫度，存在錶上，走藍牙送到手機；電腦每 10 分鐘拉回來。三星 Health Connect 的睡眠、步數另一條線。
- **判斷**：電腦端摘要層（每小時一筆：涵蓋率、心率上下界、動作、溫差）＋ triage（急／不急），全程「沒資料≠沒事」。
- **對講機（錶端與手機端）**：錶上按一下、說一句 → 錶自己轉成文字 → 手機 `/said` → 電腦；電腦用 `POST /say` 把一句話送回錶上顯示、唸出來。
- **陽性對照**：`canary.py` 定期故意餵一筆異常，確認判讀層真的會抓，避免「零誤報」其實是「根本沒在跑」。

## 腦：放了一部分（老實說）

作者電腦上的「腦」有兩塊：

- **回話的那顆**：已經放進來了，在 `bridge/watch_brain.py`。它負責把你說的話、當下的身體線索、今天的事實組成提示詞，呼叫 LLM，再把回話整理乾淨。規矩（講證據、做了才能說做了、能做的承認不能做的說不能）都在裡面。設定範例在 `config/brain.example.json`，示範對話在 `docs/demo-conversation.md`（人物是虛構的）。
- **常駐的事件哨兵**（決定什麼時候主動開口、催睡、叫起床、查證）：**這一版還沒放**。它和作者的作息、私人設定綁得很緊，正在一段一段改寫成不帶個人細節的版本，改好會補上。

所以現在的狀態是：錶 ↔ 手機 ↔ 電腦的收送管線完整，回話的腦可以接上去用；「什麼時候主動開口」那一層要先自己寫，或等後續更新。

## 跑起來需要什麼

| 需要 | 說明 |
|---|---|
| 三星 Galaxy Watch（Wear OS）＋**三星 Health Sensor SDK** | SDK 授權禁止再散布，要自己向三星申請，放到 `watch-app/wear/libs/`；錶要開 Health Sensor 開發者模式 |
| Android 手機 | 裝 `watch-app/mobile`，另需第三方 Health Connect 橋接（或自己接 Health Connect）；健康權限要逐項授 |
| 一台常開的 Windows 電腦、跟手機同一個 Wi-Fi | `bridge/` 的收集器掛在啟動資料夾 |
| 你自己的回話程式（選配） | 見上一節 |

沒有上述任何一項，對應的那段就不會動。這不是「下載就能跑」的東西，是**可以讀、可以抄、可以改成你自己的**東西。

## 為什麼沒有「一鍵安裝」

不是偷懶，是做不到，理由寫清楚讓你少走冤枉路：

- **三星的感測器套件不能公開散布給使用者。** 要讓一般人直接安裝，app 必須先向三星申請成為合作夥伴、把套件名稱與簽章登記進三星的系統並獲得批准（見三星官方文件 [How Samsung Health Sensor SDK verifies your app](https://developer.samsung.com/health/sensor/guide/app-verification.html)）。這是個人實驗，沒有申請。
- **開發者模式只給開發與測試用。** 三星明講它不是給 app 使用者用的，所以這裡不轉貼開啟步驟，請自己讀 [官方說明](https://developer.samsung.com/health/sensor/guide/developer-mode.html)。
- **套件本身（.aar）依授權不能放進這個倉庫**，要自己到三星開發者網站下載。
- **它不是一個程式，是四塊接起來的**：手錶 app、手機 app、一台常開的電腦、你自己的 LLM API 金鑰。每一塊都要自己準備。

所以這個倉庫的定位是**參考實作**：給會寫程式的人（或帶著 AI 的人）讀、抄、改成自己的。

## 只在這兩支錶上測過

| 錶 | 電池 | 狀況 |
|---|---|---|
| 三星 Galaxy Watch5 Pro | 590 mAh | 8～10 月的主力，全部功能都在它上面長出來 |
| 三星 Galaxy Watch Ultra 2 | 800 mAh | 11 月起的主力 |

三星官方寫的支援範圍是「Galaxy Watch4 以後、Wear OS powered by Samsung」，但**我們只驗過上面兩支**，其他型號能不能跑不知道。模擬器不支援，一定要實體錶。別家的錶（Apple Watch、Pixel Watch、Garmin⋯）這套錶端程式不能用。

> 各家手錶能拿到哪些原始訊號、開放到什麼程度：這一段作者做過功課，但還沒有整理成一份查證過來源的表，**寧可先空著也不憑印象寫**。整理好會補在 `docs/`。

## 電池：實際戴起來是這樣

以下是作者自己戴的實測，不是規格表：

- 常駐收心率、心跳間隔、動作、皮膚溫度、環境光：**大約每小時 2%**（幾天的數字落在 1.7%～2.4%）。
- 「連續收」和「每 10 分鐘收一次」兩種模式，**耗電看不出差別**。
- 為了讓資料幾乎即時（電腦每 5 分鐘叫錶送一次），前後量到的都是約 2.3%／小時。
- 換算下來一天戴 16 小時大約用掉三分之一，**每天都要找時間充電**；我們的做法是洗澡時放充電座。
- 已知的坑：錶在充電座上時量不到人，程式必須知道「在充電」，否則會把充電當成「她靜止不動」。

## 還有幾件事先講

- **不是醫療器材。** 不診斷、沒有臨床驗證。
- **沒資料不等於沒事。** 藍牙斷線、錶沒戴、資料還在路上，長得都像「一片安靜」。整套程式最花力氣的地方是分清楚這幾種。
- **藍牙和 Wi-Fi 在錶上會互相讓路**，錶走藍牙時電腦用 adb 連不上，這不是壞掉。
- **螢幕一暗 app 就可能被凍結**，錶不是小手機。
- **花錢的地方只有 LLM API**，其餘都在自己的裝置上跑；生理資料不離開你的電腦，除了你自己送給 LLM 的那幾行摘要。

## 更新紀錄

- **2026-12-10　主錶不再限定 Ultra**（The main watch no longer has to be an "Ultra"）：第一位試裝的人回報——手機 App 以前寫死「名字有 Ultra 才是主錶」，別款錶的資料全存到 `日期_型號.jsonl`，電腦只拿 `日期.jsonl`，判讀層整天沒資料、而且沒有任何錯誤。現在：全新手機上唯一的那支錶自動當主錶並記住（`MainWatchPolicy.kt`）；`/day` 也收 `日期_錶名`（有路徑檢查）；`watch_puller.py` 找不到主檔時改拉當天最大的檔並明說。手機 App 0.64。**還沒在非 Ultra 的真錶上驗過。**
- **2026-12-10　通話畫面的寵物有玩具了**（Pets with toys on the call screen）：柴犬追網球、小貓慢慢走去叼小魚吃掉；寵物檔多了 `toy`、`speed`、`head_left`。倉庫附灰藍小貓和柴犬兩隻，格式見 [`docs/watch-call.md`](docs/watch-call.md)。錶 App code137。
- **2026-12-09　錶上講電話**（Talk to your AI on the watch — speak, listen, interrupt）：對著錶講、錶的喇叭直接回答、可以插話。錶只當話筒（藍牙串流 16kHz 聲音到手機），手機開 OpenAI 即時語音。實測一通 4 分 23 秒：講完到聽到回答約 2 秒、藍牙沒斷、沒有回音。通話畫面有一隻會亂走的像素寵物，**換一個 json 檔就能放你自己的**。怎麼做、踩過的坑（通行證只能用一次、通話音量每個出口各記一份）、量到的數字：[`docs/watch-call.md`](docs/watch-call.md)。同一版：要按「安裝」時錶會用專屬節奏強震＋響兩聲（`UpdateService.kt`）。這一版只在作者的錶上跑過。
- **2026-12-10　手機通話不再因為螢幕關掉而斷；手機＋錶引導安裝腳本**：手機 App 0.65 通話中讓螢幕保持亮著（調暗到 8%），掛斷恢復；斷線時畫面會說「通話斷線了」，不再一直寫在聽。新增 `tools/setup_phone_watch.ps1` 和 `watch-app/gradlew`（以前沒附 Gradle wrapper，要自己裝 Gradle）。
- **2026-12-09　路徑改成英文**（Paths are now English）：`手錶app/` → `watch-app/`、`穿戴橋接/` → `bridge/`、`司機先生專用/` → `chores-helper/`；README 點到的檔也一起改（`watch_brain.py`、`call_phone.py`、`install_watch.sh`、`docs/demo-conversation.md`、`docs/realtime-voice.md`、`docs/bluetooth-update.md`、`chores-helper/stuck-log.md`）。內容沒變，測試改前改後一樣全過，錶與手機 App 從英文路徑編譯過。`bridge/` 底下其他中文檔名之後分批改。
- **2026-12-09　錶 App code130：陪數卡**（A count-along card on the watch）：電腦送一張卡 `card = "timer:<秒>:<動作>"`，錶上出「▶ 開始」；按下去每 10 秒短震一下、最後 3 秒每秒震、時間到長震兩下，並自動回報「<動作>做完了（錶陪數 N 秒）」；中途收起會回報做到幾秒。作者實際用它陪做橋式，覺得「好像有人陪著一起做」。同版也帶上情境圖：卡片最上面放一張會眨眼、會翻頁的阿寶小圖（運動、上課、關燈、看錶…八種）。程式在 `watch-app/wear/.../Talk.kt` 的 `SayCardActivity`。
- **2026-12-09　設計筆記（電腦端，這些程式還不在倉庫裡）**（Design notes; the PC-side code for these isn't released yet）：
  - **下大雨就讓人自然醒**：叫醒前先讀官方的暴雨警告；紅色或黑色警告生效中、而且當天行事曆沒有重要的約，就跳過這天的叫醒，而且**不送任何「今天不叫你了」的通知**（那則通知本身就會把人吵醒）。查不到警告或讀不到行事曆，一律照常叫。
  - **睡眠日記用講的**：早上隨口說一句「昨晚好冷，一直醒」，就記進那晚的紀錄，並粗分原因（冷、熱、做夢、貓、心裡掛著事…），久了看得出規律；醒來後幾小時內，阿寶會找個自然的時機問一次睡得怎樣。
  - **說「我要睡了」時順便講天氣**：讀氣象預報，今晚明顯變冷就提醒把毯子鋪好；隔天回暖就提醒拿掉一層。沒變化就不講。
  - **洗澡前先攔一下做運動**：說要去洗澡時，阿寶先說「等一下，先做 N 秒橋式再去洗」，並送上面那張陪數卡；做完問一句輕不輕鬆，輕鬆就下次多 30 秒、太累就少 30 秒（1～3 分鐘之間調）。

- **2026-12-09　第一位路人試裝**：補上「想裝之前先看」一節（即時語音地區限制與 Google 走法、三星套件編不過、沒附常駐迴圈、JDK 21、錶腦退回句、自家專案別上網搜）。只改說明，程式沒動。
- **出國實測（下半場）**：同一趟旅行後半段又撞出七個：旅館網段跟家裡撞號被當成回家、同一個 Wi-Fi 卻互相連不到（用戶端隔離）、台詞裡手寫的鐘點過期、關鍵字觸發改成把做得到的事交給模型選、給事實不給鐵律、語音辨識錯字要回推、開著 VPN 時備份照樣吃漫遊流量。同一份筆記的第 7～13 條：[出國實測筆記](https://github.com/rainingsnow0914tw-ship-it/watch-companion-brain/blob/main/docs/%E5%87%BA%E5%9C%8B%E5%AF%A6%E6%B8%AC%E7%AD%86%E8%A8%98.md)。這裡的參考實作還沒有跟上這些修正。
- **出國實測**：帶著它出國幾天，撞出六個在家測不到的問題（腦看不到錶面的時間、「看不到」被當成「在家」、給了工具卻沒用……）。筆記和通用修法放在 B 版：[出國實測筆記](https://github.com/rainingsnow0914tw-ship-it/watch-companion-brain/blob/main/docs/%E5%87%BA%E5%9C%8B%E5%AF%A6%E6%B8%AC%E7%AD%86%E8%A8%98.md)。這個倉庫的手機 App 還沒同步「回報時區與位置」那一版。
- **2026-11-12（下午）　資料又卡住，這次是錶端**：隔了半天同樣的症狀再來一次，手機回頭掃卻說「沒有漏收的」。原因是手錶帳上有幾十塊「殭屍」項目：手錶以為還在排隊，手機那邊其實沒有（藍牙斷線重連多次後兩邊對不上），一直佔著佇列名額。修法在錶端 `WearSender`：佇列滿了超過 10 分鐘而且手機就在旁邊，就清掉自己放的項目、把進度倒回最早那一塊重送（手機照位移寫檔，重送無害）。裝上去十分鐘後，錶在三分鐘內補送了五百多萬位元組，資料全數補齊。上午那個手機端的修法只治了一半。
- **2026-11-12　修「資料卡住」**：上架隔天，作者帶著錶和手機出門吃飯，回來後手錶的資料停了五個小時。原因是手機只在資料「剛送到的那一刻」收件，錯過的幾塊沒人回頭收，而手錶佇列滿了就不再送新的，兩邊互等；重開手錶和 app 都沒用。修法：手機端加 `WearReceiver.sweep()`（服務啟動時、偵測到卡住時回頭掃一遍），並開一個 `/sweep` 端點讓電腦可以主動叫。資料沒有遺失，掃完就全數補回。這種問題只有每天真的戴著才遇得到。

## 目錄

```
watch-app/       Wear OS（wear/）與手機（mobile/）原始碼，package 為 com.example.watchbridge
bridge/          電腦端 Python：收集、摘要、判讀、對講機管線、診斷工具、回歸測試
docs/            架構、建置、資料品質、安全界線、發布
config/         設定檔範本（真正的設定不進版控）
tools/          離線驗證與隱私檢查
```

## 不在這個倉庫裡的

作者的生理資料、日記、事件紀錄、手機快照、腦與記憶檔、三星 SDK、任何真實設定值。永遠不會在。

## 想裝？先把 `FOR-AI.md` 丟給你的 AI

`FOR-AI.md` 是寫給 AI 助手看的：該先問你什麼、缺什麼就停在哪、裝的順序、哪些事不准做。

## 授權

MIT（見 `LICENSE`）。拿去改、拿去用，不用問；出了事自己負責。

---

*English summary*: A non-engineer's experiment (Aug–Nov 2026) connecting a Samsung Galaxy Watch (Wear OS) → Android phone → always-on Windows PC. The watch streams HR/IBI/skin-temp/motion; the PC summarises hourly and triages; a push-to-talk pipe carries one sentence from the watch to the PC and one sentence back. The author's LLM "brain", sentinel and memory are **not** included — wire in your own. Reference implementation only: not a product, not a medical device, tested on one person's devices.
