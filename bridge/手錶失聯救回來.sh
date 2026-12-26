#!/bin/sh
# 手錶跟手機失聯的時候，試著一鍵救回來。
#
# ── 為什麼要有這支（有一次六個多小時的資料卡在手錶裡）──────────────
#
# 症狀：手錶正常顯示、心率照收、電池正常，**但資料六個小時沒進手機**。
#      兩邊：  ACL BR/EDR:N（沒連線），但**配對紀錄都還在、藍牙都開著**
#
# 試錯過的方向，記下來省下一個人的時間：
#   ① 以為手錶的藍牙被關掉了 → 不是，查了是開著的
#   ② 以為 Wi-Fi 跟藍牙互斥、關掉 Wi-Fi 就會通 → 不是，關掉等 90 秒還是不通
#   ③ 重開手錶、兩邊藍牙關開、重開 Galaxy Wearable —— **全部沒用**
#
# 真正有效的是 **Galaxy Wearable 首頁那顆「連接」鈕**：按下去 15 秒內就通了，
# 卡在手錶裡的資料會自己補送，不用再做什麼。
#
#   這個失敗**在手錶上完全看不出來** —— 錶面正常、心率正常、電量正常。
#   而 Galaxy Wearable **不會自己重連，也不會主動通知**，它只是安靜地待在
#   「未連接」的畫面，等人去按。
#   **六小時裡唯一發現不對的，是我們自己寫的看門狗。**
#
# 要先設定（放環境變數，見 config/environment.example）：
#   WATCH_BLUETOOTH_MATCH   你的錶在 dumpsys bluetooth_manager 那一行的片段（例：XX:XX(Public）
#   WEARABLE_CONNECT_XY     那顆「連接」鈕在你手機上的座標（例："540 830"）。
#                           螢幕剛好是 1440x3120 的不用設；別的尺寸沒設就不按，因為會按到別的東西。
#
# 用法：  sh 手錶失聯救回來.sh

. "$(dirname "$0")/adb_path.sh"
P=$(sh "$(dirname "$0")/adb_target.sh" phone) || exit 1
PKG=com.samsung.android.app.watchmanager
BT="${WATCH_BLUETOOTH_MATCH:?請先設定 WATCH_BLUETOOTH_MATCH（見 config/environment.example）}"

echo "① 現在連著嗎"
S=$("$ADB" -s "$P" shell "dumpsys bluetooth_manager 2>/dev/null | grep -m1 '$BT'" < /dev/null 2>&1 | tr -d '\r' | grep -oE "ACL BR/EDR:.")
echo "   $S"
case "$S" in *:Y*) echo "   已經連著，不用救。"; exit 0;; esac

# ⚠ 座標跟著螢幕尺寸走。只認得量過的那一種，別的尺寸要自己設，不猜。
SIZE=$("$ADB" -s "$P" shell "wm size" < /dev/null 2>/dev/null | tr -d '\r' | grep -oE '[0-9]+x[0-9]+' | tail -1)
XY="$WEARABLE_CONNECT_XY"
[ -z "$XY" ] && [ "$SIZE" = "1440x3120" ] && XY="718 1103"
if [ -z "$XY" ]; then
  echo "   這支手機的螢幕是 ${SIZE:-不知道}，還不知道「連接」鈕在哪，所以不按。"
  echo "   請自己到 Galaxy Wearable 按「連接」；想讓它自動按，量好座標設 WEARABLE_CONNECT_XY。"
  exit 1
fi

echo "② 打開 Galaxy Wearable"
"$ADB" -s "$P" shell "monkey -p $PKG 1" < /dev/null >/dev/null 2>&1
sleep 6

# ⚠ 版面會隨版本與字級改變，同一個座標改版之後可能點到別的東西。
#   所以按之前先存一張截圖：沒連上的時候，看它就知道那一下按在哪裡。
echo "③ 按之前先截圖存證"
TMP="${TMPDIR:-/tmp}/gw_$$.png"
"$ADB" -s "$P" exec-out screencap -p > "$TMP" 2>/dev/null
echo "   截圖存在 $TMP"

echo "④ 按「連接」（$XY）"
"$ADB" -s "$P" shell "input tap $XY" < /dev/null 2>&1 | tr -d '\r'

echo "⑤ 等連線（最多 2 分鐘）"
i=0
while [ $i -lt 8 ]; do
  sleep 15; i=$((i+1))
  S=$("$ADB" -s "$P" shell "dumpsys bluetooth_manager 2>/dev/null | grep -m1 '$BT'" < /dev/null 2>&1 | tr -d '\r' | grep -oE "ACL BR/EDR:.")
  echo "   $((i*15))s：${S:-未出現}"
  case "$S" in *:Y*) echo "   OK 連上了。佇列會自己補送，看檔案變大就是在補。"; exit 0;; esac
done
echo "   X 兩分鐘還沒連上 —— 看一下剛才那張截圖（$TMP），那顆鈕可能不在 $XY"
exit 1
