# 開發與接力

給要改這份程式的人，或正在幫你改的 AI。

**English.** Read ARCHITECTURE and PITFALLS first. Rules that decide something live in small pure functions (`…Policy.kt`) so they can be tested without a watch. A new test has to fail once before you trust it. Tests use made-up data, write only to temp folders, and never touch a real phone or a paid API.

## 先讀什麼

1. [`README.zh-TW.md`](../README.zh-TW.md) 的「想裝之前先看」：最容易卡在哪裡。
2. [`ARCHITECTURE.md`](ARCHITECTURE.md)：誰去找誰、走哪個門、還有什麼沒附在這裡。
3. [`PITFALLS.md`](PITFALLS.md)：看起來正常卻不動的時候，從症狀找。動手前先看最後那張「我們自己最常重犯的錯」。

程式裡看起來多此一舉的寫法，多半是踩過坑。先看旁邊的註解，再決定要不要拿掉。

## 想改什麼，從哪裡看起

手錶的程式在 `watch-app/wear/`，手機的在 `watch-app/mobile/`，電腦的在 `bridge/`。

| 想改的 | 從這裡看 |
|---|---|
| 手錶量什麼、多久量一次 | `CollectorService.kt`，再看 `MotionSampler.kt`、`SamsungSensors.kt` |
| 手錶怎麼把資料送出去 | `WearSender.kt`、`SendAlarm.kt` |
| 對手錶講話、回話的卡片 | `Talk.kt` |
| 錶上打電話 | 手錶 `Call.kt`、手機 `WatchCall.kt` |
| 手機收手錶的資料 | `WearReceiver.kt` |
| 手機開給電腦的門 | `BridgeServer.kt`、`RemoteCommandPolicy.kt` |
| 手機首頁和「聊」 | `HomeActivity.kt`、`watch-app/mobile/src/main/assets/home/index.html` |
| 手機怎麼跟雲端中轉站講話 | `Relay.kt`、`Voice.kt` |
| 電腦收資料 | `watch_puller.py`、`hc_puller.py` |
| 摘要、判斷 | `摘要層.py`、`triage.py`、`canary.py` |
| 回話的腦 | `watch_brain.py` |

## 改的時候

- **做決定的規則，抽成不碰手錶的小函式。** 例如「沒有網路時要等還是放棄」寫在 `TalkNetPolicy.kt`，裡面沒有任何 Android 的東西，所以不用拿手錶就能測。
- **「沒有資料」要自己成為一種答案**，不能當成零，也不能沿用上一筆。
- **同一個判斷只留一份。** 要在別處用就呼叫它，不要再寫一份差不多的。電腦端已經有這幾支：

  | 要做的事 | 用這一支 |
  |---|---|
  | 存一個別人可能正在讀的檔 | `atomic_swap.py` |
  | 讀設定檔、只改其中一格 | `safe_settings.py` |
  | 找 adb、認手機和手錶、跑 `.sh` | `裝置.py`（`.sh` 自己要找 adb 用 `adb_path.sh`） |
  | 算步數 | `steps.py` |
  | 印中文，輸出還可能被別的程式接走 | `utf8_output.py` |
  | 程式救不回來，要叫人 | `notice.py` |

- **會因人而異的東西放設定檔**：作息、地點、網段、稱呼。沒有設定就說「還不知道」，不要塞一個猜的數字。
- 註解寫「為什麼這樣」：哪種情況會壞、這個數字怎麼來的。做了什麼，程式自己會說。
- 猜的就寫是猜的。沒在真的手錶上試過，就寫「還沒在真機上驗過」。

## 測試

```powershell
python tools\run_tests.py                # 電腦端：bridge/、chores-helper/、tools/ 的每一支 Python 測試
python tools\run_app_tests.py --build    # 手機和手錶的 App，加上手機首頁的網頁測試。會先編譯
python tools\offline_verify.py           # 把門鎖起來再跑一次電腦端：有測試偷開程序、偷連線、亂寫檔，就會紅
```

前兩支的結束碼一樣：0 是全過，1 是有測試沒過，2 是缺了東西、有的跑不起來。改到一半只想跑一支，加 `--only 名字裡的字`。

新的 Python 測試不用登記，檔名叫 `test_什麼.py`、放在那三個資料夾裡就會被跑到。寫的時候：

1. **先讓它紅一次。** 把修正拿掉跑一遍，看它真的抓得到。從頭到尾都是綠的測試，可能根本沒測到東西。
2. **資料用編的。** 不要拿真的紀錄改幾個數字，也不要抄真的走路、睡覺的時間。
3. **只寫暫存資料夾**，不准碰 `生理資料/`。測試資料混進真的紀錄，之後很難撈乾淨。
4. **不連真的手機、手錶，不打會花錢的 API。** 要一台「手機」，就在測試裡開一個假的小伺服器，埠號讓系統自己選（綁 `127.0.0.1:0`）。
5. 印出跑了幾條。**一條都沒跑要算失敗。**

Kotlin 的測試放在 `src/test/kotlin/`，是自帶 `main()` 的小程式。照著長這樣，`run_app_tests.py` 才跑得到：

```kotlin
package com.example.watchbridge

object MyPolicyTest {
    @JvmStatic
    fun main(args: Array<String>) {
        var passed = 0; var total = 0
        fun case(name: String, block: () -> Unit) { total++; block(); passed++; println("PASS $name") }

        case("手機不在旁邊就先等") { check(MyPolicy.next(phoneNearby = false) == MyPolicy.Act.WAIT) }

        println("$passed/$total passed")
    }
}
```

<a id="keep-running"></a>
## 讓收集器一直跑

先照 [`BUILD.md`](BUILD.md#token) 把設定檔填好，手動跑過 `python bridge\watch_puller.py --once` 確定會通，再做這一步。

用工作排程器，不要放「啟動」資料夾：放那裡要等很久才輪到，死了也沒有人救（[踩坑筆記 W2](PITFALLS.md#w2)）。把第一行改成你的資料夾，整段貼進 PowerShell：

```powershell
$repo = "C:\path\to\repo"
$py   = (Get-Command pythonw.exe).Source
$set  = New-ScheduledTaskSettingsSet -Priority 4 -ExecutionTimeLimit ([TimeSpan]::Zero) `
          -MultipleInstances IgnoreNew -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable
$when = @(
  (New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"),
  (New-ScheduledTaskTrigger -Once -At (Get-Date) -RepetitionInterval (New-TimeSpan -Minutes 5))
)
$jobs = @{
  "WatchBridge watch"  = "-X utf8 bridge\watch_puller.py --interval 10"
  "WatchBridge health" = "-X utf8 bridge\hc_puller.py --interval 10 --log"
}
foreach ($name in $jobs.Keys) {
  $do = New-ScheduledTaskAction -Execute $py -Argument $jobs[$name] -WorkingDirectory $repo
  Register-ScheduledTask -TaskName $name -Action $do -Trigger $when -Settings $set
}
```

說「存取被拒」，就用系統管理員身分開 PowerShell 再貼一次。每個設定都有原因：

| 設定 | 為什麼 |
|---|---|
| `-Priority 4` | 預設的 7 是背景低優先，電腦一忙就搶不到資源（[W1](PITFALLS.md#w1)） |
| `-ExecutionTimeLimit` 設成零 | 不設的話，跑滿三天會被停掉 |
| 登入時 ＋ 每 5 分鐘 | 程式死了，最多五分鐘就有人把它叫起來 |
| `-MultipleInstances IgnoreNew` | 還在跑就不要再開第二份。程式自己也有一把鎖 |
| 兩個跟電池有關的 | 筆電拔掉電源也照跑 |
| `-StartWhenAvailable` | 電腦睡過頭，醒來補跑 |

做完要驗這三件事，缺一件都不算好：

1. 十分鐘後，`生理資料\手錶橋接\今天的日期.jsonl` 的修改時間有更新。
2. 在工作管理員把 `pythonw.exe` 結束掉，等五分鐘，它自己回來，而且檔案又開始更新。
3. 重開機、登入，什麼都不要按，檔案一樣會更新。

不要看到排程寫「執行中」就算好。沒有起來的時候，看不到錯誤訊息（`pythonw` 沒有視窗），所以在同一個資料夾手動跑一次 `python bridge\watch_puller.py --once`，錯誤就會印出來。不想要了，用 `Get-ScheduledTask -TaskName "WatchBridge*" | Unregister-ScheduledTask` 拿掉。

老實說明：這段設定我們在 PowerShell 5.1 和 7 都組過、每一個值都核對過，但還沒有在一台乾淨的電腦上從頭登記過一次。

## 交給下一個人

寫三樣東西就夠了：做到哪、還沒做什麼、**哪些是猜的還沒驗過**。離線測試全過，不能寫成「手錶上可以用」。
