<#
  手機＋手錶 一步一步安裝 ／ Guided setup for the phone app and the watch app (Windows)

  為什麼有這支：照說明書從零裝，很容易卡上好幾個小時。卡住的地方大多是「沒人告訴你下一步按哪裡」：
  找不到 adb、Java 版本不對、沒有 gradlew、三星套件、手機要按「允許 USB 偵錯」、錶要配對碼。
  這支把那些檢查串起來：能自己修的自己修，要人按的就停下來用白話說按哪裡。

  用法（在 PowerShell 裡，從倉庫根目錄）：
    powershell -ExecutionPolicy Bypass -File tools\setup_phone_watch.ps1            # 全部走一遍
    powershell -ExecutionPolicy Bypass -File tools\setup_phone_watch.ps1 -CheckOnly # 只檢查，不編譯不安裝
    powershell -ExecutionPolicy Bypass -File tools\setup_phone_watch.ps1 -PhoneOnly # 只裝手機
    powershell -ExecutionPolicy Bypass -File tools\setup_phone_watch.ps1 -WatchOnly # 只裝錶（手機已裝好）

  它不會做的事：不碰你的帳號密碼、不幫你開三星 Health Sensor 開發者模式（三星規定要本人照官方說明開）、
  不設定電腦端的 bridge/ 收集器與鑰匙（那是下一段，見 docs/BUILD.md 的「二、電腦端」），不會沒問過就讓 App 知道你在哪裡。
#>
param([switch]$CheckOnly, [switch]$PhoneOnly, [switch]$WatchOnly)

$ErrorActionPreference = 'Continue'   # native tools (java, adb) print normal output on stderr; PowerShell 5.1 would treat that as fatal under 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
$App  = Join-Path $Root 'watch-app'
$Pkg  = 'com.example.watchbridge'
$script:Todo = New-Object System.Collections.ArrayList

function Say($t)  { Write-Host "  $t" }
function Ok($t)   { Write-Host "  [OK] $t" -ForegroundColor Green }
function Warn($t) { Write-Host "  [!]  $t" -ForegroundColor Yellow }
function Bad($t)  { Write-Host "  [X]  $t" -ForegroundColor Red }
function Step($n, $t) { Write-Host ""; Write-Host "== $n. $t ==" -ForegroundColor Cyan }
function Later($t) { [void]$script:Todo.Add($t) }
function Ask($q) {
    if ($CheckOnly) { return $false }
    $a = Read-Host "  $q (y/n)"
    return ($a -match '^(y|yes|是|好)$')
}
function WaitEnter($q) { if (-not $CheckOnly) { [void](Read-Host "  $q 好了按 Enter") } }

# ---------------------------------------------------------------- 1. adb
Step 1 '找 adb（電腦跟手機、手錶講話用的工具）'
$SdkCandidates = @($env:ANDROID_HOME, $env:ANDROID_SDK_ROOT, (Join-Path $env:LOCALAPPDATA 'Android\Sdk')) | Where-Object { $_ }
$Adb = $null
# 先看 SDK 裡的那一支，再看 PATH，跟 bridge\裝置.py 同一個順序：兩支版本不同的 adb 會互相把對方的服務停掉
foreach ($s in $SdkCandidates) { $p = Join-Path $s 'platform-tools\adb.exe'; if (-not $Adb -and (Test-Path $p)) { $Adb = $p } }
if (-not $Adb) { $cmd = Get-Command adb -ErrorAction SilentlyContinue; if ($cmd) { $Adb = $cmd.Source } }
if ($Adb) { Ok "adb：$Adb" }
else {
    Bad '找不到 adb。'
    Say '官方下載頁：https://developer.android.com/tools/releases/platform-tools'
    if (Ask '要我從 Google 官方網址下載 platform-tools 並解壓到 %LOCALAPPDATA%\Android\Sdk 嗎？') {
        $sdk = Join-Path $env:LOCALAPPDATA 'Android\Sdk'
        New-Item -ItemType Directory -Force $sdk | Out-Null
        $zip = Join-Path $env:TEMP 'platform-tools-latest-windows.zip'
        Invoke-WebRequest 'https://dl.google.com/android/repository/platform-tools-latest-windows.zip' -OutFile $zip
        Expand-Archive $zip -DestinationPath $sdk -Force
        $Adb = Join-Path $sdk 'platform-tools\adb.exe'
        if (Test-Path $Adb) { Ok "裝好了：$Adb" } else { Bad '解壓後還是找不到 adb.exe'; exit 1 }
    } else { Later '裝 adb（platform-tools）'; if (-not $CheckOnly) { exit 1 } }
}

# ---------------------------------------------------------------- 2. Java 21
Step 2 '找 Java 21（編譯用；新版 Android Studio 內建的 Java 25 跑不動這裡的 Gradle 8.14.3）'
function JavaMajor($jh) {
    $j = Join-Path $jh 'bin\java.exe'
    if (-not (Test-Path $j)) { return 0 }
    $v = (& $j -version 2>&1 | Select-Object -First 1) -as [string]
    if ($v -match '"(\d+)(\.\d+)*') { return [int]$Matches[1] } ; return 0
}
$JavaHome = $null
$javaCands = @($env:JAVA_HOME, 'C:\Program Files\Android\Android Studio\jbr') +
    @(Get-ChildItem 'C:\Program Files\Eclipse Adoptium', 'C:\Program Files\Java', 'C:\Program Files\Microsoft' -Directory -ErrorAction SilentlyContinue |
      Where-Object { $_.Name -match 'jdk-?21' } | ForEach-Object { $_.FullName })
foreach ($h in ($javaCands | Where-Object { $_ })) { if (-not $JavaHome -and (JavaMajor $h) -eq 21) { $JavaHome = $h } }
if ($JavaHome) { Ok "Java 21：$JavaHome"; $env:JAVA_HOME = $JavaHome }
else {
    Bad '找不到 Java 21。'
    Say '最簡單：winget install EclipseAdoptium.Temurin.21.JDK （微軟內建的安裝工具，裝官方 Temurin 21）'
    if (Ask '要我現在用 winget 裝 Java 21 嗎？') {
        winget install --id EclipseAdoptium.Temurin.21.JDK -e --accept-package-agreements
        $JavaHome = Get-ChildItem 'C:\Program Files\Eclipse Adoptium' -Directory -ErrorAction SilentlyContinue | Where-Object { $_.Name -match 'jdk-?21' } | Select-Object -First 1 -ExpandProperty FullName
        if ($JavaHome) { Ok "裝好了：$JavaHome"; $env:JAVA_HOME = $JavaHome } else { Bad '裝完還是找不到，關掉 PowerShell 重開再跑一次'; exit 1 }
    } else { Later '裝 Java 21'; if (-not $CheckOnly) { exit 1 } }
}

# ---------------------------------------------------------------- 3. Android SDK 位置
Step 3 '告訴 Gradle Android SDK 在哪（local.properties）'
$Sdk = $SdkCandidates | Where-Object { Test-Path (Join-Path $_ 'platforms') } | Select-Object -First 1
$lp = Join-Path $App 'local.properties'
if (Test-Path $lp) { Ok 'local.properties 已經有了' }
elseif ($Sdk) {
    if (-not $CheckOnly) { "sdk.dir=$($Sdk -replace '\\','\\\\' -replace ':','\:')" | Set-Content -Encoding ASCII $lp }
    Ok "SDK：$Sdk$(if ($CheckOnly) {'（-CheckOnly：沒寫檔）'} else {'（已寫進 watch-app\local.properties）'})"
} else {
    Bad '找不到完整的 Android SDK（要有 platforms 資料夾）。最簡單是裝 Android Studio，第一次開它會幫你下載 SDK：https://developer.android.com/studio'
    Later '裝 Android Studio／Android SDK'; if (-not $CheckOnly) { exit 1 }
}

# ---------------------------------------------------------------- 4. 三星套件
Step 4 '三星 Health Sensor SDK（錶讀心率、皮膚溫度要用；依授權不能放進倉庫）'
$aar = @(Get-ChildItem (Join-Path $App 'wear\libs') -Filter *.aar -ErrorAction SilentlyContinue)
# 沒有套件的人，可以照 FOR-AI.md 的 3e 放兩個頂替的小檔，錶 App 一樣編得過，只是少了皮膚溫度、心跳間隔、動作量
$StandIn = Test-Path (Join-Path $App 'wear\src\main\java\com\samsung\android\service\health\tracking\data\TrackerUserProfile.kt')
$CanWatch = $StandIn -or $aar.Count -gt 0
if ($aar.Count -gt 0) {
    Ok "找到套件：$($aar[0].Name)"
    if ($StandIn) { Warn '頂替用的小檔 TrackerUserProfile.kt 還在，會擋在真的套件前面。先照 FOR-AI.md 的 3e 換回來再編。' }
}
elseif ($StandIn) {
    Ok '沒有三星套件，用頂替的小檔編：可以對錶講話、有心率；不會有皮膚溫度、心跳間隔、動作量。'
}
else {
    Warn '沒有三星套件 → 這次只能裝手機 App，錶 App 編不過。'
    Say '1) 用三星帳號登入 https://developer.samsung.com/health/sensor 下載 Samsung Health Sensor SDK'
    Say "2) 把裡面的 .aar 放進 $(Join-Path $App 'wear\libs')（資料夾沒有就自己建）"
    Say '3) 錶上開 Health Sensor 開發者模式：照三星官方說明 https://developer.samsung.com/health/sensor/guide/developer-mode.html'
    Say '放好之後再跑一次這支，加 -WatchOnly。'
    Later '下載三星套件放進 watch-app\wear\libs，再跑 -WatchOnly'
}

if ($CheckOnly) {
    Step 5 '-CheckOnly：到這裡為止，沒編譯也沒安裝'
    if ($Adb) { & $Adb devices }   # 還沒有 adb 的人正是會跑 -CheckOnly 的那一群；空的 $Adb 拿去執行，會噴一段看不懂的紅字
    if ($Todo.Count) { Write-Host ""; Warn '還欠：'; $Todo | ForEach-Object { Say "- $_" } } else { Ok '檢查都過了，拿掉 -CheckOnly 再跑一次就會開始裝' }
    exit 0
}

# ---------------------------------------------------------------- 5. 編譯
Step 5 '編譯（第一次要下載 Gradle 和套件，大約 5～15 分鐘，之後很快）'
Push-Location $App
try {
    $tasks = @()
    if (-not $WatchOnly) { $tasks += ':mobile:assembleDebug' }
    if ($CanWatch -and -not $PhoneOnly) { $tasks += ':wear:assembleDebug' }
    if (-not $tasks) { Bad '沒有東西可以編（-WatchOnly 但沒有三星套件）'; exit 1 }
    & .\gradlew.bat @tasks
    if ($LASTEXITCODE -ne 0) { Bad "編譯失敗。把上面紅字最後 30 行貼給你的 AI，或記進 chores-helper\stuck-log.md"; exit 1 }
} finally { Pop-Location }
$PhoneApk = Join-Path $App 'mobile\build\outputs\apk\debug\mobile-debug.apk'
$WatchApk = Join-Path $App 'wear\build\outputs\apk\debug\wear-debug.apk'
Ok '編譯完成'

function Grant($serial, $perms) {
    foreach ($p in $perms) { & $Adb -s $serial shell pm grant $Pkg $p 2>$null | Out-Null }
}

# ---------------------------------------------------------------- 6. 手機
if (-not $WatchOnly) {
    Step 6 '裝到手機（用 USB 線）'
    Say '手機：設定 → 關於手機 → 軟體資訊 → 連點「版本號碼」7 下 → 回設定最下面「開發人員選項」→ 打開「USB 偵錯」。'
    Say '然後用 USB 線接電腦。手機跳出「允許 USB 偵錯嗎？」要按「允許」（勾「一律允許」比較省事）。'
    $Phone = $null
    for ($i = 0; $i -lt 3 -and -not $Phone; $i++) {
        WaitEnter '接好、按了允許，'
        $lines = & $Adb devices | Select-Object -Skip 1 | Where-Object { $_ -match '\S' -and $_ -notmatch ':\d+\s' -and $_ -notmatch '_adb-tls' }
        $auth  = $lines | Where-Object { $_ -match '\tdevice$' }
        if ($auth) { $Phone = ($auth | Select-Object -First 1) -replace '\s.*','' }
        elseif ($lines -match 'unauthorized') { Warn '手機看到了，但還沒按「允許」。看手機螢幕，沒跳就把線拔掉重插。' }
        else { Warn '沒看到手機。換一條線（有些線只能充電）、確認 USB 偵錯有開。' }
    }
    if (-not $Phone) { Bad '三次都沒接上，先停在這裡。'; exit 1 }
    Ok "手機：$Phone"
    & $Adb -s $Phone install -r $PhoneApk
    if ($LASTEXITCODE -ne 0) { Bad '手機安裝失敗。如果訊息有 INSTALL_FAILED_UPDATE_INCOMPATIBLE，代表手機上有舊版（不同簽章），先在手機上解除安裝再跑。'; exit 1 }
    Grant $Phone @('android.permission.POST_NOTIFICATIONS','android.permission.ACTIVITY_RECOGNITION',
                   'android.permission.RECORD_AUDIO','android.permission.BLUETOOTH_CONNECT')
    # 位置不順手代開，要問過。它只有設了雲端中轉站才用得到，而且一設定就會一直往上送（docs\SECURITY.md）
    $where = ''
    Say '手機 App 可以知道你在哪裡，但只有自己架了雲端中轉站才用得到。打開之後，中轉站一設定好，就每 5 分鐘送一次位置上去。'
    if (Ask '要打開位置權限嗎？不確定就按 n，以後在手機的設定裡隨時可以開') {
        Grant $Phone @('android.permission.ACCESS_COARSE_LOCATION','android.permission.ACCESS_FINE_LOCATION')
        $where = '、位置'
        Later '手機：「背景位置」Android 不准程式代開，要的話到手機設定裡，把這個 App 的位置改成「一律允許」'
    }
    & $Adb -s $Phone shell cmd deviceidle whitelist +$Pkg 2>$null | Out-Null   # 不要被省電殺掉
    # 一定要指名打開「阿寶橋接」那一頁：這個 App 有兩個圖示，只有它會開始收資料、產生鑰匙。
    # 用 monkey 的話，它是從所有圖示裡隨便挑一個來開
    & $Adb -s $Phone shell am start -n "$Pkg/.phone.MainActivity" 2>$null | Out-Null
    Ok "手機 App 裝好、打開了（「阿寶橋接」那個圖示）；通知、麥克風${where}權限已代開，也加進了省電白名單。"
    Later '手機：第一次裝的話，電腦要用的鑰匙剛剛印在日誌裡，只印這一次。現在就照 docs\BUILD.md 的「位址和鑰匙」抓下來'
    Later '手機：想讀三星判的睡眠，要自己開：設定裡搜尋「Health Connect」→ 應用程式權限 → 阿寶橋接 → 允許「睡眠」。App 不會跳出來問'
    Later '手機：「使用情況存取」想讓它知道你在用哪個 App 才開。一樣，設了中轉站就會跟著送上去'
}

# ---------------------------------------------------------------- 7. 手錶
if ($CanWatch -and -not $PhoneOnly) {
    Step 7 '裝到手錶（走無線偵錯；錶跟電腦要在同一個 Wi-Fi）'
    Say '錶：設定 → 關於手錶 → 軟體 → 連點「軟體版本」7 下 → 設定最下面「開發人員選項」→ 打開「ADB 偵錯」和「無線偵錯」。'
    Say '進「無線偵錯」→「配對新裝置」，錶上會出現 IP:埠 和 6 位數配對碼（配對碼一分鐘左右就換，看到就馬上輸入）。'
    $Watch = $null
    for ($i = 0; $i -lt 3 -and -not $Watch; $i++) {
        $pairAt = Read-Host '  錶上「配對新裝置」那頁的 IP:埠（像 192.168.x.x:37155，冒號後面五位數）'
        $code   = Read-Host '  6 位數配對碼'
        & $Adb pair $pairAt $code
        if ($LASTEXITCODE -ne 0) { Warn '配對沒過：配對碼可能過期了，回錶上重按「配對新裝置」再來一次。'; continue }
        $conn = Read-Host '  回到「無線偵錯」第一頁，上面寫的 IP:埠（跟剛剛的埠不一樣）'
        $out = (& $Adb connect $conn) -join ' '
        if ($out -match 'connected') { $Watch = $conn } else { Warn "連不上：$out" }
    }
    if (-not $Watch) { Bad '錶三次都沒接上，先停在這裡。手機那半已經好了，之後加 -WatchOnly 再跑。'; exit 1 }
    Ok "手錶：$Watch"
    Say '開始傳 APK 到錶上（十幾 MB，Wi-Fi 慢的話要一兩分鐘；錶螢幕暗掉可能會斷，裝的時候點一下錶面讓它亮著）'
    & $Adb -s $Watch install -r $WatchApk
    if ($LASTEXITCODE -ne 0) { Bad '錶安裝失敗。斷線的話重跑 -WatchOnly；簽章不同的話先在錶上解除安裝舊版。'; exit 1 }
    Grant $Watch @('android.permission.BODY_SENSORS','android.permission.ACTIVITY_RECOGNITION','android.permission.POST_NOTIFICATIONS',
                   'android.permission.RECORD_AUDIO','android.permission.READ_MEDIA_AUDIO','android.permission.HIGH_SAMPLING_RATE_SENSORS')
    & $Adb -s $Watch shell pm grant $Pkg android.permission.WRITE_SECURE_SETTINGS 2>$null | Out-Null
    & $Adb -s $Watch shell appops set $Pkg SYSTEM_ALERT_WINDOW allow 2>$null | Out-Null
    & $Adb -s $Watch shell appops set $Pkg REQUEST_INSTALL_PACKAGES allow 2>$null | Out-Null   # 之後可以走藍牙更新（bridge\install_watch.sh）
    & $Adb -s $Watch shell cmd deviceidle whitelist +$Pkg 2>$null | Out-Null
    # 跟手機一樣要指名：錶上有九個圖示，隨便開一個可能是「開關燈」或「阿寶電話」，資料卻一筆都不會開始收
    & $Adb -s $Watch shell am start -n "$Pkg/.MainActivity" 2>$null | Out-Null
    Ok '錶 App 裝好、打開了（「阿寶橋接」那個圖示）；感測器、通知、麥克風、浮動視窗、藍牙更新權限已代開。'
    Later '錶：「背景讀取身體感測器」Android 不准程式代開，錶上問的時候選「一律允許」'
    Later '錶：三星 Health Sensor 開發者模式要照三星官方說明自己開'
    Later '錶的 IP 之後會變；以後更新錶建議走藍牙：bridge\install_watch.sh（不用再配對）'
}

# ---------------------------------------------------------------- 結尾
Step 8 '結果'
foreach ($s in @($Phone, $Watch) | Where-Object { $_ }) {
    $v = (& $Adb -s $s shell dumpsys package $Pkg) | Select-String 'versionName=' | Select-Object -First 1
    Ok "$s 上的版本：$($v -replace '.*versionName=','')"
}
if ($Todo.Count) { Write-Host ""; Warn '剩下要本人按的：'; $Todo | ForEach-Object { Say "- $_" } }
Write-Host ""
Say '下一段是電腦端（bridge\ 的收集器、鑰匙、回話程式），見 docs\BUILD.md 的「二、電腦端」。'
Say '卡住的話，可以照 chores-helper\stuck-log.md 的格式記下來。'
