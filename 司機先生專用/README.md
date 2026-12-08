# 🚗 司機先生專用：🧺 家務派工 ／ Chores: a household memory that nags so people don't have to

> **為什麼叫「司機先生專用」**：作者家裡「司機先生」是負責跑腿、做家務的那一位，這是為他寫的。現在放上來請他**當一個路過的遊客**，自己帶著他的 AI 從零裝起來，看看這份說明別人照著做能不能成功。你不是司機先生也能用，把「他」換成你家做事的人就好。

> **生活小事一直「要記得」是心智負擔。** 誰忘了、誰催了，兩個人都不舒服。
> 這個小工具讓電腦記、電腦叫、電腦把回答原話轉告；做事的人只要在手機或手錶上按 **✅ 好了／🙅 做不到（講理由）／⏰ 晚點**。

這個資料夾跟倉庫其他部分**完全獨立**：不需要三星 SDK、不收任何身體資料、不用這個倉庫的其他程式。

> English: three small pieces. A mailbox server (Flask), a dispatcher on your PC (Python standard library), and an Android app on the worker's phone. A paired Galaxy Watch mirrors the notification, buttons included. Steps below are in Chinese; the commands are the same in any language.

---

## 它長什麼樣

```
  你的電腦                         信箱（server/）                  做事的人的手機（app/）
  dispatcher/chores.py  ──派工──▶  /chores        ◀──一直等著（長輪詢）──「家務派工」App
   記下、到點叫、沒打勾再叫          只是信箱，不做判斷                    跳通知：✅ 🙅 ⏰
        ▲                                                            │  （有配對三星錶 → 錶上也跳、也能按）
        └──────── 收回答、原話告訴你 ◀── /chores/answers ◀── 他按了 ──┘
```

- **兩把鑰匙（＋一把選配）**：電腦一把、手機一把，互相打不開對方的門。手機那把就算被別人拿到，也派不了工、看不到回答。
  想讓家人用他們自己的系統派工給你，可以再發一把**只能投遞**的鑰匙（見「讓家人／別人派工給你」）。
- **它不收任何東西**：App 只有 6 個權限（網路、通知、前景服務×2、開機啟動、跳出大卡片）。沒有定位、沒有麥克風、沒有讀別的 App。
- **睡覺不叫**：預設 00:00–09:00 不叫（`dispatcher/config.json` 的 `quiet` 可以改）。
- **語氣中性**：不跟做事的人說「有人在等」，也不跟派工的人說「他又沒做」。

## 實話先講

- **這不是上架的 App，是原始碼。** 要自己編譯、自己裝到手機。下面有一步一步的步驟。
- **驗過的**：2026-12-09 第一位路人（三星手機＋Galaxy Watch、Windows 桌機、他自己的 AI）照路線 A 從零裝到收到「喝水」，花了 30 分鐘。他卡住的地方都改進這一版了（見最下面「改版紀錄」）。另外有自動測試 `test_chores.py`（真的起信箱、真的走 HTTP）。
- **還沒驗過的**：這一版（0.2）的改動——跳出大卡片、🙅 先選理由、「已送出」回條、長輪詢——編譯過、測試過，**還沒在真的手機和錶上重試**。只在三星上試過，別的 Android 手機沒試。
- **「從零照著這份裝」這條路，還沒有路人走完過。** 你可能就是第一個。卡住的地方請填 [`卡住紀錄表.md`](卡住紀錄表.md)，那正是我們想知道的。
- **手機睡著時，檢查信箱可能被系統延後**（Android 的省電）。第 6 步會叫你把電池設成「不受限制」。
- **錶上**：手機通知的按鈕會鏡像到 Galaxy Watch，第一位路人在錶上按過 ✅ 🙅。**錶沒戴在手上不會震**（三星的手腕偵測）。

---

## 你需要

| 東西 | 為什麼 | 沒有的話 |
|---|---|---|
| 一支 **Android 手機**（Android 11 以上；作者用三星 Galaxy） | 裝 App、收通知 | 沒辦法，停 |
| 一條能**傳資料**的 USB 線 | 第一次把 App 裝進手機 | 有些線只能充電，換一條 |
| 一台**電腦**（Windows／Mac／Linux）＋ **Python 3.10 以上** | 跑派工和信箱 | 沒辦法，停 |
| **Android Studio**（免費） | 把 App 編譯、裝到手機 | 沒辦法，停 |
| 一支 **三星 Galaxy Watch**（選配） | 錶上跳通知、錶上按 | 沒有也能用，通知只在手機 |
| 你的 AI 助手（選配，推薦） | 卡住時問它；可以把 [`FOR-AI.md`](FOR-AI.md) 丟給它 | — |

**花錢嗎？** 路線 A 完全不用。路線 B（Cloud Run）要一個 Google Cloud 帳號、要綁信用卡；這個信箱的流量遠低於免費額度，但「免費額度」是 Google 定的，請自己看清楚。

## 兩條路，先走 A

| | 路線 A：信箱跑在你家電腦 | 路線 B：信箱放 Google Cloud Run |
|---|---|---|
| 難度 | 簡單，大約 30–60 分鐘（大半在等 Android Studio 下載） | 多 15 分鐘，要 Google Cloud 帳號 |
| 手機出門 | **收不到**（手機要跟電腦在同一個 Wi-Fi） | 收得到 |
| 電腦關機 | 收不到 | 已派出的通知照樣能按；但新的提醒、再叫一次要等電腦開著 |

**先走 A 收到第一件「喝水」，確定整條路通了，再考慮 B。**

---

## 路線 A：從零到收到第一件「喝水」

### 第 1 步｜把這個倉庫抓到電腦

GitHub 頁面右上角綠色 **Code** → **Download ZIP** → 解壓縮。（會用 git 的話 `git clone` 也行。）
下面說的 `司機先生專用/` 就是解壓縮後裡面的 `司機先生專用` 資料夾。

**⚠ 放的位置最好全英文**（例如 `C:\chores-test\`）。這個資料夾本身叫「司機先生專用」是中文，作者的電腦上照樣編得過；你那邊 Android Studio 如果因為路徑編譯失敗，就把 `app` 資料夾搬到 `C:\chores-app\` 再開（見「卡住了」）。

### 第 2 步｜裝 Python 套件

打開終端機（Windows：開始選單搜尋 **PowerShell**），進到 `司機先生專用` 資料夾：

```text
cd C:\chores-test\watch-biofeedback-reference-main\司機先生專用
pip install -r server/requirements.txt
```

✅ 成功：最後一行有 `Successfully installed flask …`（或 `Requirement already satisfied`）。
❌ `pip` 找不到 → Python 沒裝好，或裝的時候沒勾「Add to PATH」。重裝 Python 並勾起來。

（想先確定程式本身沒壞，可以跑 `python test_chores.py`，最後一行要是 `56 過、0 沒過`。）

**Mac／Linux**：下面所有的 `python` 換成 `python3`、`pip` 換成 `pip3`。

### 第 3 步｜找到電腦的區網 IP，產生鑰匙

Windows：終端機打 `ipconfig`，找**連到家裡路由器**的那一段（筆電多半是 **Wi-Fi**，桌機插網路線的是 **乙太網路**）的 **IPv4 位址**，像 `192.168.0.23`。
開著 VPN 的話會多出一段 VPN 的位址，不要用那個；通常是 `192.168.` 或 `10.` 開頭、跟手機 Wi-Fi 詳細資訊裡的 IP 前三段一樣的那個。
（Mac：系統設定 → Wi-Fi → 詳細資訊 → IP 位址。）

把下面的 `192.168.0.23` 換成你的：

```text
python dispatcher/chores.py init --url http://192.168.0.23:8080
```

✅ 成功：印出「手機 App 要貼的兩樣」——一行**網址**、一行**鑰匙**。先別關這個視窗，第 5 步要用。
這兩樣也存在 `dispatcher/config.json`。**這個檔不要傳給別人、不要上傳到任何地方**（`.gitignore` 已經擋著）。

### 第 4 步｜開信箱

**另開一個**終端機視窗，一樣進到 `司機先生專用` 資料夾：

```text
python server/main.py --config dispatcher/config.json
```

✅ 成功：`🧺 家務信箱開著：http://0.0.0.0:8080`。這個視窗**不要關**，關了信箱就關了。
⚠ Windows 跳出「Windows 防火牆已封鎖部分功能」→ 勾 **私人網路**、按 **允許**。沒按到的話手機會連不上（見下面「卡住了」）。

**用手機確認看得到信箱**：手機連同一個 Wi-Fi，打開瀏覽器，網址列打 `http://192.168.0.23:8080/health`（換成你的 IP）。
✅ 看到 `{"boss":true,"drop":true,"ok":true,"worker":true}` 就是通了。看不到 → 先解決這個再往下（見「卡住了」）。

### 第 5 步｜編譯 App、裝到手機

1. 安裝並打開 **Android Studio**。第一次打開會下載 Android SDK，照預設一路「Next」。
2. **File → Open** → 選 `司機先生專用/app` 這個資料夾（是 `app`，不是 `司機先生專用`）→ **Trust Project**。
3. **⚠ JDK 要 21**：這個專案（Gradle 8.14.3）在 **Java 25 上跑不起來**，而新版 Android Studio 內建的就是 Java 25（第一位路人卡最久的地方：錯誤訊息只印一行 `25.0.4.1`，看不出是什麼）。
   - Android Studio：**Settings → Build, Execution, Deployment → Build Tools → Gradle → Gradle JDK** → 選 21；沒有就按 **Download JDK…** 下載版本 21。
   - 專案裡的 `gradle/gradle-daemon-jvm.properties` 也寫了要 21，Gradle 會自己去找；找不到會說「要 Java 21」。
   - 不用 Android Studio、只想用指令編：裝 JDK 21，`JAVA_HOME` 指向它，在 `app` 資料夾跑 `gradlew assembleDebug`（Mac／Linux 是 `./gradlew assembleDebug`），APK 在 `app/build/outputs/apk/debug/`，再 `adb install` 進手機。
4. 等右下角的進度條跑完（第一次會下載 Gradle，可能 5–15 分鐘）。
5. 手機打開**開發人員選項**：設定 → 關於手機 → 軟體資訊 → 連點「**版本號碼**」7 次。
6. 設定 → 開發人員選項 → 打開 **USB 偵錯**。
7. USB 線接電腦。手機跳「允許 USB 偵錯嗎？」→ **允許**。
8. Android Studio 上方工具列選到你的手機名字 → 按綠色 **▶ Run**。

✅ 成功：手機上自己打開一個叫「**家務派工**」的 App。

### 第 6 步｜手機上設定

1. App 一打開會問能不能發通知 → **允許**。
2. 把第 3 步印出來的**網址**和**鑰匙**填進兩個欄位，按 **💾 存起來，開始收家務**。
   - 鑰匙很長，不要手打。從電腦傳到手機：寄給自己、傳到自己的聊天室、或用手機連結（Phone Link）的共用剪貼簿，複製後按 **📋 從剪貼簿貼上**。
   - 會用 adb 的話也可以一行帶進去（不用在手機上打字）：
     ```text
     adb shell am start -n com.example.chores/.MainActivity --es url http://192.168.0.23:8080 --es token 你的鑰匙
     ```
3. 等幾秒，「信箱：」那行變成 `HH:MM 看過信箱` 就是連上了。
4. **電池設成不受限制**（不然手機睡著會漏叫）：設定 → 應用程式 → 家務派工 → 電池 → **不受限制**。
5. **讓家務「跳出來」，不要只進通知欄**（第一位路人：「誰會劃開通知看呢？」）：
   - App 裡有 **📣 允許家務「跳出大卡片」** 的鈕就按，在跳出的設定頁打開（Android 14 以上才有這顆）。螢幕關著也會亮起來顯示大卡片。
   - **三星手機**：設定 → 通知 → **通知彈出樣式** → 選 **詳細**（不要選「簡要」）。選「簡要」的話三星會改用螢幕邊緣發光，通知不跳出來（系統紀錄寫 `no Heads up : edgelighting enabled app`）。One UI 版本不同位置可能略不同，找「彈出樣式」。

電腦上也可以確認：

```text
python dispatcher/chores.py status
```

✅ `手機 12 秒前來看過信箱` 就對了。

### 第 7 步｜派第一件「喝水」 🎉

```text
python dispatcher/chores.py add "喝水"
```

✅ 幾秒內手機震三下、跳出「🧺 派了一件事給你：喝水」（螢幕關著的話是一張大卡片），三顆鈕。按 **✅ 好了** → 會再震一下、跳「已送出 💜 ✅ 好了：喝水」。
🌙 半夜在試？預設 00:00–09:00 不叫，會印出「安靜時段不叫」。打開 `dispatcher/config.json`，把 `"quiet": ["00:00", "09:00"]` 改成 `["00:00", "00:00"]`（＝不設安靜時段），試完再改回來。
然後電腦打：

```text
python dispatcher/chores.py tick
```

✅ 看到 `📣 ✅ 他 14:32 打勾了：喝水`。**整條路通了。**

（「他」是預設稱呼。想改成名字：打開 `dispatcher/config.json`，把 `"worker_name": "他"` 改掉。）

再試一次 🙅：`add "倒垃圾"` → 按 **🙅 做不到** → 再跳一張「為什麼做不到？」→ 點「在忙，晚點做」「東西沒了」或 **🎤 自己講** → `tick` → 電腦印出那句原話。
（兩分鐘都沒選理由，就當「沒說理由」送出。）

### 第 8 步｜（選配）讓三星錶也跳

1. 用 **Galaxy Wearable** App 把錶跟手機配對（照三星的步驟，帳號密碼自己打）。
2. Galaxy Wearable → **手錶設定** → **通知** → **應用程式通知** → 找到「家務派工」打開（第一位路人說這一層最難找；沒開的話錶上什麼都不會跳）。
3. 再派一件：`python dispatcher/chores.py add "喝水"`。

✅ 錶震動、跳同一張通知，往下滑有 ✅ 🙅 ⏰。在錶上按，跟在手機上按一樣。
⚠ 三星通常在手機正在使用（螢幕亮著）時不把通知轉到錶上。沒跳的話把手機螢幕關掉再試。
⚠ **錶要戴在手上才會震**（手腕偵測）。放桌上測只會亮、不會震。
在錶上按 🙅：會再跳「為什麼做不到？」，點理由或 🎤 講出來。**不要點系統自己跳的建議回覆**（這版已經關掉，萬一你的錶還是出現「好的」之類的，那不是理由）。

### 第 9 步｜讓它一直跑

```text
python dispatcher/chores.py run
```

每 10 秒一圈：收回答、收別人投遞的、該叫的叫。這個視窗和第 4 步的信箱視窗都要開著。

---

## 派工的寫法

```text
python dispatcher/chores.py add "喝水"                                         # 現在
python dispatcher/chores.py add "去超商買牛奶" --at 15:00 --until 16:00 --kind urgent   # 三點叫，四點前沒回就告訴你
python dispatcher/chores.py add "曬衣服" --at +45 --kind appliance              # 45 分鐘後（洗衣機洗完）
python dispatcher/chores.py add "訂機票" --kind long --until 2027-02-05          # 長期：越接近期限叫越密
python dispatcher/chores.py list                                                # 看任務本
python dispatcher/chores.py cancel 12091500ab                                   # 不用做了（手機上那張也會消失）
```

| `--kind` | 沒打勾多久再叫 |
|---|---|
| `normal`（預設） | 30 分鐘 |
| `urgent` | 10 分鐘 |
| `appliance` | 20 分鐘 |
| `long` | 期限 46 天以上：每 3 天；26–46 天：每天；25 天以內：每 12 小時 |

`--gap 15` 可以自己指定幾分鐘再叫一次。

**想讓你的 AI 派工？** 讓它在你的電腦上跑上面那些指令就好。
**想讓回報傳到你的手機？** 改 `dispatcher/chores.py` 裡的 `report()`，它是唯一出口；預設只印出來並寫進 `dispatcher/data/reports.jsonl`。

---

## 讓家人／別人派工給你

家裡有人想派事給你，但不想（也不該）拿到你的電腦鑰匙？給他們兩樣就好：**信箱網址**＋一把**只能投遞**的鑰匙。

```text
python dispatcher/chores.py drop-key
```

它會印出網址、投遞鑰匙和投法。對方用他們自己的東西把任務投進來——一行指令、自己的 AI、捷徑、排程都可以，只要會送 HTTP：

先把任務存成一個 **UTF-8** 的文字檔，例如 `task.json`：

```text
{"text": "買貓砂", "at": "15:00", "until": "18:00", "kind": "urgent", "from": "小美"}
```

再送出去（`<投遞鑰匙>` 換成 `drop-key` 印的那串）：

```text
curl -X POST http://192.168.0.23:8080/chores/drop -H "Authorization: Bearer <投遞鑰匙>" -H "Content-Type: application/json" --data-binary @task.json
```

回 `{"id": …, "ok": true}` 就是投進去了。
⚠ 為什麼要存成檔：在 Windows 上把中文直接寫在 curl 指令裡（`-d "{...買貓砂...}"`），中文常會被轉成別的編碼，信箱會回 400「body 要是 UTF-8 的 JSON 物件」。作者試過，存成檔就沒事；英文直接寫在指令裡也沒事。

| 欄位 | 必填 | 寫法 |
|---|---|---|
| `text` | ✅ | 要做的事（200 字內） |
| `at` | | 什麼時候叫：`15:00`、`2026-12-24 09:00`、`+30`（30 分鐘後）；不填＝現在。用**你電腦**的時區 |
| `until` | | 期限，過了沒打勾會告訴你；`long` 一定要填 |
| `kind` | | `normal`（預設）／`urgent`／`appliance`／`long`，跟 `add --kind` 一樣 |
| `from` | | 誰派的，會出現在你收到的那句「📥 小美派來一件：…」 |

**投遞鑰匙能做的只有「投一件進來」：**
- 讀不到任何回答、看不到你的信箱、看不到別人派了什麼（伺服器只回一個編號）。
- 不會直接跳到你手機。要等你電腦上的 `chores.py run` 收下、排好時間，才照平常的規矩叫你（睡覺不叫、沒打勾再叫）。
- 24 小時內最多投 200 件。

**想讓對方知道你做完沒？** 預設不會——投遞鑰匙刻意讀不到回答。要回報給他們，改 `dispatcher/chores.py` 的 `report()`（所有 ✅／🙅／⌛ 都從那裡出去），自己決定送給誰、送什麼。

**不想再讓他們投了：** `python dispatcher/chores.py init --new-keys` 會三把一起換（手機要重貼）；或路線 A 啟動信箱前把 `config.json` 的 `drop_token` 清空＝投遞這扇門關掉（回 404）。

路線 B 的話，記得 `env` 印出來那行包含 `DROP_TOKEN`，部署時一起帶上；沒帶就是沒開投遞。

---

## 路線 B：信箱放 Google Cloud Run（出門也收得到）

先走完路線 A。需要 [gcloud CLI](https://cloud.google.com/sdk/docs/install) 和一個開好計費的 Google Cloud 專案。

1. 印出鑰匙（跟路線 A 同一組，手機不用重貼鑰匙）：
   ```text
   python dispatcher/chores.py env
   ```
2. 部署（把 `BOSS_TOKEN=…,WORKER_TOKEN=…,DROP_TOKEN=…` 換成上一步印出來的那整行）：
   ```text
   cd server
   gcloud run deploy chores-mailbox --source . --region asia-east1 --allow-unauthenticated --max-instances 1 --set-env-vars BOSS_TOKEN=…,WORKER_TOKEN=…,DROP_TOKEN=…
   ```
   - `--allow-unauthenticated` 是讓手機不用登入 Google 就能連；**每一個路由都還是要鑰匙**（只有 `/health` 不用，它只回「活著」）。
   - `--max-instances 1` **一定要**：信箱只存在記憶體裡，開兩台會各記一半。
   - 之後重新部署，**同一行要再帶一次 `--set-env-vars`**，不然鑰匙會不見、信箱回 503。
3. 部署完會印出 `Service URL: https://chores-mailbox-xxxx.run.app`。電腦這邊改網址：
   ```text
   python dispatcher/chores.py init --url https://chores-mailbox-xxxx.run.app
   ```
4. 手機 App → **✏️ 改信箱網址／鑰匙** → 網址換成同一個 `https://…`，鑰匙不變 → 存起來。
5. 本機的 `server/main.py` 那個視窗可以關了；`chores.py run` 還是要在你的電腦上跑。

---

## 卡住了

| 狀況 | 多半是 | 怎麼辦 |
|---|---|---|
| 手機瀏覽器打不開 `/health` | Windows 防火牆擋住 | Windows 設定 → 隱私權與安全性 → Windows 安全性 → 防火牆 → 允許應用程式通過防火牆 → 找 Python 勾「私人」 |
| 一樣打不開 | 手機和電腦不在同一個 Wi-Fi，或 Wi-Fi 是「訪客網路」 | 換到同一個一般 Wi-Fi；也確認電腦那個網路是「私人網路」 |
| 一樣打不開 | 電腦開著 VPN，VPN 擋住區網連線 | VPN 設定裡找「允許區域網路（LAN）」或「分流」打開；或測試時先暫停 VPN |
| 一樣打不開 | IP 換了（路由器重開會換） | 再跑一次 `ipconfig`，`init --url` 重設，手機改網址 |
| App 寫「信箱回 401」 | 鑰匙貼錯（多了空白、貼成另一把） | 重貼 `init` 印的那把「鑰匙」（`worker_token`，不是 `boss_token`） |
| App 寫「信箱回 503」 | 信箱沒設鑰匙 | 路線 A：啟動時要帶 `--config dispatcher/config.json`；路線 B：重新部署帶 `--set-env-vars` |
| `chores.py` 寫「收回答失敗：HTTP Error 401」 | 電腦的 `config.json` 和信箱用的不是同一組鑰匙 | `init --new-keys` 換過鑰匙的話，信箱要重開、手機要重貼 |
| 派了但手機一直沒跳 | 通知被關、或電池限制 | 設定 → 應用程式 → 家務派工 → 通知全開、電池「不受限制」 |
| 錶沒跳 | 手機螢幕亮著、或 Galaxy Wearable 沒開這個 App 的通知 | 見第 8 步（手錶設定 → 通知 → 應用程式通知） |
| 錶亮了但沒震 | 錶沒戴在手上 | 戴上再試 |
| 手機只進通知欄、不跳出來 | 三星「通知彈出樣式」是「簡要」（邊緣發光） | 見第 6 步第 5 點，改「詳細」；App 裡按「允許跳出大卡片」 |
| Android Studio 編譯失敗、訊息提到路徑 | 資料夾路徑有中文或空白 | 把 `app` 資料夾搬到 `C:\chores-app\` 再開 |
| Android Studio 同步失敗，錯誤只有一行版本號（像 `25.0.4.1`） | Gradle JDK 是 Java 25，太新 | 第 5 步第 3 點：Gradle JDK 換成 21 |
| Android Studio 找不到手機 | USB 線只能充電，或沒按「允許 USB 偵錯」 | 換線；拔掉重插，手機上按允許 |

還是卡住：把畫面截圖、把錯誤訊息整段複製，丟給你的 AI，也請記進 [`卡住紀錄表.md`](卡住紀錄表.md)。

---

## 檔案

```
司機先生專用/
├── README.md            ← 這份（給人）
├── FOR-AI.md            ← 給幫你裝的 AI 看
├── 卡住紀錄表.md         ← 試裝的人填
├── test_chores.py       ← 端到端測試：真的起一個信箱、真的走 HTTP、三把鑰匙互打不開（要 flask）
├── server/              ← 信箱
│   ├── main.py
│   ├── requirements.txt
│   └── Procfile         ← Cloud Run 用
├── dispatcher/          ← 你的電腦
│   └── chores.py        ← 只用 Python 標準函式庫；config.json 和 data/ 會產生在這裡（不進 git）
└── app/                 ← 做事的人的手機（Android Studio 開這個資料夾）
    └── app/src/main/java/com/example/chores/
        ├── MainActivity.kt    設定畫面＋還沒做完的事
        ├── MailboxService.kt  長輪詢信箱、按了馬上送回答（沒網路會排隊重送）
        ├── Notify.kt          ✅ 🙅 ⏰ 通知（錶會鏡像）、🙅 理由、已送出回條
        ├── TaskActivity.kt    跳出來的大卡片
        └── Store.kt           設定、任務、待送回答
```

## 改版紀錄

**0.2（2026-12-09，第一位路人試裝之後）**
- 新版 Android Studio 內建 Java 25 編不起來 → 附 `gradlew`、寫明要 JDK 21（`gradle/gradle-daemon-jvm.properties`）。
- 三星只進通知欄不跳出來、平均晚 40 幾秒才到 → 跳出大卡片、震三下、教你關掉「簡要」彈出樣式；手機改長輪詢（信箱一有就回），派工電腦 10 秒一圈。
- 錶上按 🙅 時系統跳出「好的」之類的建議回覆，點了變成理由，意思顛倒 → 關掉系統建議；🙅 改兩步：先按 🙅、再選理由或自己講。
- 按了 ✅ 錶上沒有任何回饋 → 送到信箱之後震一下、跳「已送出」。
- README 補上錶的那一層設定（Galaxy Wearable → 手錶設定 → 通知 → 應用程式通知）、錶沒戴不會震。

授權：跟整個倉庫一樣，[MIT](../LICENSE)。
