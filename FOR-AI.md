# 給 AI 看的 README ／ README for the AI that will install this

> 你是某個人的 AI 助手，他把這個倉庫的連結丟給你，說「幫我裝這個」。
> 這份文件是寫給**你**的，不是給他的。先把它讀完，再回頭跟他說話。
>
> You are someone's AI assistant. They pasted this repo and said "set this up for me".
> This file is for **you**. Read it fully before you say anything to them.

## 0. 先講四句實話給你的主人（照念也可以）

1. **這不是一個可以下載就跑的 App。** 它是一個人的實驗的原始碼，為一支特定手錶、一支特定手機、一台常開的 Windows 電腦寫的。帶著 AI 從零裝，整套大約要五個小時。
2. **它不是醫療器材，不診斷任何東西。** 它看的是心率、皮膚溫度、動作量，判斷還在實驗，會漏會錯。
3. **有幾樣只有一半，先講，不要讓他裝完才發現。** 對著錶講話，中間要補一支二十幾行的程式（[3d](#talk-loop) 有）。講電話，缺一支把通行證送進手機的程式。雲端中轉站的伺服器、會自己先開口的那一層，都沒有附。錶面只附了兩套節日的（聖誕、新年），要自己編，見 [`docs/watchfaces.md`](docs/watchfaces.md)。
4. **缺任何一樣硬體或授權，對應那段就不會動。** 先問清楚再動手，不要先裝再說。

## 1. 先問他最想要哪一樣

很多人要的不是整套。照他的答案走，不要一開始就帶他裝全部。

| 他想要的 | 你帶他走 |
|---|---|
| 先看看好不好玩 | 不用裝整套。`README.zh-TW.md` 的「最快試到東西」，前三列不到十分鐘 |
| 提醒家人做家事 | 只要 `chores-helper/`，跟其他部分完全獨立。改讀 `chores-helper/FOR-AI.md`，這一份不用看了 |
| 對著錶講話，它會回 | 第 3 節的 3a～3d。他沒有三星帳號也可以，見 [3e](#no-samsung-sdk) |
| 看自己的身體資料 | 第 3 節的 3a～3c。三星套件一定要有 |
| 講電話 | 上面兩樣都通了再說。要 OpenAI 的金鑰，他的地區也要在支援清單上，做法在 `docs/realtime-voice.md` |
| 它自己發現不對勁、來問他 | 這裡沒有。通用版在 [watch-companion-brain](https://github.com/rainingsnow0914tw-ship-it/watch-companion-brain)，不用手錶就能試。它的接頭講的 `/said`、`/say` 跟這裡的手機對得上，身體訊號那一條要自己補 |

## 2. 動手之前，逐項問你的主人（缺一項就停在那裡，老實告訴他）

| 問 | 為什麼 | 沒有的話 |
|---|---|---|
| 手錶是 **三星 Galaxy Watch（Wear OS，Watch4 以後）** 嗎？ | 作者只在 Watch5 Pro 和 Watch Ultra 2 上測過。其他型號可能跑、可能不跑 | 告訴他「作者只測過這兩支，裝上去不保證」，讓他決定。別家的錶就停 |
| 他有三星帳號、能自己下載 **Samsung Health Sensor SDK** 嗎？ | 手錶讀心跳間隔、皮膚溫度、動作都靠它；授權禁止再散布，倉庫裡**沒有** | 手錶 App 編不過。只想試對錶講話，用 [3e](#no-samsung-sdk) 的兩個小檔先頂著；想看身體資料就停 |
| 手錶能開 **Health Sensor 開發者模式**、**無線偵錯** 嗎？ | 裝 App、授權都靠 adb | 教他在錶的設定裡開；開不了就停 |
| 有一支 **Android 11 以上的手機** 嗎？ | 手錶的資料先到手機，電腦再來拿 | 停 |
| 有一台 **常開的 Windows 電腦**，跟手機在**同一個 Wi-Fi** 嗎？能裝 **Android Studio** 和 **JDK 21** 嗎？ | 收集、判斷、回話的腦都在電腦上；兩個 App 要自己編譯 | 沒有電腦就沒有腦。停 |
| 他要步數嗎？ | 步數要在手機另外裝一個第三方 App，叫 HC Webhook。睡眠不用，手機 App 自己讀得到 | 步數不會有，其餘照跑 |
| 他要不要一個會**回話**的腦？要用哪個？ | `bridge/watch_brain.py` 可以走 `claude` 命令列工具（用他自己的登入），或 Anthropic 的 API（花錢） | 跳過，其餘照跑 |
| 他知道這些資料會存在哪裡、會送去哪裡嗎？ | 存在他自己電腦的 `生理資料/`。選配都沒開就不會送出去，有三件小事例外；**回話的腦、即時語音、天氣、中轉站，各自會送出一些東西**，照 `docs/SECURITY.md` 的兩張表講給他聽 | 沒講清楚之前，不要替他打開任何一個選配 |

問完全部過，再往下。問到一半卡住，就停在那裡，把卡住的那項白話講給他聽。

## 3. 安裝順序（一定是電腦 → 手機 → 手錶，反過來會驗不到）

每一步都寫了「看到什麼才算過」。沒看到就停在那一步，不要往下跳。

### 3a. 電腦（Windows，Python 3.11 以上）

1. **整個倉庫**放到一個**路徑裡沒有中文和空白**的地方（中文路徑在 cmd.exe／.bat 裡容易出事）。不要只搬 `bridge/`：設定檔和 `生理資料/` 都在它的上一層。
2. 跑 `python tools/run_tests.py`，兩到四分鐘，不會碰到手機、手錶。結束碼 0 是全過；2 是沒有測試沒過，只是有些選配的套件沒裝，表上會寫少了哪一個，先不用理它。1 才是有問題。
3. 要裝哪些套件看 `requirements.txt`。收資料和判斷一個都不用裝，不要整份無腦裝。

### 3b. 手機（Android）

1. 編譯和安裝有引導腳本：`tools/setup_phone_watch.ps1`。先加 `-CheckOnly` 看缺什麼，再用 `-PhoneOnly` 只裝手機。**`-CheckOnly` 你可以自己跑；`-PhoneOnly`、`-WatchOnly` 要請主人在他自己的 PowerShell 視窗裡跑，你在旁邊看輸出**：它每一關都停下來等人打字（要不要裝、接好了按 Enter、錶上的位址和配對碼、要不要開位置），你代跑的話沒有人按，只會看到「三次都沒接上」。不要一次連手錶裝完：配對手錶很花時間，下面第 3 步的鑰匙會來不及抓。要自己來就照 `docs/BUILD.md`。package 是 `com.example.watchbridge`，可以改成他的，手機和手錶要一起改。
2. 裝好之後桌面有**兩個**圖示。先打開**「阿寶橋接」**，允許「附近裝置」和通知：只有它會開始收資料。「阿寶」是聊天的畫面，之後再開。
3. 它會在 8788 埠開一個小伺服器，電腦帶著鑰匙來問。**鑰匙不是你生的**：手機 App 第一次啟動時自己產生，只在那一次印在日誌裡，所以打開之後馬上抓。怎麼抓、填到哪個檔，見 `docs/BUILD.md` 的「位址和鑰匙」。有兩個設定檔名字一模一樣，最容易放錯。
4. 回到電腦跑 `python bridge/watch_puller.py --once`。第一次它不知道手機在哪，會先印一行「正在…這個網段找手機」，把區網敲一遍，通常幾秒鐘，電腦有好幾張網卡就多幾秒，不是卡住。這時手錶還沒裝，**看到「手機接通了」就算過**，後面那句「還沒有資料」是正常的。看到「有人應門，但不認這把鑰匙」，是鑰匙抄錯或放錯檔。
5. 再跑 `python bridge/call_phone.py --notify "測試" "電腦摸得到手機了"`，手機跳出通知，這一段就完成了。要先跑過第 4 步，它才知道手機在哪。
6. 想要三星判的睡眠：請他到手機的 Health Connect，把「睡眠」開給「阿寶橋接」。App 不會自己跳出來問。
7. 定位和「使用情況」這兩個權限先不要開，要不要開由他決定（`docs/SECURITY.md`）。

### 3c. 手錶（Wear OS）

1. 三星 SDK 的 `.aar` 放到 `watch-app/wear/libs/`，才編得過。沒有就看 [3e](#no-samsung-sdk)。
2. 引導腳本加 `-WatchOnly` 就會帶著配對、安裝、開權限。要自己來，就編 `watch-app/wear`，走無線偵錯用 `adb install -r` 裝；埠會換，用 `adb mdns services` 找。麥克風權限用 `adb shell pm grant com.example.watchbridge android.permission.RECORD_AUDIO`，錶上的設定頁很難點。
3. 在錶上打開**「阿寶橋接」**一次。錶上有九個圖示，只有它會開始收資料。
4. 裝完**一定查**：`adb -s <手錶> shell "dumpsys alarm | grep watchbridge"` 要看到排程，沒有就再打開一次。這個坑作者踩過好幾次。
5. 等十分鐘，或下 `python bridge/call_phone.py --watch-diag send_now` 叫它馬上送。手機打開「阿寶」那個圖示，按「今天」，看得到心率，手錶到手機這一段就通了，這裡還不用電腦。
6. 再跑一次 `python bridge/watch_puller.py --once`，**印出「幾 MB」才算過**。
7. 跑 `python bridge/call_phone.py --say "你好"`，錶會震一下、顯示、唸出來。只有字、沒有聲音，看 `docs/PITFALLS.md` 的 S10。
8. 都過了，先手動跑一天，再照 `docs/DEVELOPMENT.md` 讓收集器一直跑（工作排程器，不是啟動資料夾）。
9. 之後更新手錶 App 不用再接無線偵錯，走藍牙就好：`docs/bluetooth-update.md`。

<a id="talk-loop"></a>
### 3d. 讓它會回話（選配）

收、送和回話的腦都在倉庫裡，缺的是中間「一直聽、一直回」的那支。先做兩件事：

- 在倉庫最上層寫一個 `memory.txt`，放他想讓它記得的事。裡面寫的都會送給語言模型，先跟他說。
- 把 `config/brain.example.json` 複製成 `config/brain.local.json`，換掉名字和城市。「能力表」的 A、B 預設就是空的，先不要加：下面這支只會聊天，不會動手。表上寫了它做不到的事，它就會一直說「剛剛那句我沒接好」。

存成倉庫最上層的 `talk_loop.py`，跑 `python -X utf8 talk_loop.py`：

```python
import subprocess, sys, time
sys.path.insert(0, "bridge")
import call_phone, watch_brain

memory = open("memory.txt", encoding="utf-8").read()     # 你想讓它記得的事，自己寫
brain = watch_brain.Brain()                              # 走 claude 命令列工具；要走 API 就換成 watch_brain.ApiBrain()

def body():                                              # 跑一次 最近身體.py，把它印的字接回來
    return subprocess.run([sys.executable, "-X", "utf8", "bridge/最近身體.py", "--hours", "2"],
                          capture_output=True, text=True, encoding="utf-8").stdout

since = call_phone.said_since(2**53)["now"]              # 只聽從現在起講的，以前的不補答
print("在聽了，按 Ctrl+C 停")
while True:
    try:
        for line in call_phone.said_since(since)["lines"]:
            since = line["t_recv"]
            print("你：", line["text"])
            reply = brain.ask(line["text"], body(), memory) or "我這邊出了點狀況，等一下再跟我說一次。"
            print("它：", reply)
            call_phone.send("/say", {"text": reply})
    except (RuntimeError, OSError) as e:                 # 手機暫時連不到，或錶不在旁邊：下一圈再試
        print("這次沒成：", e)
    time.sleep(2)
```

- **沒有手錶也能試**：手機打開「阿寶」那個圖示，打字，回話會出現在同一頁。終端機會多印一行 409，那是在說錶不在旁邊。
- 每一句都會問一次語言模型。第一句比較久，因為要先把規矩和記憶整包送過去。
- 這支用假的手機、假的腦跑過（`tools/test_docs_samples.py` 每次都會把上面這段原樣抽出來跑一圈），還沒有拿真的手錶走過一次。
- 回話要用到另外裝的命令列工具。沒裝的話，`python bridge/watch_brain.py` 會直接說找不到它；上面這支則是每一句都回「我這邊出了點狀況」，終端機那一行會寫原因。
- 要它記得之前講過的、會排提醒、會自己先開口，是另一層的事，這裡沒有附。

<a id="no-samsung-sdk"></a>
### 3e. 沒有三星套件，先讓手錶 App 編得過

放兩個小檔就好。只換第一個會編不過，因為 `CollectorService.kt` 也直接用到一個三星的類別。

**第一個**，換掉整支 `watch-app/wear/src/main/java/com/example/watchbridge/SamsungSensors.kt`：

```kotlin
package com.example.watchbridge

import android.content.Context
import com.samsung.android.service.health.tracking.data.TrackerUserProfile
import org.json.JSONObject

/** 空殼：沒有三星套件也編得過。皮膚溫度、心跳間隔、動作都不會有。 */
class SamsungSensors(@Suppress("UNUSED_PARAMETER") ctx: Context) {
    fun interface Sink { fun onLine(text: String) }

    val connected = false
    val ppgSupported = false
    fun start(sink: Sink) = sink.onLine("沒有三星套件")
    fun rebind() = "no_sdk"
    fun restartTrackers() = Unit
    fun stop() = Unit
    fun requestTempNow() = false
    fun sweepTempNow(now: Long) = Unit
    fun startProbe(kind: String, profile: TrackerUserProfile?) = "沒有三星套件，量不了"
    fun startPpgWindow(seconds: Int, done: (LongArray, DoubleArray, Int) -> Unit) = "unsupported"

    companion object {
        const val PROBE_SECONDS = 30
        var onRecord: ((String, JSONObject.() -> Unit) -> Unit)? = null
        var onTemp: ((Float, Float) -> Unit)? = null
        var probeStatus: ((String) -> Unit)? = null
    }
}
```

**第二個**，新增 `watch-app/wear/src/main/java/com/samsung/android/service/health/tracking/data/TrackerUserProfile.kt`：

```kotlin
package com.samsung.android.service.health.tracking.data

class TrackerUserProfile {
    class Builder {
        fun setHeight(v: Float) = this
        fun setWeight(v: Float) = this
        fun setGender(v: Int) = this
        fun setAge(v: Int) = this
        fun build() = TrackerUserProfile()
    }
}
```

- **還會有的**：對錶講話、電腦送話到錶上、講電話、心率（系統自己給的，平常一分鐘一筆）、環境光、氣壓。
- **不會有的**：皮膚溫度、心跳間隔（所以沒有 HRV）、動作量。電腦的判斷會一直回「說不準」，這是對的。忘了帶手機、每週量體重那兩個提醒也不會來，它們靠動作那一路在跑。
- 放好之後照樣可以用引導腳本裝手錶（`-WatchOnly`），它認得這兩個檔。
- 之後拿到 `.aar`：把第一個檔換回原本的，**第二個檔一定要刪掉**。
- 我們用這兩個檔編過，會過；還沒有裝到真的錶上跑。

## 4. 你改東西的時候

- **看起來都對，卻沒有反應**：先看 `docs/PITFALLS.md` 最前面那張照症狀找的表，不要自己從頭猜。
- 說明裡的 `C:/Users/you`、`192.168.x.x`、`XXXXXXXXXXX` 都是佔位用的，你要換成他的。**真正的設定檔不要進版控。**
- **門檻寫在程式裡**（`bridge/triage.py`、`bridge/摘要層.py` 的最上面），`config/` 只有鑰匙、腦的設定和地點的網段。這些數字只照一個人校過，給別人戴要重新看過，不要照抄。平常幾點睡、幾點起填在 `config/brain.local.json`。
- **影子模式**（判斷但不通知）是設計，不是半成品。給一個新的人用，先觀察兩週。現在就算加了 `--notify`，也只會多印一行在畫面上；送到錶上那一段還沒接（`watch_puller.py` 裡標著 TODO）。兩週沒滿之前，不要幫他接上去。這條是作者立的規矩，你照做。
- 想知道某個奇怪寫法為什麼這樣：先看程式註解與 `docs/`。多半是踩過坑。
- 改完跑測試（`docs/DEVELOPMENT.md`）。`gradlew test` 顯示成功不算數，它一條都沒跑。

## 5. 不要做的事

- 不要對你的主人說「它會自動判斷你的健康」。它不會。
- 不要打開真警報、不要連到任何緊急聯絡人、不要把資料送到他不知道的地方。
- **不要沒問過就設定雲端中轉站。** 一呼叫 `/relay_config`，手機就會每 5 分鐘自動把身體現況送上去，給過權限的話還有位置和正在用的 App，而且沒有單獨的開關。
- 不要為了跑這個叫他去買任何東西。
- 不要承諾作者會更新或支援。作者只是把做好的東西放出來。

## 6. 報告格式（裝完跟他說什麼）

照這個順序講，每句都要是你**真的驗過**的：

1. 哪幾段真的在跑（電腦收到資料了嗎、手錶卡片出得來嗎、腦回話了嗎），各一句證據。
2. 哪幾段沒跑、為什麼、缺什麼。分清楚「他缺東西」和「這個倉庫本來就沒附」。
3. 他的資料存在哪個資料夾，現在有哪些東西會送出去。
4. 下一次要他做的**一件**事。

---

*If you read Chinese poorly: the repo is a reference implementation linking a Samsung Galaxy Watch (Wear OS) → Android phone → always-on Windows PC. First ask what they actually want (§1): many people only need `chores-helper/`, or a five-minute demo from the README. Hard requirements for the whole thing: a Galaxy Watch4 or later, the Samsung Health Sensor SDK (not included, must be downloaded from Samsung), an Android 11+ phone, and a Windows PC on the same Wi-Fi with Android Studio and JDK 21. Install PC → phone → watch. On both devices open the icon called 「阿寶橋接」 once: it is the only one that starts collecting. The phone app creates its own access token on first launch and prints it to logcat once: do not invent one. Not included: the loop that listens and answers (a version of about 25 lines is in §3d), the script that puts voice passes on the phone (sample in `docs/realtime-voice.md`), the cloud relay server, the part that speaks first, and the watch face. Without the Samsung SDK the watch app builds with the two stand-in files in §3e, minus skin temperature, beat intervals and motion. `watch_puller.py --notify` only prints; nothing is sent to the watch yet. Optional features send data out; read `docs/SECURITY.md` to your owner before turning any of them on. When everything looks right and nothing happens, start from the symptom table in `docs/PITFALLS.md`. Not a product, not a medical device. Report only what you verified.*
