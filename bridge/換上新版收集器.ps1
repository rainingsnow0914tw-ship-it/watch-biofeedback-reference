# 換上新版收集器 —— 改過 hc_puller.py 之後，把正在跑的那一份換成新的。
#
# 為什麼不直接「結束所有 pythonw.exe」：背景可能同時有好幾個 pythonw（watch_puller 也是），
# 關錯一個，另一條管路就安靜地停了，而且不會有人發現。
# 所以這支只認「指令列裡寫著這個資料夾的 hc_puller.py」的那一個，剛好一個才動手；
# 零個、兩個、或看不到指令列，都停下來說原因，不猜。
# 換完也不看「有沒有叫起來」，要看到新的程序、而且日誌裡多了一行新的啟動記號才算數。
#
# 它只認得由 啟動收資料.bat（或 run-health-puller-hidden.vbs）叫起來的那一份。
# 用工作排程器跑的不需要這支：直接結束那個 pythonw，五分鐘內排程會自己叫新的起來（docs/DEVELOPMENT.md）。
#
# 用法：
#     .\換上新版收集器.ps1                    只看不動（預設），列出它會做什麼
#     .\換上新版收集器.ps1 -DryRun:$false     真的換
#     .\換上新版收集器.ps1 -TestLogic         用假資料檢查判斷邏輯，不碰任何真的程序
#
# ⚠ 這個檔要存成「有 BOM 的 UTF-8」：Windows PowerShell 5.1 看不到 BOM 就會用系統的舊編碼讀，
#   下面的中文檔名會變成亂碼，找不到檔案。
[CmdletBinding()]
param([switch]$DryRun = $true, [switch]$TestLogic)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$Bridge = $PSScriptRoot
$Collector = Join-Path $Bridge 'hc_puller.py'
$Launcher = Join-Path $Bridge 'run-health-puller-hidden.vbs'
$Bat = Join-Path $Bridge '啟動收資料.bat'
$Log = Join-Path (Split-Path $Bridge -Parent) '生理資料\puller.log'
$Lock = Join-Path $Bridge '.hc-replace.lock'

function Find-HcProcess {
    param([object[]]$Processes, [string]$ScriptPath)
    $found = @()
    foreach ($proc in $Processes) {
        if ($proc.Name -ine 'pythonw.exe') { continue }
        if ([string]::IsNullOrWhiteSpace($proc.CommandLine)) {
            throw "Cannot inspect pythonw PID $($proc.ProcessId); refusing to guess."
        }
        # Accept only the verified launcher signature, with exact argument boundaries.
        $tokens = @([regex]::Matches($proc.CommandLine, '"[^"]*"|[^\s"]+') | ForEach-Object { $_.Value.Trim('"') })
        if (@($proc.CommandLine.ToCharArray() | Where-Object { $_ -eq '"' }).Count % 2 -ne 0) {
            throw 'Unbalanced command-line quotes; refusing to guess.'
        }
        if ($tokens.Count -lt 2) { continue }
        if ([IO.Path]::GetFileName($tokens[1]) -ine 'hc_puller.py') { continue }
        if (-not [IO.Path]::IsPathRooted($tokens[1])) { throw 'HC script path is relative; cannot verify ownership.' }
        if ([IO.Path]::GetFullPath($tokens[1]) -ine [IO.Path]::GetFullPath($ScriptPath)) { continue }
        if ($tokens.Count -ne 5 -or $tokens[2] -cne '--interval' -or $tokens[3] -cne '10' -or $tokens[4] -cne '--log') {
            throw 'HC arguments differ from the verified launcher; refusing to stop it.'
        }
        if ([IO.Path]::GetFileName($tokens[0]) -ine 'pythonw.exe') { throw 'Unexpected executable in HC command line.' }
        $found += $proc
    }
    return $found
}
function Get-UniqueHc {
    param([object[]]$Processes)
    $hits = @(Find-HcProcess -Processes $Processes -ScriptPath $Collector)
    if ($hits.Count -ne 1) { throw "Expected exactly one HC PID; found $($hits.Count). No action taken." }
    return $hits[0]
}
function Read-Processes {
    # Access denied or incomplete command lines must terminate before mutation.
    return @(Get-CimInstance Win32_Process -Filter "Name='pythonw.exe'" -ErrorAction Stop)
}
function Assert-LaunchChain {
    foreach ($path in @($Collector,$Launcher,$Bat)) {
        if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { throw "Required file missing: $path" }
    }
    $batText = Get-Content -LiteralPath $Bat -Raw
    $starts = @($batText -split '\r?\n' | Where-Object { $_ -match '^start\s' })
    if ($starts.Count -ne 1 -or $starts[0] -cne 'start "" /b "%PY%" "%~dp0hc_puller.py" --interval 10 --log') { throw 'BAT launch signature changed.' }
}
function Invoke-LogicTests {
    $fixture = [pscustomobject]@{Name='pythonw.exe';ProcessId=12345;CommandLine=('"C:\Python\pythonw.exe" "'+$Collector+'" --interval 10 --log');ExecutablePath='C:\Python\pythonw.exe'}
    foreach ($count in @(0,1,2)) {
        $items = @(); for ($i=0;$i -lt $count;$i++) { $items += [pscustomobject]@{Name=$fixture.Name;ProcessId=(12345+$i);CommandLine=$fixture.CommandLine;ExecutablePath=$fixture.ExecutablePath} }
        $accepted = $false
        try { $null = Get-UniqueHc -Processes $items; $accepted = $true } catch { if ($count -eq 1) { throw } }
        if ($accepted -ne ($count -eq 1)) { throw "FAIL count=$count" }
        Write-Output "PASS fake PID count=$count accepted=$accepted"
    }
    foreach ($command in @($null, 'pythonw.exe hc_puller.py --interval 10 --log', ('pythonw.exe "'+$Collector+'" --interval 10 --logger'))) {
        $bad = [pscustomobject]@{Name='pythonw.exe';ProcessId=999;CommandLine=$command}
        $blocked = $false
        try { $null = Get-UniqueHc -Processes @($bad) } catch { $blocked = $true }
        if (-not $blocked) { throw 'FAIL unsafe signature accepted' }
        Write-Output 'PASS unsafe/unknown signature blocked'
    }
    Write-Output 'PASS TestLogic: no real processes queried, stopped or started.'
}

if ($TestLogic) {
    if (-not $DryRun) { throw 'TestLogic requires DryRun.' }
    Invoke-LogicTests
    return
}
$lockStream = $null
$stopped = $false
try {
    Write-Output ('Mode: ' + $(if ($DryRun) { 'DryRun (no mutation)' } else { 'LIVE (explicit -DryRun:$false)' }))
    $target = Get-UniqueHc -Processes @(Read-Processes)
    Assert-LaunchChain
    Write-Output "Verified unique HC PID: $($target.ProcessId)"
    if ($DryRun) {
        Write-Output "Would stop ONLY PID $($target.ProcessId) after rechecking its identity."
        Write-Output "Would start ONCE: wscript.exe //B //NoLogo $Launcher"
        Write-Output "Would verify one NEW HC PID plus a NEW startup marker in $Log within 60 seconds."
        Write-Output 'DryRun complete. No stop, start, copy, lock or log write occurred.'
        return
    }
    # Serialize this button only; do not claim to guard independent Startup triggers.
    $lockStream = [IO.File]::Open($Lock,[IO.FileMode]::OpenOrCreate,[IO.FileAccess]::ReadWrite,[IO.FileShare]::None)
    $again = Get-UniqueHc -Processes @(Read-Processes)
    if ($again.ProcessId -ne $target.ProcessId -or $again.CommandLine -cne $target.CommandLine) { throw 'PID/command changed; refusing to stop.' }
    Assert-LaunchChain
    $beforeText = if (Test-Path -LiteralPath $Log) { [IO.File]::ReadAllText($Log,[Text.Encoding]::UTF8) } else { '' }
    $beforeMarkers = @([regex]::Matches($beforeText,'(?m)^===== 啟動 ([^\r\n]+) =====\r?$') | ForEach-Object {$_.Value})
    $startedAt = [DateTimeOffset]::Now
    Stop-Process -Id $target.ProcessId -ErrorAction Stop
    $stopped = $true
    $deadline = [DateTime]::UtcNow.AddSeconds(10)
    do {
        if (-not (Get-Process -Id $target.ProcessId -ErrorAction SilentlyContinue)) { break }
        if ([DateTime]::UtcNow -ge $deadline) { throw 'Old PID did not exit; launcher not run.' }
        Start-Sleep -Milliseconds 250
    } while ($true)
    if (@(Find-HcProcess -Processes @(Read-Processes) -ScriptPath $Collector).Count -ne 0) { throw 'Another HC already exists; launcher not run.' }
    $null = Start-Process -FilePath "$env:WINDIR\System32\wscript.exe" -ArgumentList @('//B','//NoLogo', ('"'+$Launcher+'"')) -WindowStyle Hidden -PassThru -ErrorAction Stop
    $deadline = [DateTime]::UtcNow.AddSeconds(60)
    do {
        $hits = @(Find-HcProcess -Processes @(Read-Processes) -ScriptPath $Collector)
        if ($hits.Count -gt 1) { throw 'Duplicate HC detected. No automatic retry or further killing.' }
        $fresh = $false
        if (Test-Path -LiteralPath $Log) {
            $logText = [IO.File]::ReadAllText($Log,[Text.Encoding]::UTF8)
            foreach ($match in [regex]::Matches($logText,'(?m)^===== 啟動 ([^\r\n]+) =====\r?$')) {
                $time = [DateTimeOffset]::MinValue
                if ($match.Value -notin $beforeMarkers -and [DateTimeOffset]::TryParse($match.Groups[1].Value,[ref]$time) -and $time -ge $startedAt) { $fresh = $true }
            }
        }
        if ($hits.Count -eq 1 -and $hits[0].ProcessId -ne $target.ProcessId -and $fresh) {
            Start-Sleep -Seconds 2
            $confirmed = Get-UniqueHc -Processes @(Read-Processes)
            if ($confirmed.ProcessId -ne $hits[0].ProcessId) { throw 'HC changed during confirmation.' }
            Write-Output "PASS: one new HC PID $($confirmed.ProcessId); new startup marker confirmed. Transport success still needs the normal collection check."
            return
        }
        if ([DateTime]::UtcNow -ge $deadline) { throw 'Startup verification timed out; no automatic retry.' }
        Start-Sleep -Milliseconds 500
    } while ($true)
} catch {
    Write-Output "STOP: $($_.Exception.Message)"
    if ($stopped) { Write-Output 'Old HC was stopped. Look at the reason above first; do not blindly rerun or kill all Python.' }
    throw
} finally {
    if ($null -ne $lockStream) { $lockStream.Dispose() }
}
