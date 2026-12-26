package com.example.watchbridge

/**
 * 🎤 在錶上講話時沒有網路，要怎麼救。純函式，離線測試在 TalkNetPolicyTest。
 *
 * 遇到的情況：手機留在房間裡，人走到別處才開口，接不到。兩個原因疊在一起：
 *   ① 錶連著手機藍牙時會把 Wi-Fi 關掉，走出藍牙範圍後，Wi-Fi 要十幾秒才接得上；當時只等 5 秒就放棄。
 *   ② 原本的救法是「放掉 Wi-Fi、改走藍牙」—— 那是手機在旁邊的做法；手機不在時，等於把唯一的路關掉。
 *
 * 規則：看當下有沒有藍牙這條路。
 *   有藍牙（手機在旁邊）→ 暫時放掉 Wi-Fi，走藍牙（BLUETOOTH）。
 *   沒藍牙（手機不在）  → 不放 Wi-Fi，主動要 Wi-Fi 並等它接上再聽（WAIT_WIFI），一輪最多等 WAIT_MAX_MS，最多 MAX_WAITS 輪。
 */
object TalkNetPolicy {
    const val WAIT_MAX_MS = 30_000L
    const val MAX_WAITS = 2

    enum class Act { BLUETOOTH, WAIT_WIFI, GIVE_UP }

    /** net＝TalkLog.netNow 的字串（"none"、"wifi"、"wifi+未驗證"、"bluetooth"…）；waits＝這次按下去已經等過幾輪 Wi-Fi。 */
    fun onOffline(net: String, waits: Int): Act = when {
        net.contains("bluetooth") -> Act.BLUETOOTH
        waits < MAX_WAITS -> Act.WAIT_WIFI
        else -> Act.GIVE_UP
    }

    /** 網路能用了嗎：有任何一條路而且驗證過（未驗證＝剛連上 AP、還上不了網）。 */
    fun ready(net: String): Boolean = net != "none" && net != "讀不到" && !net.contains("未驗證")

    fun timedOut(waitedMs: Long): Boolean = waitedMs >= WAIT_MAX_MS
}
