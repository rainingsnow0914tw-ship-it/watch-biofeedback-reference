#!/bin/bash
# Update the watch app over Bluetooth (no Wi-Fi debugging, no pairing code). Reference version.
# 用藍牙更新錶 App：電腦 --USB--> 手機 App --藍牙(ChannelClient /apk)--> 錶 UpdateService --> 錶上跳「安裝」，按一下。
#
# Usage:  PHONE_SERIAL=<adb serial of your phone> bash install_watch.sh <watch.apk>
#         Windows: run it in Git Bash (typing `bash` in PowerShell may start WSL instead, which has no adb).
#
# Needs 要配的版本：
#   · 手機 App 0.53 以後（有 WatchUpdate.kt）、錶 App 1.19 以後（有 UpdateService.kt）。第一次裝到這一版還是要用 adb。
#   · 要能替你確認「錶收到了沒」，電腦要能用 call_phone.py 問錶：
#     先照 config/watch_puller_config.example.json 填好 生理資料/手錶橋接/puller_config.json。
#     沒填也送得出去，只是結果要自己看錶。
#
# Exit code 結束碼：0 錶收好了（或已經裝好）　1 沒成功，原因印在上面　3 不知道（時間到了，或問不到錶）

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APK="$1"; [ -f "$APK" ] || { echo "APK not found 找不到 APK：$APK"; exit 1; }
PHONE="${PHONE_SERIAL:?set PHONE_SERIAL to the adb serial of your phone (see: adb devices)}"
PKG="${PKG:-com.example.watchbridge}"
DST="/sdcard/Android/data/$PKG/files/watch-update.apk"
PYTHON="${PYTHON:-python}"
WAIT_SECONDS="${WAIT_SECONDS:-240}"      # 最多等多久。實測快的一分半、慢的三分半，所以抓 4 分鐘
POLL_SECONDS="${POLL_SECONDS:-10}"       # 多久問一次錶
SETTLE_SECONDS="${SETTLE_SECONDS:-6}"    # 手機 App 打開到真的開始送，大約要幾秒

. "$HERE/adb_path.sh"

# 坑一：Windows 的 Git Bash 會偷改路徑。/sdcard/… 交給 adb.exe 之前，會被改成 C:/Program Files/Git/sdcard/…，
#   檔案推不到手機，錯誤訊息又看不出是路徑被改了。要是沒有在這裡停下來，手機還會改送上一次留下來的舊檔，
#   看起來像「更新了，但什麼都沒變」。所以叫 adb 的時候把這個功能關掉。
#   關掉之後，電腦上的路徑（/c/Users/…）也不會自動轉了，adb.exe 看不懂，要自己先轉好。Mac、Linux 沒有這回事，這兩行不起作用。
command -v cygpath >/dev/null 2>&1 && APK="$(cygpath -m "$APK")"
phone() { MSYS_NO_PATHCONV=1 MSYS2_ARG_CONV_EXCL='*' "$ADB" -s "$PHONE" "$@"; }

# 問錶：最近一次更新走到哪一步（前面帶毫秒時間）、現在是第幾版。問不到就什麼都不印。接了不只一支錶，只看第一支。
watch_last() {
  (cd "$HERE" && "$PYTHON" -X utf8 call_phone.py --watch-diag status 2>/dev/null) | "$PYTHON" -X utf8 -c '
import json, sys
try:
    w = next(x for x in json.load(sys.stdin)["watches"] if x.get("ok") and "update_last" in x)
    line = (w["update_last"] or "從來沒有更新過") + "｜錶現在是 code " + str(w.get("version_code", "?"))
    sys.stdout.buffer.write(line.encode("utf-8"))
except Exception:
    pass'
}

# 坑二：錶會一直留著上一次的結果。不先記下來，錶還沒開始收，就會讀到上次的「裝好了」，當成這次已經裝好。
before=""
for _ in 1 2; do before="$(watch_last)"; [ -n "$before" ] && break; sleep 1; done
if [ -n "$before" ]; then
  echo "錶上一次的結果：$before"
else
  echo "⚠ 現在問不到錶。檔案照送，但沒辦法替你確認有沒有收好，等一下請自己看錶。"
  echo "  Cannot ask the watch. Sending anyway, but you will have to check the watch yourself."
fi

phone push "$APK" "$DST" || { echo "Push failed 推不到手機。USB 線有插嗎？adb devices 看得到 $PHONE 嗎？"; exit 1; }
phone logcat -c
# am start 找不到 App 也會回「成功」，只在字裡面說 Error，所以要看它說了什麼，不能只看結束碼。
started="$(phone shell am start -n "$PKG/.phone.MainActivity" -f 0x10008000 --es push_watch_apk 1 2>&1)"
case "$started" in
  *Error*) echo "$started"; echo "The phone app did not start 手機上的 App 打不開。有裝嗎？套件名是 $PKG 嗎？"; exit 1;;
esac
sleep "$SETTLE_SECONDS"
said="$(phone logcat -d -s WatchUpdate | tail -3)"
echo "$said"
case "$said" in
  *沒有連著的錶*|*送不出去*|*"沒有 /"*)
    echo "Not sent 手機沒有送出去（原因是上面那行）。先看手機和錶的藍牙有沒有連著，再送一次。"; exit 1;;
esac
[ -n "$before" ] || exit 3

echo "等錶收檔：十幾 MB 走藍牙，快的一分半、慢的三分半，最多等 $(( WAIT_SECONDS / 60 )) 分鐘。Waiting for the watch, up to $(( WAIT_SECONDS / 60 )) min."
end=$(( SECONDS + WAIT_SECONDS )); receiving=""; result=""
while [ "$SECONDS" -lt "$end" ]; do
  sleep "$POLL_SECONDS"
  now="$(watch_last)"
  echo "$(date +%T)  ${now:-（這一下問不到錶，等一下再問）}"
  [ -z "$now" ] && continue
  [ "${now%%｜*}" = "${before%%｜*}" ] && continue        # 還是上一次留下的那句＝這一次錶還沒動
  case "$now" in *開始接收*) receiving=1; continue;; esac
  result="$now"; break
done

case "$result" in
  *裝好了*)         echo "Installed 裝好了。"; exit 0;;
  *收好了*|*已跳出*) echo "Tap Install on the watch 錶收好了，等人按：看一下錶，按「安裝」。畫面沒跳出來的話，點錶上的那則通知。"; exit 0;;
  ?*)              echo "Not installed 這次沒有裝成，原因是上面最後那一行。"; exit 1;;
esac
# 坑三：時間到了，不等於失敗。太早說失敗，人就會重送，而重送是從頭來，剛剛收到的全部作廢，只會更慢。
if [ -n "$receiving" ]; then
  echo "時間到了，錶還在收。先不要重送，重送會從頭來。過兩分鐘再問一次。Still receiving: do NOT send again, that starts over. Ask again in 2 min:"
else
  echo "時間到了，錶沒有回報這一次的結果（上面最後那行是它現在的狀態）。這次不算成功，先看手機和錶有沒有連著，再問一次。No result for this update yet:"
fi
echo "  $PYTHON call_phone.py --watch-diag status    ← 看 update_last"
exit 3
