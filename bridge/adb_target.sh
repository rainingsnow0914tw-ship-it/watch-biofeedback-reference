#!/bin/sh
# 找指定裝置的 adb 序號。**找不到就回非零、絕不回空字串。**
#
# 用法：  W=$(sh adb_target.sh watch) || exit 1
#         W=$(sh adb_target.sh phone) || exit 1
#
# ── 為什麼不直接寫 W=$(adb devices | grep ... | cut -f1) ──────────────
#
#   手錶掉線的時候 $W 是空字串，而 **`adb -s ""` 不是「沒有目標」，
#   它會落到唯一連著的那一台**。真的發生過：本來要改手錶的設定，結果改到手機上，
#   而且還驗證通過了，因為只驗了「有沒有改成功」，沒有驗「改在對的機器上」。
#   所以這支找不到就回非零，呼叫的人一定要接 `|| exit 1`。
#
#   另外三個會讓「明明連著卻說找不到」的坑：
#   ① **`adb shell` 會吃掉 stdin** —— 放在 `while read` 迴圈裡，
#      它會把管線剩下的行全部吞光，所以迴圈只跑第一台就結束。
#      修法：`< /dev/null`。
#   ② **adb devices 的輸出是 CRLF** —— `cut -f1` 拿到的序號尾巴黏著 \r，
#      拿去 `adb -s` 會比對不到。修法：`tr -d '\r'`。
#   ③ **序號裡可能有空格**（無線偵錯撞名時，系統會加上「 (2)」）——
#      `for` 迴圈預設用空格切，會把一個序號切成兩半。修法：把 IFS 改成只認換行。
. "$(dirname "$0")/adb_path.sh"
WANT="${1:-watch}"

FOUND=""
# 先把清單抓進變數，不要邊跑迴圈邊讀管線
LIST=$("$ADB" devices 2>/dev/null | tail -n +2 | tr -d '\r' | awk -F'\t' '$2=="device"{print $1}')

IFS='
'
for s in $LIST; do
  m=$("$ADB" -s "$s" shell "getprop ro.product.model" < /dev/null 2>/dev/null | tr -d '\r\n')
  # 型號有時候是底線不是連字號（同一台手機回的是 SM_S...），只比對 SM-S* 會漏掉，所以兩種都收
  case "$m" in
    SM-R*|SM_R*|SM-L*|SM_L*)             [ "$WANT" = "watch" ] && FOUND="$s" ;;   # Galaxy Watch
    SM-[SFAGN]*|SM_[SFAGN]*)             [ "$WANT" = "phone" ] && FOUND="$s" ;;   # Galaxy 手機
  esac
  [ -n "$FOUND" ] && break
done

if [ -z "$FOUND" ]; then
  echo "找不到 $WANT（手錶＝SM-R／SM-L 開頭，手機＝SM-S／F／A／G／N 開頭）" >&2
  exit 1
fi
echo "$FOUND"
