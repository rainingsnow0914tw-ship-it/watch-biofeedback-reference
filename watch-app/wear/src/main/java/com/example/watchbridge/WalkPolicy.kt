package com.example.watchbridge

/**
 * 🚶 走路相關的兩個判斷。純函式，離線測試在 WalkPolicyTest。
 *
 * ① 計步器停擺：實測某次走了十幾分鐘，加速度和心率一路都有，系統的計步器卻一步都沒動
 *    （看起來是感測中樞到 Android 那一段斷了，沒有證實）。
 *    → 自己註冊 TYPE_STEP_COUNTER；連續 5 分鐘「像走路」計步器卻一步都沒動 → 記 step_stall、重註冊一次。
 *
 * ② 忘了帶手機：戴著、在走路、跟手機的藍牙斷了 2 分鐘以上、而且錶沒連著 Wi-Fi → 強震＋「📱 手機沒帶？」。
 *    同一次斷線只提醒一次。「沒連著 Wi-Fi」這道閘不能省：在室內走來走去，動作量一樣會到走路的門檻。
 *
 * 「走路的一分鐘」門檻是拿一支錶的紀錄定的：走路時，每分鐘動作量幾乎都在 400 以上、靜止比例很低；
 *    坐著、做家事的時候很少到這麼高。換錶、換戴法都可能不一樣，拿自己走一段路的紀錄再調。
 */
object WalkPolicy {
    const val WALK_ACTIVITY = 400.0
    const val WALK_STILL_MAX = 0.25

    fun isWalkingMinute(activity: Double, stillRatio: Double): Boolean =
        !activity.isNaN() && !stillRatio.isNaN() && activity >= WALK_ACTIVITY && stillRatio <= WALK_STILL_MAX

    // ── ① 計步器停擺 ──
    const val STALL_WALK_MIN = 5
    const val STALL_REREG_GAP_MS = 30 * 60_000L

    /**
     * walkStreak＝連續幾分鐘像走路；stepsSinceStreakStart＝這段期間計步器增加了幾步（沒收到事件＝0）。
     * sensorPresent＝這支錶有 TYPE_STEP_COUNTER；permitted＝ACTIVITY_RECOGNITION 有給（沒給的話停擺是權限問題，不是感測器）。
     */
    fun isStepStall(walkStreak: Int, stepsSinceStreakStart: Long, sensorPresent: Boolean, permitted: Boolean): Boolean =
        sensorPresent && permitted && walkStreak >= STALL_WALK_MIN && stepsSinceStreakStart <= 0

    fun shouldReregister(stall: Boolean, sinceLastReregMs: Long): Boolean =
        stall && sinceLastReregMs >= STALL_REREG_GAP_MS

    // ── ② 忘了帶手機 ──
    const val PHONE_AWAY_MS = 2 * 60_000L
    const val RECENT_WALK_MIN = 2   // 最近 3 分鐘裡至少 2 分鐘像走路

    fun shouldAlertPhoneLeft(
        phoneAwayMs: Long, recentWalkMinutes: Int, onWifi: Boolean, worn: Boolean, charging: Boolean,
        alreadyAlertedThisDisconnect: Boolean,
    ): Boolean =
        phoneAwayMs >= PHONE_AWAY_MS && recentWalkMinutes >= RECENT_WALK_MIN &&
            !onWifi && worn && !charging && !alreadyAlertedThisDisconnect
}
