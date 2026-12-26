#!/bin/sh
# 把停掉的「軟體更新」相關東西全部打開。
#
# 為什麼會想停：系統大更新會重開機，還可能清掉通知監聽的授權、
# 無線偵錯的配對、三星 SDK 的開發者模式（前兩樣真的發生過），所以寧可自己挑時間更新。
#
# ⚠ 停掉的代價要講清楚：**連安全性更新也收不到了。**
#   哪天要收，跑這支就回來。
#
# 用法：  sh 更新鎖還原.sh
. "$(dirname "$0")/adb_path.sh"
W=$(sh "$(dirname "$0")/adb_target.sh" watch) || exit 1
for p in com.wssyncmldm com.sec.android.soagent; do
  R=$("$ADB" -s "$W" shell "pm enable $p" < /dev/null 2>&1 | tr -d '\r')
  case "$R" in *enabled*) echo "  OK 打開 $p";; *) echo "  X  $p → $R";; esac
done
"$ADB" -s "$W" shell "settings put global setting_show_badge_for_fota 1" < /dev/null
echo "更新提示徽章也開回來了。"
echo
echo "⚠ 另外兩道鎖**沒有動**（它們只擋自動安裝，平常可以留著）："
echo "   galaxy_system_update_block   = 1   （擋自動安裝）"
echo "   ota_disable_automatic_update = 1"
echo "   要收更新的話這兩個也要設回 0。"
