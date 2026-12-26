# 找 adb。這個資料夾裡每一支 .sh 都從這裡拿，自己不要再寫一份：  . "$(dirname "$0")/adb_path.sh"
#
# 環境變數 ADB 有指定，就只用那一支（完整路徑、或 PATH 裡的名字都可以），找不到就說找不到，不偷偷換成別支。
# 沒指定才自己找，順序跟 裝置.py 一樣：先看 Android Studio 裝的那一支，再看 PATH。
# 順序要一樣，是因為兩支版本不同的 adb 會互相把對方的服務停掉，看起來就像手機一直斷線。
if [ -z "$ADB" ]; then
  ADB="${LOCALAPPDATA:-$HOME/AppData/Local}/Android/Sdk/platform-tools/adb.exe"
  [ -f "$ADB" ] || ADB=adb
fi
# 沒有 adb 要在這裡就講。往下走的話，會變成「找不到手機」，人就會一直去查那條好好的線。
command -v "$ADB" >/dev/null 2>&1 || [ -f "$ADB" ] || {
  echo "adb not found 找不到 adb。裝 Android platform-tools，或用環境變數 ADB 告訴我它在哪。" >&2
  exit 1
}
