package com.example.watchbridge

/**
 * ❤ 心率掛號要不要重來、權限缺了要不要記。純函式（不碰 Android），離線測試在 HrRefreshPolicyTest。
 *
 * 為什麼有這支：有一次心率連續兩天多一筆都沒有，查到兩個原因疊在一起 ——
 *  ① 三星健康的「心率測量」被切成每 10 分鐘一次，連續心率根本沒在跑（要改回「持續測量」）。
 *  ② 裝新版之後，背景讀感測器的權限（BODY_SENSORS_BACKGROUND、READ_HEALTH_DATA_IN_BACKGROUND）被收回，
 *     服務又是從背景啟動、沒有前景身分 → 心率掛號只在 onCreate 做一次，之後一直拿不到東西，而且**完全沒有任何紀錄**。
 *  所以：重掛不能只在 onCreate；權限缺了要寫進資料（perm_missing），不能無聲歸零。
 *
 * 還有另一種壞法：Health Services 卡在 ACQUIRING 一整天，怎麼重掛都沒用，只有把 App 強制停止再打開才會好。對付它：
 *  ① 脫錶時看門狗不重掛。「脫錶中重掛會把感測器卡死」是**推測，沒有證實**，所以跳過時另外記 hr_rereg_skip_offbody，
 *     跟 ② 的 hr_hard_reconnect 分開，之後才看得出是哪一個起作用。
 *     「脫錶」要別的感測器（皮膚溫度＋溫差＋動作）也沒說戴著才算，見 isOffBody。
 *  ② 連幾踢都還卡著，而皮膚溫度與動作說「戴著、沒充電」→ 在同一個行程裡徹底重連一次
 *     （Health Services 整個拆掉＋三星服務斷線，等幾秒再連）。不殺行程。
 *     ⚠ 最壞不只是「沒幫上忙」：三星斷開後要是連不回來，皮膚溫度、心跳間隔、動作會整段停掉，
 *       而看門狗、無線偵錯守門員、走路判斷都掛在三星的動作窗口上，會一起停。所以另外有獨立的計時器補連，最多 2 次；
 *       再不行就停手等人：電腦經藍牙下 restart_collector、在錶上點開 App，或重開錶。
 *  ③ 殺行程那種重啟**不做成自動的**：Android 12 起，從背景重啟前景服務有限制，失敗的話所有收集都會停。
 *     只給診斷指令 hard_restart，由人或電腦決定（目前手機還沒放行，見 Diag）；這裡只管它的防連發。
 *  每一個自動動作都有次數上限，不會變成迴圈；而且只寫進資料，不出聲、不震、不發通知。
 */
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

    /**
     * 要不要把 Health Services 的心率掛號拆掉重掛。
     * why：remote（電腦經藍牙下的指令）、open（有人打開 App）、watchdog（看門狗發現心率斷了）、stall（三星資料流停擺）。
     * - remote：一律重掛，那是人下的指令。
     * - watchdog＋脫錶（offBody）：不重掛。
     * - 其他：心率超過 2 分鐘沒有新的才重掛；離上次重掛不到 2 分鐘就不做（一直開關畫面時，不要跟著一直拆）。
     */
    fun shouldReregister(why: String, hrAgeMs: Long, sinceLastReregMs: Long, offBody: Boolean = false): Boolean = when {
        why == "remote" -> true
        why == "watchdog" && offBody -> false
        else -> hrAgeMs > REREGISTER_MIN_GAP_MS && sinceLastReregMs >= REREGISTER_MIN_GAP_MS
    }

    // ── Health Services availability 的短代號（CollectorService 從 DataTypeAvailability 換過來）──
    const val AVAIL_AVAILABLE = "available"
    const val AVAIL_ACQUIRING = "acquiring"
    const val AVAIL_OFF_BODY = "off_body"
    const val AVAIL_UNAVAILABLE = "unavailable"   // 其他（含重掛當下那一聲 UNAVAILABLE）

    /** HS 最後一句 OFF_BODY 多久之後不算數：跟 CollectorService.ONBODY_STALE_MS 同一個一小時（availability 過一小時就不可信）。 */
    const val OFF_BODY_RAW_STALE_MS = 60 * 60_000L

    /**
     * 看門狗眼中的「脫錶」。
     *  ① 別的感測器（皮膚溫度＋溫差＋動作，wornByOtherSensors，不靠心率）說戴著 → **一律不算脫錶**。
     *     卡死的時候，Health Services 會在明明戴著時自己冒出假的 OFF_BODY；佩戴判斷的「脫下」在戴回去之後也可能多停最多一小時。
     *     兩個都是壞掉的那條路自己說的話 —— **判斷它有沒有壞，不能拿它自己的話當證據**。
     *  ② 別的感測器沒說戴著時：佩戴判斷是「脫下」（含有人按了「脫錶」），或 Health Services 最後一句是 OFF_BODY 而且還沒滿一小時。
     *     OFF_BODY 要會過期：它只在狀態改變時才開口，一句舊的 OFF_BODY 不能一直擋著。
     *  為什麼不用「說 ACQUIRING 就不算脫錶」：錶放在桌上時，它自己也會冒 ACQUIRING。
     * 代價（拿一個月的紀錄重放量過）：戴著卻被判成脫錶的次數從 92 次變成 0 次；
     *   放在桌上時，49 次裡有 8 次照舊重掛；錶剛脫下還溫、又剛被拿動時，會被當成戴著而多重掛一次。
     */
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
     * 卡著＝Health Services 最後一句是 ACQUIRING；或別的感測器說戴著（worn）時，最後一句是 OFF_BODY ——
     *   卡死時它會在 ACQUIRING 和假的 OFF_BODY 之間來回；第一版一遇到 OFF_BODY 就歸零，徹底重連一直數不到。
     * 心率還在、脫錶、充電中、或最後一句是 AVAILABLE／UNAVAILABLE／沒聽過 → 歸零。
     * 為什麼看「最後一句」就夠：每次重掛都會冒一對「UNAVAILABLE→ACQUIRING」，所以真的卡著時，下一踢看到的仍是 ACQUIRING。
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
     * 門檻是拿一支錶的紀錄定的，比三種情況：心率卡死但戴著睡、心率卡死的白天、脫下來放桌上。分得開的地方：
     *   皮膚溫度：戴著時幾乎都在 30 度以上；放桌上會一路掉向室溫。
     *   溫差（皮膚減錶身）：戴著時多半有 1 度以上；放桌上接近 0。
     *   動作：放桌上每分鐘都一樣小；戴著睡也會翻身，所以看「這一段裡最大的那一分鐘」，不看平均。
     * 換錶、換人、換戴法都可能不一樣，拿自己「戴著睡」和「放桌上」的紀錄各看一晚再調。
     * motionPeak＝這一段（上次歸零以來）每分鐘動作量的最大值。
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
    /**
     * 同一段「心率一直沒回來」最多試幾次；用完就記一筆 gave_up，不再自動試，等人處理：
     * 在錶上點開 App、強制停止再打開，或重開錶。（restart_collector 只會再重掛一次，跟看門狗做過的一樣。）
     */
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

    /**
     * 徹底重連會把三星整條斷開，而看門狗本身是靠三星的動作窗口在跳的。萬一三星沒有連回來
     * （SamsungSensors.connected 斷線時不會清掉，啟動時的補連救不到這種），就由獨立的 1 分鐘計時器再連：
     * 重連後 3 分鐘動作還沒回來才試，每次隔 3 分鐘，最多 2 次，之後放棄、記一筆。
     * 觀察的這幾分鐘和放棄之後，資料流停擺的保護也不動作（SdkRebindPolicy.shouldKickStall 的 hardBusy）——
     *   它對斷掉的服務只會重掛追蹤器（沒用）＋重掛 Health Services，而且每 5 分鐘一次沒有上限。動作一回來就恢復原狀。
     */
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
