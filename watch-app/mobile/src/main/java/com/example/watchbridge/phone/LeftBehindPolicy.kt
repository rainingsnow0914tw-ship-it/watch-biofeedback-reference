package com.example.watchbridge.phone

/**
 * 出門忘錶：要不要響（純判斷，離線測試在 LeftBehindPolicyTest）。
 *
 * 光看「藍牙斷了」會一直誤報：手機被別人帶出門、戴錶的人還在家，藍牙一樣會斷。
 * 所以藍牙斷了之後，還要看錶**最後的樣子**：
 *   在充電／已經脫下 → 響（錶留在家裡）
 *   戴在手上（而且是 30 分鐘內的新資料）→ 不響（錶好好戴著，被帶走的是手機）
 *   太久沒資料（沒電、關機）→ 響（不知道的時候寧可多叫一次）
 * 藍牙還連著：錶就在旁邊，不響。唯一例外是「已經離開家裡 Wi-Fi 兩分鐘、錶卻還在充電」——
 * 藍牙的範圍比門口還遠，人出門了它可能還沒斷 → 響。
 */
object LeftBehindPolicy {
    const val FRESH_MIN = 30L

    /** 回響鈴的原因（給通知內文）；null＝不響。ageMin＝錶最後一筆距今幾分鐘，-1＝沒有任何資料。 */
    fun reason(connected: Boolean, ageMin: Long, charging: Boolean, offBody: Boolean, leftWifi: Boolean): String? {
        val fresh = ageMin in 0..FRESH_MIN
        if (connected) return if (leftWifi && fresh && charging) "錶最後一筆（${ageMin} 分鐘前）還在充電" else null
        return when {
            fresh && charging -> "錶最後一筆（${ageMin} 分鐘前）還在充電"
            fresh && offBody -> "錶最後一筆（${ageMin} 分鐘前）是脫下來的"
            fresh -> null
            ageMin < 0 -> "錶的藍牙沒連上，也一直沒收到錶的資料"
            else -> "錶的藍牙沒連上，而且 ${ageMin} 分鐘沒收到錶的資料"
        }
    }
}
