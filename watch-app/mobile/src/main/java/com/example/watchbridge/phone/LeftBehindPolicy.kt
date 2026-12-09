package com.example.watchbridge.phone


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
