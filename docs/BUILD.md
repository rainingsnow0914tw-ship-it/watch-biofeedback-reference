# 建置與本機設定

有兩半：手機和手錶的 App（Kotlin，在 `watch-app/`）、電腦端的程式（Python，在 `bridge/`）。

**English.** Two halves: the phone and watch apps (Kotlin, `watch-app/`) and the PC side (Python, `bridge/`). JDK 17–24, not 25. The Samsung `.aar` is not included. Python packages and what each is for: `requirements.txt`. Tests: `python tools/run_tests.py` and `python tools/run_app_tests.py --build`; `gradlew test` runs zero tests and still says success.

Windows 上可以先跑引導腳本。它會檢查缺什麼、編譯、裝到手機和手錶，要人按的地方會停下來說按哪裡：

```powershell
powershell -ExecutionPolicy Bypass -File tools\setup_phone_watch.ps1 -CheckOnly   # 只檢查，不編譯不安裝
powershell -ExecutionPolicy Bypass -File tools\setup_phone_watch.ps1 -PhoneOnly   # 裝手機
powershell -ExecutionPolicy Bypass -File tools\setup_phone_watch.ps1 -WatchOnly   # 裝手錶
```

它不管電腦端，那一半照下面[第二節](#pc)自己接。**手機裝好，先去[抓鑰匙](#token)，再回來裝手錶**：鑰匙只印一次，配對手錶又很花時間。

## 一、手機和手錶的 App

### 需要什麼

| 東西 | 版本 | 說明 |
|---|---|---|
| JDK | 17～24，我們用 21 | 新版 Android Studio 內建的 Java 25 不行：這裡的 Gradle 是 8.14.3，Java 25 要 Gradle 9.1 以上（[官方對照表](https://docs.gradle.org/current/userguide/compatibility.html)）。引導腳本只認 21 |
| Gradle | 8.14.3 | 不用另外裝，`watch-app/gradlew.bat` 第一次會自己下載 |
| Android SDK | API 35 | 裝 Android Studio 時勾選 |
| 三星 Health Sensor SDK | `.aar` 檔 | **授權不准放進倉庫。** 用自己的三星帳號[下載](https://developer.samsung.com/health/sensor)，放進 `watch-app/wear/libs/`（資料夾自己建）。沒有它，手錶 App 編不過；手機 App 不需要它 |

手機和手錶都要 Android 11（API 30）以上，手錶等於 Wear OS 3 以上。

### 告訴它 SDK 在哪裡

用 Android Studio 開過 `watch-app/` 就會自動產生；不想開的話，自己建一個檔 `watch-app/local.properties`，只要一行。反斜線打兩條，冒號前面也要一條：

```properties
sdk.dir=C\:\\Users\\you\\AppData\\Local\\Android\\Sdk
```

### 編譯

```powershell
cd watch-app
.\gradlew.bat :mobile:assembleDebug :wear:assembleDebug
```

做好的檔案在 `mobile/build/outputs/apk/debug/mobile-debug.apk` 和 `wear/build/outputs/apk/debug/wear-debug.apk`。

**兩個 App 要在同一台電腦上編。** 套件名稱和簽章都一樣，手機和手錶才肯互相講話；不一樣時不會報錯，只是什麼都收不到。怎麼檢查見[踩坑筆記 S2](PITFALLS.md#s2)。

**錶面是另外編的**，不在上面那一行裡：`.\gradlew.bat :watchface:assembleXmasDebug`（聖誕）或 `:watchface:assembleNewyearDebug`（新年）。兩套錶面是什麼、怎麼裝，見 [`watchfaces.md`](watchfaces.md)。

### 安裝

```powershell
adb -s <手機序號> install -r mobile\build\outputs\apk\debug\mobile-debug.apk
adb -s <手錶位址> install -r wear\build\outputs\apk\debug\wear-debug.apk
```

- 裝好之後，手機和手錶都要親手打開一次，開的是**「阿寶橋接」**那個圖示。手機有兩個圖示、手錶有九個，只有它會開始收資料。
- 想要三星判的睡眠：到手機的 Health Connect，把「睡眠」開給「阿寶橋接」（在設定裡搜尋 Health Connect 就找得到）。App 不會跳出來問；沒開的話，問 `/sleep` 會直接說缺哪一項。
- 第一次裝手錶要走無線偵錯，連不上就照[踩坑筆記 S13](PITFALLS.md#s13) 的順序試。之後更新走藍牙就好：[`bluetooth-update.md`](bluetooth-update.md)。
- 每次裝完手錶，都看一眼排程還在不在：[踩坑筆記 S6](PITFALLS.md#s6)。
- 皮膚溫度和心跳間隔，要在錶上開三星的 Health Sensor 開發者模式才有：[踩坑筆記 S1](PITFALLS.md#s1)。

<a id="pc"></a>
## 二、電腦端

Python 3.11 以上，我們用 3.13。收資料、做摘要、判斷，全部只用標準函式庫，裝好 Python 就能跑。下面這些用到才裝。最低版本、沒裝會怎樣，寫在 [`requirements.txt`](../requirements.txt)：

| 你要用 | 要裝 |
|---|---|
| 回話的腦，走 API（`watch_brain.py` 的 `ApiBrain`） | `pip install anthropic keyring` |
| 回話的腦，走命令列工具（`watch_brain.py` 的 `Brain`） | `claude` 命令列工具，先登入好 |
| 錄音轉成文字（`語音筆記撈回來.py`） | `pip install faster-whisper`，最好有顯示卡 |
| 電腦推訊息到手機瀏覽器（`notify_bridge.py`） | `pip install websockets` |
| 電腦直接連藍牙裝置（`ble_probe.py`、`heartrate.py`） | `pip install bleak` |
| 動作分類的實驗（`動作學習.py`） | `pip install numpy scikit-learn` |
| 家務派工（`chores-helper/`，獨立的小工具） | `pip install flask`，照[它自己的說明](../chores-helper/README.md) |
| `.sh` 結尾的那幾支（走藍牙更新手錶、斷線自己重連） | [Git for Windows](https://git-scm.com/download/win)，裡面有 Git Bash |

<a id="token"></a>
### 位址和鑰匙

真正的設定檔不進版控。前兩個檔**名字一模一樣，資料夾不同，裡面的鍵名也不同**，最容易放錯：

| 給誰用 | 從這個範例複製 | 放到這裡 | 要填什麼 |
|---|---|---|---|
| 手錶資料（手機的 8788） | `config/watch_puller_config.example.json` | `生理資料/手錶橋接/puller_config.json` | `token`。`ip` 可以空著，會自己找 |
| 睡眠、步數（手機的 8787，另外裝的第三方 App，叫 HC Webhook） | `config/puller_config.example.json` | `生理資料/puller_config.json` | 那個 App 自己的 `token`。`host` 可以空著 |
| 回話的腦 | `config/brain.example.json` | `config/brain.local.json` | 名字、城市和座標、用哪個模型。「平常幾點睡／平常幾點起」不填也可以，只是三星沒記到睡眠的那幾晚，夜裡的 HRV 和靜息心率會說還不知道 |
| 人在哪裡（選配） | 沒有範例檔，格式寫在 `bridge/手機情境.py` 最上面 | `config/places.local.json` | 每個地點的網段開頭。不填就把 `192.168.0.` 和 `192.168.1.` 都當成家（跟手機 App 的預設一樣），其他都算出門 |

8788 的那把鑰匙，是手機 App 第一次啟動時自己產生的，**只在那一次印在日誌裡**。裝好、打開「阿寶橋接」，就馬上抓：

```powershell
[Console]::OutputEncoding = [Text.Encoding]::UTF8        # 這行不能省
adb -s <手機序號> logcat -d -s WatchBridgePhone | Select-String "[0-9a-f]{32}"
```

鑰匙**剛好 32 個字**，只有 0～9 和 a～f。少了第一行，中文版 Windows 可能會把緊接在中文冒號後面的那個字吃掉，變成 31 個字：看起來完全正常，卻怎麼都連不上（[踩坑筆記 W5](PITFALLS.md#w5)）。手機 App 0.66.1 起，鑰匙前面多留了一個空格來擋這件事；更早的版本沒有。

什麼都沒印出來，先確認打開的是「阿寶橋接」，不是「阿寶」。更早的版本還多一個坑：鑰匙要等第一次有人來敲 8788 才產生。用瀏覽器打開一次 `http://手機的位址:8788/status`（會回 401，是正常的），再抓。

錯過了，就清除手機 App 的資料再打開一次，它會重新產生一把。還沒被電腦收走的紀錄會跟著不見。

填好之後試一次：

```powershell
python bridge\watch_puller.py --once
```

印出手機的位址和「幾 MB」就是通了。印出「手機接通了，只是它還沒有今天的資料」也是通的：手錶還沒裝，或還沒送過（它 10 分鐘才送一次），等一下再跑。不通的話，看它說的是哪一種：

- **「有人應門，但不認這把鑰匙」**：鑰匙抄錯、填到另一個檔，或者那是別人的手機。字數不到 32，它會直接講出來。
- **「8788 沒人應」**：手機和電腦是不是同一個 Wi-Fi、手機 App 有沒有開著。都對的話，看手機或電腦是不是開著 VPN：[踩坑筆記 A3](PITFALLS.md#a3)。

通了之後，怎麼讓它一直跑，在 [`DEVELOPMENT.md`](DEVELOPMENT.md#keep-running)。

### 環境變數

`config/environment.example` 是範例，**不會自動載入**，要自己設。都可以不設，用到那一項才填：

| 變數 | 用在哪裡 |
|---|---|
| `ADB` | adb 在哪：完整路徑，或 PATH 裡的名字。`bridge/` 裡的 Python 和 `.sh` 都看它。設了就只用那一支；沒設會自己找：先看 Android Studio 裝的那一支，再看 PATH |
| `PHONE_SERIAL` | 手機的 adb 序號（`adb devices` 看得到）。`install_watch.sh`（走藍牙更新手錶）一定要設；Python 那幾支也可以改填在手錶那份設定檔的 `serial` |
| `WATCH_BLUETOOTH_MATCH` | 你的錶在 `adb shell dumpsys bluetooth_manager` 裡那一行的片段，例如 `XX:XX(Public`。`連線守望.py`、`手錶失聯救回來.sh` 要用 |
| `WEARABLE_CONNECT_XY` | Galaxy Wearable 那顆「連接」鈕在你手機上的座標，例如 `540 830`。只有螢幕是 1440x3120 的手機可以不設；沒設又不認得尺寸，就不會去按 |
| `WATCH_NOTICE_HOOK` | 程式救不回來、要叫人的時候跑哪一支。`.ps1` 會收到 `-Title` 和 `-Body`，其他程式收到標題、內文兩個參數。沒設就只印在畫面上 |
| `WATCH_SINCE` | 換過手錶才填：新的那支是哪一天開始戴的，例如 `2026-01-05`。電池不同，換錶以前的耗電不拿來比 |
| `WHISPER_PYTHON` | 裝了 faster-whisper 的那個 Python。沒設就用現在這個 |
| `WATCH_CORRECTIONS_FILE` | 你自己的聽錯字對照表（`語音筆記撈回來.py`）。沒設就讀 `生理資料/corrections.json` |
| `OPENAI_API_KEY` | 只有做即時語音通行證時要用，見 [`realtime-voice.md`](realtime-voice.md)。這是金鑰，不要寫進任何檔案 |

## 三、測試

```powershell
python tools\run_tests.py                # 電腦端：bridge/、chores-helper/、tools/ 的每一支 Python 測試
python tools\run_app_tests.py --build    # 手機和手錶的 App，加上手機首頁的網頁測試。會先編譯
```

看結束碼：0 是全過；1 是有測試沒過；2 是沒有測試沒過，但缺了東西、有的跑不起來，缺什麼會講。App 那支需要 `java`、`node`，還要上面編譯要的那些。只編過 `assembleDebug` 不夠，那一步不會編到測試，所以要加 `--build`。

**不要拿 `gradlew test` 當測試。** 這裡的 Kotlin 測試是自帶 `main()` 的小程式，Gradle 一條都不會跑，卻照樣顯示成功：[踩坑筆記 A1](PITFALLS.md#a1)。
