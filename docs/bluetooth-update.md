# 藍牙更新錶 App ／ Updating the watch app over Bluetooth

## 為什麼 Why
Wear OS 的無線偵錯靠錶的 Wi-Fi，而錶很愛睡。作者有一段時間每次更新錶都要試十幾二十次：ping 得到、所有 TCP 埠都逾時；重開機後「ADB 偵錯」總開關又被關掉。
手機和錶之間的藍牙資料層（Wearable Data Layer）一直很穩，所以改走它。

Wireless debugging depends on the watch's Wi-Fi, which naps aggressively. The Bluetooth Data Layer between phone and watch was always reliable, so updates go that way.

## 路 The path
```
PC --USB(adb push)--> phone app (WatchUpdate.kt) --ChannelClient "/apk"--> watch (UpdateService.kt)
   --> PackageInstaller session --> system "Install?" prompt on the watch --> the user taps Install
```
- `watch-app/mobile/.../phone/WatchUpdate.kt`：讀 `files/watch-update.apk`，對每個連著的錶開 `/apk` 通道送檔。由 `MainActivity --es push_watch_apk 1` 觸發。
- `watch-app/wear/.../UpdateService.kt`：收檔 → 檢查套件名是自己 → 建 PackageInstaller session → 系統跳確認 → `UpdateResult` 記結果；Diag status 的 `update_last` 看得到走到哪。
- `bridge/install_watch.sh`：電腦端一鍵。送出去之後會去問錶，等到這一次的結果才收工。

## 怎麼用 How to run
```
PHONE_SERIAL=<手機的 adb 序號> bash bridge/install_watch.sh <錶的 APK>
```
- Windows 要在 **Git Bash** 裡跑。在 PowerShell 打 `bash` 可能會開到 WSL，那裡面沒有 adb。
- 要配的版本：手機 App 0.53 以後、錶 App 1.19 以後（這個倉庫現在附的兩個都可以）。
- 要能自動確認結果，先照 `config/watch_puller_config.example.json` 填好 `生理資料/手錶橋接/puller_config.json`：腳本是用 `bridge/call_phone.py` 走「電腦 → 手機 → 藍牙」去問錶的。沒填也送得出去，只是要自己看錶。
- 接了不只一支錶時，手機會每一支都送，但腳本只看第一支的回報。

Run it in **Git Bash** on Windows. It needs phone app 0.53+ and watch app 1.19+. To confirm the result by itself it asks the watch through `call_phone.py`, so fill in the config first; without it the APK is still sent, but you have to look at the watch.

| 結束碼 Exit | 意思 | 接下來 |
|---|---|---|
| 0 | 錶收好了，或已經裝好 | 錶上按「安裝」 |
| 1 | 沒成功，原因印在上面 | 照原因處理再送一次 |
| 3 | 不知道：時間到了，或問不到錶 | **先不要重送**，過兩分鐘再問一次錶 |

## 三個坑 Three traps
1. **Git Bash 會偷改路徑。** `/sdcard/…` 交給 Windows 的 `adb.exe` 之前，會被改成 `C:/Program Files/Git/sdcard/…`。檔案推不到手機，錯誤訊息又看不出是路徑被改了。要是沒有在這裡停下來，手機還會改送上一次留下來的舊檔，看起來像「更新了，可是什麼都沒變」。
   腳本在叫 adb 時設 `MSYS_NO_PATHCONV=1` 關掉它。關掉之後，電腦上的 `/c/Users/…` 也不會自動轉了，所以 APK 的路徑要先用 `cygpath` 轉好；只做前半，換一種寫法給路徑還是會失敗。
2. **錶會一直留著上一次的結果。** 錶還沒開始收，就會讀到上次的「裝好了」，被當成這次已經裝好。所以送之前先記下那一句（前面帶毫秒時間），之後只認跟它不一樣的。送之前問不到錶，就不替你下結論。
3. **太早說失敗，會害人重送，而重送是從頭來。** 十幾 MB 走藍牙，快的一分半、慢的三分半，所以最多等 4 分鐘。時間到了還在收，腳本會說「還在收，先不要重送」，跟「錶完全沒有反應」分開講。

On Windows, Git Bash rewrites `/sdcard/…` before `adb.exe` sees it; the watch keeps the result of the previous update; and a transfer takes 1.5–3.5 minutes, so do not resend early, because that starts over.

`bridge/test_install_watch.py` 用假的 adb 和假的錶把上面每一種情況都跑過，不需要真的裝置。

## 安全 Safety
- 只收**自己套件名**的 APK，和 `UpdateService.kt` 裡 `FACE_PKG` 寫的那一個錶面套件，別的丟掉；Android 本身只允許**同一把簽章**覆蓋更新。
- **一定要人在錶上按「安裝」**，程式不會自己裝。
- 第一次需要允許「安裝不明應用程式」：adb 那一次順手 `appops set <pkg> REQUEST_INSTALL_PACKAGES allow`，或第一次跳出時在錶上允許。

## 第一次還是要 adb Bootstrapping
錶上原本的 App 不會收更新，所以含 `UpdateService` 的那一版要用 adb 裝一次。在自己的 Wi-Fi 上連不到錶時，可以用**電腦的行動熱點**讓錶直連電腦（熱點密碼先暫時設成只有小寫字母的，錶的鍵盤很難找到數字，裝完再改回來；錶重開後記得打開「ADB 偵錯」總開關）。之後就都走藍牙。

## 實測 Verified
- 手機送、錶收、按安裝這一段，作者每次更新錶都走，在真的錶上驗過很多次：12.9 MB 左右，收完要一分半到三分半，跳出安裝確認，按下後 `update_last` = 「裝好了 ✅」。
- 腳本現在這一版（關掉改路徑、比對上一次的結果、等 4 分鐘）是用假的 adb 和假的錶測的，**還沒有在真機上驗過**。
