package com.example.watchbridge


object TtsPolicy {
    const val TICK_MS = 200L
    const val REINIT_AT_MS = 4_000L
    const val GIVE_UP_MS = 8_000L
    const val START_TIMEOUT_MS = 10_000L   // 引擎收下這句後這麼久還沒開口（onStart）→ 記「沒開口」

    enum class Step { SPEAK, WAIT, REINIT, GIVE_UP }

    /** 每 TICK_MS 看一次引擎。ready 先看：剛好在放棄那一刻好了也照唸。 */
    fun engineStep(ready: Boolean, waitedMs: Long, reinitDone: Boolean): Step = when {
        ready -> Step.SPEAK
        waitedMs >= GIVE_UP_MS -> Step.GIVE_UP
        !reinitDone && waitedMs >= REINIT_AT_MS -> Step.REINIT
        else -> Step.WAIT
    }

    /** 引擎不收這句（speak 回錯誤）。 */
    fun onSpeakError(reinitDone: Boolean): Step = if (reinitDone) Step.GIVE_UP else Step.REINIT

    /** 引擎開口了（onStart）。音量真的是 0 才算「靜音只震」；-1＝讀不到，不猜。 */
    fun heardResult(vol: Int): String = if (vol == 0) "靜音只震" else "唸了"

    /** 只給字的原因（回報用）。會唸就回 null。判斷跟 SayPolicy.shouldSpeak 同一條（勿擾和劇院拆開講）。 */
    fun textOnlyWhy(speakRequested: Boolean, wake: Boolean, appQuiet: Boolean, dnd: Boolean, theater: Boolean): String? = when {
        SayPolicy.shouldSpeak(speakRequested, wake, appQuiet, dnd || theater) -> null
        !speakRequested -> "電腦要只給字"
        appQuiet -> "安靜模式"
        dnd -> "勿擾或睡眠模式"
        theater -> "劇院模式"
        else -> "不明"
    }

    /** AudioManager.RINGER_MODE_*：0 靜音、1 震動、2 聲音。 */
    fun ringerName(mode: Int): String = when (mode) {
        0 -> "靜音"
        1 -> "震動"
        2 -> "聲音"
        else -> "讀不到"
    }
}
