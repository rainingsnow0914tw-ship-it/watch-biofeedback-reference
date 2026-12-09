package com.example.watchbridge

/**
 * 🔌 三星 SDK 啟動卡住就自己重 bind（2026-11-07 code103，☎ 總機同意）。
 *
 * 證據：同一天兩次重裝 ——
 *   20:09:56 重啟 → 20:13:50 才連上「三星 SDK：21 種」（慢 4 分鐘，自己好）
 *   20:18    重啟 → 到 20:27 都沒連上（HealthTrackingConnector 停在「Binding Service → callback result val : true」，
 *            onConnectionSuccess／Failed 都沒回）→ 手動 restart_collector（＝重 connectService）23 秒後心率回來。
 * 每裝一次版本服務就重啟一次，不能每次都靠人盯。
 *
 * ⚠ 觸發不能靠動作窗口那個看門狗：動作（加速度）本身就是三星 SDK 給的，SDK 沒連上它根本不會跑。
 *   所以 CollectorService 用獨立的 1 分鐘計時器問這裡（08-25 規矩：檢查工具不能依賴被檢查的對象）。
 */
object SdkRebindPolicy {
    const val FIRST_AFTER_MS = 3 * 60_000L
    const val GAP_MS = 3 * 60_000L
    const val MAX_TRIES = 3

    fun shouldRebind(connected: Boolean, sinceStartMs: Long, sinceLastTryMs: Long, tries: Int): Boolean =
        !connected && tries < MAX_TRIES && sinceStartMs >= FIRST_AFTER_MS && sinceLastTryMs >= GAP_MS

    // ── code104：資料流停擺（SDK 連著、但什麼都不送）就重掛 ──
    //   11-07 20:40:00 廠商感測驅動 /vendor/bin/hw/sensors.sec 崩潰（SIGSEGV 在 Ppg25HzSensor::parsePPGMultiData），
    //   init 會把它重開，但我們掛的 tracker 不會自己回來：動作、心率、皮溫全停 11 分鐘，直到人下 restart_collector。
    //   而原本的看門狗是「動作窗口」驅動的 —— 動作停了它也停（08-25 同一個死結）。所以放在這支獨立計時器上。
    const val STALL_MS = 5 * 60_000L
    const val STALL_GAP_MS = 5 * 60_000L

    /**
     * streamAgeMs＝三星資料流（加速度，正常每分鐘都有）多久沒進來。充電中照樣該有，所以不排除充電。
     * hardBusy（12-02 複查）：心率的「徹底重連」（HrRefreshPolicy）斷開的空檔、之後看三星有沒有回來的那幾分鐘、
     *   以及三星補連放棄之後 → 不踢。那段由 CollectorService.sdkGuardTick 的「最多 2 次」rebind 負責；這裡再踢只會
     *   對斷掉的服務 restartTrackers（沒用，F18：connected 斷線不清）＋重掛 Health Services，每 5 分鐘一次沒有上限。
     *   動作一回來 hardBusy 就解除，回到原本的停擺保護。
     */
    fun shouldKickStall(connected: Boolean, streamAgeMs: Long, sinceLastKickMs: Long, hardBusy: Boolean = false): Boolean =
        !hardBusy && connected && streamAgeMs >= STALL_MS && sinceLastKickMs >= STALL_GAP_MS

    /**
     * 遠端 restart_collector（電腦經藍牙）要不要從 restartTrackers 改成 rebind（斷線重連）—— 12-02 複查。
     * 三星資料流停了 ≥ STALL_MS，或徹底重連後補連放棄了 → rebind。
     *   restartTrackers 救不了斷掉的連線：connected 斷線不清（F18），它只會對沒連上的服務 startWanted。
     *   而 hard_restart 還不在手機白名單，這是電腦救三星唯一的路。
     * 資料流還在 → 照舊 restartTrackers（便宜、不斷線）。是人下的指令，不算自動動作。
     */
    fun remoteKickRebinds(streamAgeMs: Long, sdkGaveUpAfterHard: Boolean): Boolean =
        sdkGaveUpAfterHard || streamAgeMs >= STALL_MS
}
