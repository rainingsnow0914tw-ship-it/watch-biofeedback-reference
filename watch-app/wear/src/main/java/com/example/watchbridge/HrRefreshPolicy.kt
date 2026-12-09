package com.example.watchbridge


object HrRefreshPolicy {
    /** 心率要用到的權限。少任何一個，背景就可能收不到。 */
    val NEEDED = listOf(
        "android.permission.BODY_SENSORS",
        "android.permission.BODY_SENSORS_BACKGROUND",
        "android.permission.health.READ_HEART_RATE",
        "android.permission.health.READ_HEALTH_DATA_IN_BACKGROUND",
    )

    /** 缺哪些（照 NEEDED 的順序）。查不到的當缺。 */
    fun missing(granted: Map<String, Boolean>): List<String> = NEEDED.filter { granted[it] != true }

    const val PERM_REPORT_EVERY_MS = 60 * 60_000L

    /** 缺的清單變了（含「從缺變不缺」）就馬上記；沒變的話每小時最多記一次，免得每分鐘洗版。 */
    fun shouldReportPerms(now: List<String>, lastReported: List<String>?, lastReportAt: Long, nowMs: Long): Boolean = when {
        lastReported == null -> now.isNotEmpty()
        now != lastReported -> true
        now.isEmpty() -> false
        else -> nowMs - lastReportAt >= PERM_REPORT_EVERY_MS
    }

    const val REREGISTER_MIN_GAP_MS = 2 * 60_000L

    
    fun shouldReregister(why: String, hrAgeMs: Long, sinceLastReregMs: Long, offBody: Boolean = false): Boolean = when {
        why == "remote" -> true
        why == "watchdog" && offBody -> false
        else -> hrAgeMs > REREGISTER_MIN_GAP_MS && sinceLastReregMs >= REREGISTER_MIN_GAP_MS
    }

    // ── 12-02 silent-3：Health Services availability 的短代號（CollectorService 從 DataTypeAvailability 換過來）──
    const val AVAIL_AVAILABLE = "available"
    const val AVAIL_ACQUIRING = "acquiring"
    const val AVAIL_OFF_BODY = "off_body"
    const val AVAIL_UNAVAILABLE = "unavailable"   // 其他（含重掛當下那一聲 UNAVAILABLE）

    /** HS 最後一句 OFF_BODY 多久之後不算數：跟 CollectorService.ONBODY_STALE_MS 同一個一小時（availability 過一小時就不可信）。 */
    const val OFF_BODY_RAW_STALE_MS = 60 * 60_000L

    
    fun isOffBody(availRaw: String, availAgeMs: Long, wearOff: Boolean, worn: Boolean): Boolean =
        !worn && (wearOff || (availRaw == AVAIL_OFF_BODY && availAgeMs <= OFF_BODY_RAW_STALE_MS))

    /**
     * hr_rereg_skip_offbody 記不記：同一段脫錶只記第一筆，不洗版。
     * 回 (這次要記嗎, 新的「這段已經記過」旗標)。不是脫錶 → 旗標歸零，下一段脫錶再記第一筆。
     * （心率回來時 CollectorService 也會把旗標歸零。）
     */
    fun offBodySkipLog(offBody: Boolean, alreadyLogged: Boolean): Pair<Boolean, Boolean> = when {
        !offBody -> false to false
        alreadyLogged -> false to true
        else -> true to true
    }

    /**
     * 看門狗每踢一次之前算：「重掛過還是卡著」連續第幾踢。
     * 卡著＝HS 最後一句是 ACQUIRING；或別的感測器說戴著（worn）時最後一句是 OFF_BODY ——
     *   12-02 複查：卡死時 HS 會 ACQUIRING／假 OFF_BODY 交替（11-18 19:40～20:43），舊寫法一遇到 OFF_BODY 就歸零，徹底重連一直數不到。
     * 心率還在、脫錶、充電中、或最後一句是 AVAILABLE／UNAVAILABLE／沒聽過 → 歸零。
     * 11-17 的樣子：每次重掛都冒「UNAVAILABLE→ACQUIRING」一對，下一踢時最後一句仍是 ACQUIRING，一整天都這樣。
     */
    fun nextAcqStreak(prev: Int, availRaw: String, hrFresh: Boolean, offBody: Boolean, charging: Boolean, worn: Boolean): Int {
        val stuck = availRaw == AVAIL_ACQUIRING || (worn && availRaw == AVAIL_OFF_BODY)
        return if (hrFresh || offBody || charging || !stuck) 0 else prev + 1
    }

    const val WORN_SKIN_MIN_C = 30.0
    const val WORN_SKIN_MAX_C = 40.0
    const val WORN_DELTA_MIN_C = 1.0
    const val WORN_TEMP_FRESH_MS = 45 * 60_000L
    const val WORN_MOTION_FRESH_MS = 5 * 60_000L
    const val WORN_MOTION_PEAK_MIN = 20.0

    /**
     * 不靠心率（心率正是壞掉的那個）判斷「戴著」：皮膚溫度＋溫差＋動作。
     * 門檻是拿真資料量的（Ultra 2，生理資料/手錶橋接）：
     *   11-17 卡死、戴著睡 02-07 時：皮膚 31.9～36.9（中位 34.2）、溫差 0.7～4.1（中位 2.8）、動作中位 11 最大 632
     *   11-17 卡死、白天：皮膚 30.5～35.7、溫差中位 3.5、動作中位 131
     *   12-01 脫錶 19:30-21:00：皮膚中位 27.4、溫差中位 0.5、動作中位 6.2（放桌上幾乎不動）
     * motionPeak＝這一段（上次歸零以來）每分鐘動作量的最大值：桌上的錶一小時都在 6～7 附近，戴著睡也會翻身。
     * 皮膚 > 40 多半是剛下充電座的錶身熱，這一踢先不算，下一踢再看。
     * 任一項拿不到（NaN、太舊）→ false＝不做。誤判的代價很小：最多晚一點做、或多做一次沒用的重連。
     */
    fun wornByOtherSensors(skinC: Double, deltaC: Double, tempAgeMs: Long, motionAgeMs: Long, motionPeak: Double): Boolean =
        !skinC.isNaN() && !deltaC.isNaN() && !motionPeak.isNaN() &&
            tempAgeMs <= WORN_TEMP_FRESH_MS &&
            skinC >= WORN_SKIN_MIN_C && skinC <= WORN_SKIN_MAX_C &&
            deltaC >= WORN_DELTA_MIN_C &&
            motionAgeMs <= WORN_MOTION_FRESH_MS &&
            motionPeak >= WORN_MOTION_PEAK_MIN

    /** 連幾踢還卡著（nextAcqStreak）才徹底重連。看門狗 15～20 分鐘一踢 → 4 踢 ≈ 心率斷 1 小時多。 */
    const val HARD_AFTER_ACQ_KICKS = 4
    /** 兩次徹底重連至少隔多久。 */
    const val HARD_MIN_GAP_MS = 2 * 60 * 60_000L
    
    const val HARD_MAX_PER_EPISODE = 3
    /** 斷開之後等多久再連（抓 wakelock 等，這幾秒是真的幾秒）。 */
    const val HARD_PAUSE_MS = 5_000L

    enum class HardAct { NONE, RECONNECT, GIVE_UP }

    /**
     * 這一踢要不要徹底重連。全部條件：沒充電、沒脫錶、別的感測器說戴著、連 HARD_AFTER_ACQ_KICKS 踢都卡著（見 nextAcqStreak）、
     * 距上次 ≥ 2 小時、這一段還沒用完 3 次。次數用完 → 回 GIVE_UP 一次（gaveUpLogged＝已經記過就不再回）。
     */
    fun decideHard(
        acqStreak: Int, worn: Boolean, offBody: Boolean, charging: Boolean,
        sinceLastHardMs: Long, triesThisEpisode: Int, gaveUpLogged: Boolean,
    ): HardAct = when {
        charging || offBody || !worn -> HardAct.NONE
        acqStreak < HARD_AFTER_ACQ_KICKS -> HardAct.NONE
        sinceLastHardMs < HARD_MIN_GAP_MS -> HardAct.NONE
        triesThisEpisode < HARD_MAX_PER_EPISODE -> HardAct.RECONNECT
        gaveUpLogged -> HardAct.NONE
        else -> HardAct.GIVE_UP
    }

    
    const val HARD_SDK_CHECK_MS = 3 * 60_000L
    const val HARD_SDK_MAX_RETRIES = 2

    enum class SdkCheck { WAIT, BACK, RETRY, GIVE_UP }

    fun checkSdkAfterHard(sinceReconnectMs: Long, motionBack: Boolean, retries: Int, sinceLastRetryMs: Long): SdkCheck = when {
        motionBack -> SdkCheck.BACK
        sinceReconnectMs < HARD_SDK_CHECK_MS || sinceLastRetryMs < HARD_SDK_CHECK_MS -> SdkCheck.WAIT
        retries < HARD_SDK_MAX_RETRIES -> SdkCheck.RETRY
        else -> SdkCheck.GIVE_UP
    }

    /**
     * Diag hard_restart 的防連發：行程起來不到 3 分鐘就拒絕（電腦端腳本寫錯一直叫，也最多 3 分鐘殺一次）。
     * 也順便保證上一次 hard_restart 之後，看得到「重開後心率有沒有回來」才能再來一次。
     */
    const val HARD_RESTART_MIN_UPTIME_MS = 3 * 60_000L

    fun hardRestartAllowed(processUptimeMs: Long): Boolean = processUptimeMs >= HARD_RESTART_MIN_UPTIME_MS
}
