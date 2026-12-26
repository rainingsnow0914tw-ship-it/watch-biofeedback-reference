package com.example.watchbridge

/**
 * 🔌 三星 SDK 啟動卡住就自己重新連線。純函式，離線測試在 SdkRebindPolicyTest。
 *
 * 為什麼：服務每重啟一次（例如裝新版），三星 SDK 就要重連一次，而它有時候會卡住。實測同一天遇到兩次：
 *   一次慢了 4 分鐘才自己連上；一次 9 分鐘都沒連上（日誌停在「Binding Service → callback result val : true」，
 *   onConnectionSuccess／Failed 都沒回），手動重新連線之後 23 秒心率就回來了。不能每次都靠人盯。
 *
 * ⚠ 觸發不能靠動作窗口那個看門狗：動作（加速度）本身就是三星 SDK 給的，SDK 沒連上它根本不會跑。
 *   所以 CollectorService 用獨立的 1 分鐘計時器問這裡 —— **檢查的工具，不能依賴被檢查的對象**。
 */
object SdkRebindPolicy {
    const val FIRST_AFTER_MS = 3 * 60_000L
    const val GAP_MS = 3 * 60_000L
    const val MAX_TRIES = 3

    fun shouldRebind(connected: Boolean, sinceStartMs: Long, sinceLastTryMs: Long, tries: Int): Boolean =
        !connected && tries < MAX_TRIES && sinceStartMs >= FIRST_AFTER_MS && sinceLastTryMs >= GAP_MS

    // ── 資料流停擺（SDK 連著、但什麼都不送）就重掛 ──
    //   實測某次廠商的感測驅動 /vendor/bin/hw/sensors.sec 崩潰（SIGSEGV 在 Ppg25HzSensor::parsePPGMultiData），
    //   系統會把它重開，但我們掛的追蹤器不會自己回來：動作、心率、皮膚溫度全停 11 分鐘，直到有人下 restart_collector。
    //   而原本的看門狗是「動作窗口」驅動的 —— 動作停了它也停，同一個死結。所以放在這支獨立計時器上。
    const val STALL_MS = 5 * 60_000L
    const val STALL_GAP_MS = 5 * 60_000L

    /**
     * streamAgeMs＝三星資料流（加速度，正常每分鐘都有）多久沒進來。充電中照樣該有，所以不排除充電。
     * hardBusy：心率的「徹底重連」（HrRefreshPolicy）斷開的空檔、之後看三星有沒有回來的那幾分鐘、
     *   以及三星補連放棄之後 → 不踢。那段由 CollectorService.sdkGuardTick 的「最多 2 次」補連負責；這裡再踢只會
     *   對斷掉的服務重掛追蹤器（沒用，見 SamsungSensors.connected）＋重掛 Health Services，每 5 分鐘一次沒有上限。
     *   動作一回來 hardBusy 就解除，回到原本的停擺保護。
     */
    fun shouldKickStall(connected: Boolean, streamAgeMs: Long, sinceLastKickMs: Long, hardBusy: Boolean = false): Boolean =
        !hardBusy && connected && streamAgeMs >= STALL_MS && sinceLastKickMs >= STALL_GAP_MS

    /**
     * 遠端 restart_collector（電腦經藍牙）要不要從 restartTrackers 改成 rebind（斷線重連）。
     * 三星資料流停了 ≥ STALL_MS，或徹底重連後補連放棄了 → rebind。
     *   restartTrackers 救不了斷掉的連線：connected 斷線時不會清掉，它只會對沒連上的服務 startWanted。
     *   而 hard_restart 手機還沒放行，這是電腦救三星唯一的路。
     * 資料流還在 → 照舊 restartTrackers（便宜、不斷線）。是人下的指令，不算自動動作。
     */
    fun remoteKickRebinds(streamAgeMs: Long, sdkGaveUpAfterHard: Boolean): Boolean =
        sdkGaveUpAfterHard || streamAgeMs >= STALL_MS
}
