#!/bin/sh
# 把動過的按鍵／手勢設定全部設回原樣。
#
# 為什麼會動它們：把「首頁鍵按兩下」和「空中捏兩下」改成直接打開我們的 app，
# 不用找按鈕就能留下一筆。按鍵給「精確時刻」用，講話給「內容」用。
#
#   ⚠ 查感測器清單的時候，只看到轉手腕的那一項，就判斷這支錶沒有「捏兩下」。
#     **判斷錯了**，實際捏一下就成功。
#     教訓：**感測器清單裡沒有，不等於功能不存在** —— 手勢可以由軟體從
#     加速度計推算，不需要專門的感測器條目。查不到就說查不到，不要說「沒有」。
#
# 動過的：
#   setting_home_key_double_press        lastapp                → 記一筆
#   setting_gesture_launch_app           fixed/open_exercise_list → 記一筆
#   setting_gesture_launch_on            0                      → 1
#   setting_gesture_launch_selected_app  （空）                  → 記一筆
#
# ⚠ 箭頭左邊是某一支 Galaxy Watch 原本的值，別的型號可能不一樣。
#   改之前先跑 `python 設定差異.py 前`，把自己的原樣留下來。
#
# 為什麼要有這支：**改設定跟留退路是同一件事的兩半。**
# 按下去發現不對，應該是一行指令的事。
#
# 用法：  sh 按鍵手勢還原.sh
. "$(dirname "$0")/adb_path.sh"
W=$(sh "$(dirname "$0")/adb_target.sh" watch) || exit 1
"$ADB" -s "$W" shell "settings put global setting_home_key_double_press lastapp" < /dev/null
"$ADB" -s "$W" shell "settings put global setting_gesture_launch_app fixed/open_exercise_list" < /dev/null
"$ADB" -s "$W" shell "settings put global setting_gesture_launch_on 0" < /dev/null
"$ADB" -s "$W" shell "settings put global setting_gesture_launch_selected_app ''" < /dev/null
echo "全部設回原樣了。"
