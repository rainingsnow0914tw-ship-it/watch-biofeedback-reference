# 藍牙更新錶 App ／ Updating the watch app over Bluetooth

## 為什麼 Why
Wear OS 的無線偵錯靠錶的 Wi-Fi，而錶很愛睡。作者有一個多月每次更新錶都要試十幾二十次：ping 得到、所有 TCP 埠都逾時；重開機後「ADB 偵錯」總開關又被關掉。
手機和錶之間的藍牙資料層（Wearable Data Layer）一直很穩，所以改走它。

Wireless debugging depends on the watch's Wi-Fi, which naps aggressively. The Bluetooth Data Layer between phone and watch was always reliable, so updates go that way.

## 路 The path
```
PC --USB(adb push)--> phone app (WatchUpdate.kt) --ChannelClient "/apk"--> watch (UpdateService.kt)
   --> PackageInstaller session --> system "Install?" prompt on the watch --> the user taps Install
```
- `watch-app/mobile/.../phone/WatchUpdate.kt`：讀 `files/watch-update.apk`，對每個連著的錶開 `/apk` 通道送檔。由 `MainActivity --es push_watch_apk 1` 觸發。
- `watch-app/wear/.../UpdateService.kt`：收檔 → 檢查套件名是自己 → 建 PackageInstaller session → 系統跳確認 → `UpdateResult` 記結果；Diag status 的 `update_last` 看得到走到哪。
- `bridge/install_watch.sh`：電腦端一鍵。

## 安全 Safety
- 只收**自己套件名**的 APK，別的丟掉；Android 本身只允許**同一把簽章**覆蓋更新。
- **一定要人在錶上按「安裝」**，程式不會自己裝。
- 第一次需要允許「安裝不明應用程式」：adb 那一次順手 `appops set <pkg> REQUEST_INSTALL_PACKAGES allow`，或第一次跳出時在錶上允許。

## 第一次還是要 adb Bootstrapping
錶上原本的 App 不會收更新，所以含 `UpdateService` 的那一版要用 adb 裝一次。作者那次在家裡網路上連不到錶，最後用**電腦的行動熱點**讓錶直連電腦才裝上（熱點密碼用全小寫字母——錶的鍵盤找不到數字；錶重開後記得打開「ADB 偵錯」總開關）。之後就都走藍牙。

## 實測 Verified
2026-12-06：送 12.9 MB，約 2 分鐘收完、跳出安裝確認、按下後 `update_last` = 「裝好了 ✅」。
