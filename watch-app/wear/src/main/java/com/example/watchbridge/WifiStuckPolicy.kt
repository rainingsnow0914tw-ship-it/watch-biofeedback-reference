package com.example.watchbridge

/**
 * 📶 錶的 Wi-Fi「開著但掃不到」：偵測＋處理。純函式，離線測試在 WifiStuckPolicyTest。
 *
 * 實測某次的樣子：Wi-Fi 一直是開的，掃描卻連續 51 次全部失敗、0 次成功；把 Wi-Fi 關掉再打開，幾秒內就連上了。
 *   → **驅動卡住，介面重起就好**。「保持 Wi-Fi」只是 requestNetwork，radio 本來就開著，救不了這種。
 *
 * 一般 App 在 Android 10 以後不能直接開關 Wi-Fi。能做的：
 *   A. 沒充電時：放掉我們的 Wi-Fi 請求 → 藍牙連著的話，系統會把 radio 關掉 → 20 秒後再要 → radio 重起，等於手動關開一次。
 *      ⚠ 還沒在真機上驗過（遇到的那次正在充電；充電時系統會一直讓 Wi-Fi 開著，這招沒有用）。
 *   B. 充電中、或 A 做過兩次還是不行：發一則**安靜的**通知（不震、不跳卡），請人手動關開一次。
 *
 * ⚠ 偵測分不出「真的卡住」和「人在外面、附近沒有認得的 Wi-Fi」—— 所以 A 最多兩次，B 的字也寫得保留。
 */
object WifiStuckPolicy {
    const val STUCK_AFTER_MS = 15 * 60_000L
    const val CYCLE_GAP_MS = 15 * 60_000L
    const val MAX_CYCLES = 2
    const val CYCLE_PAUSE_MS = 20_000L

    enum class Act { NONE, CYCLE, NOTIFY }

    fun isStuck(radioOn: Boolean, keepWanted: Boolean, onWifiNetwork: Boolean, noWifiForMs: Long): Boolean =
        radioOn && keepWanted && !onWifiNetwork && noWifiForMs >= STUCK_AFTER_MS

    fun decide(stuck: Boolean, charging: Boolean, cyclesThisEpisode: Int, sinceLastCycleMs: Long, notifiedThisEpisode: Boolean): Act = when {
        !stuck -> Act.NONE
        !charging && cyclesThisEpisode < MAX_CYCLES -> if (sinceLastCycleMs >= CYCLE_GAP_MS) Act.CYCLE else Act.NONE
        !notifiedThisEpisode -> Act.NOTIFY
        else -> Act.NONE
    }
}
