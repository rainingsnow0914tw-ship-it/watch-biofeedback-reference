#!/bin/bash
# Update the watch app over Bluetooth (no Wi-Fi debugging, no pairing code). Reference version.
# 用藍牙更新錶 App：電腦 --USB--> 手機 App --藍牙(ChannelClient /apk)--> 錶 UpdateService --> 錶上跳「安裝」，按一下。
# Needs: phone app with WatchUpdate.kt, watch app with UpdateService.kt (the FIRST install of that watch build still needs adb once).
# Usage:  PHONE_SERIAL=<adb serial of your phone> bash install_watch.sh <watch.apk>
set -e
APK="$1"; [ -f "$APK" ] || { echo "APK not found: $APK"; exit 1; }
ADB="${ADB:-adb}"; PHONE="${PHONE_SERIAL:?set PHONE_SERIAL to your phone's adb serial}"
PKG="${PKG:-com.example.watchbridge}"
DST="/sdcard/Android/data/$PKG/files/watch-update.apk"
"$ADB" -s "$PHONE" push "$APK" "$DST"
"$ADB" -s "$PHONE" logcat -c
"$ADB" -s "$PHONE" shell am start -n "$PKG/.phone.MainActivity" -f 0x10008000 --es push_watch_apk 1 >/dev/null
sleep 6
"$ADB" -s "$PHONE" logcat -d -s WatchUpdate | tail -3
echo "13 MB over Bluetooth takes ~1–2 min. Then the watch shows the system install prompt — tap Install."
echo "Check progress: the watch Diag status field 'update_last'."
