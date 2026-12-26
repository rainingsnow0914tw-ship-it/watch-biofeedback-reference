#!/bin/sh
# 配對 + 連線 + 安裝 + 驗證。**只需要人念出六位數配對碼。**
#
# 用法：  sh 配對並裝新版.sh 123456
#
# ── 為什麼會需要配對 ──────────────────────────────────────
#
# 有一次無線偵錯開著，電腦也看得到手錶在廣播，而且：
#     ping        通（延遲忽高忽低）
#     TCP 連線    通
#     同一個網段
#     adb connect **failed**
#
# 網路層全部通、只有 adb 連不上 → **不是網路問題，是這台電腦的 adb 金鑰
# 已經不被手錶信任了**：之前的系統大更新，把配對記錄清掉了。
#
# ⚠ 遠端幫別人裝，要先想到這一條：**系統大版本更新會清掉無線偵錯的配對**
#   （不只是把開關關掉 —— 開關開回來也還是連不上，要重新配對）。
#   而配對碼只顯示在錶面上，遠端一定要有人在旁邊念。
#
# 配對埠不用念 —— 打開配對畫面時，手錶會廣播 `_adb-tls-pairing._tcp`，
# 這支自己去撈。能自動的就不要叫人做。

. "$(dirname "$0")/adb_path.sh"
export ADB
HERE="$(dirname "$0")"
CODE="$1"

[ -n "$CODE" ] || { echo "用法：sh 配對並裝新版.sh <六位數配對碼>"; exit 1; }

echo "① 找配對服務（配對畫面要開著，最多等 2 分鐘）"
PAIR=""
i=0
while [ $i -lt 24 ]; do
  PAIR=$("$ADB" mdns services 2>/dev/null | tr -d '\r' | grep "_adb-tls-pairing" | awk '{print $NF}' | head -1)
  [ -n "$PAIR" ] && break
  i=$((i+1)); sleep 5
done
[ -n "$PAIR" ] || { echo "X 沒看到配對服務 —— 錶上的『使用配對碼配對裝置』畫面要開著"; exit 1; }
echo "   找到 $PAIR"

echo "② 配對"
# 用回答判斷，不用離開碼：後面接了管線，離開碼是最後那一段的，永遠都是成功
OUT=$("$ADB" pair "$PAIR" "$CODE" 2>&1 | tr -d '\r')
echo "   $OUT"
case "$OUT" in
  *Successfully*) ;;
  *) echo "X 配對失敗（碼可能過期，畫面重開一次會給新的）"; exit 1 ;;
esac

echo "③ 連線"
CONN=$("$ADB" mdns services 2>/dev/null | tr -d '\r' | grep "_adb-tls-connect" | awk '{print $NF}' | head -1)
[ -n "$CONN" ] && "$ADB" connect "$CONN" 2>&1 | tr -d '\r'
sleep 3

# 安裝和驗證跟另一支一樣，直接用它，不抄第二份
exec sh "$HERE/等手錶上線就裝新版.sh" 1
