package com.example.watchbridge

/**
 * 🔊 錶上的語音引擎：沒暖好怎麼等、壞了怎麼重來、每句唸了沒怎麼回報。
 * 純函式（不碰 Android），離線測試在 TtsPolicyTest。用的人是 Talk.kt 的 Speaker 和 SayService。
 *
 * 為什麼有這支：有一次錶整天唸不出聲音，要重開機才會好。查下來是兩件事：
 *   ① 引擎 4 秒內沒暖好就放棄唸，只寫 logcat；而且卡住或斷線的引擎一直留著不換，之後每句都失敗，只有重開機才會換新的。
 *   ② 錶從不回報這句唸了沒，電腦那邊以為都唸了，問起來只能猜。
 *
 * 規則：
 *   · 等引擎最多 GIVE_UP_MS（8 秒）；等到 REINIT_AT_MS（4 秒）還沒好 → 丟掉重建一次。
 *   · 引擎不收這句（speak 回錯誤，多半是跟語音服務斷線）→ 還沒重建過就重建一次再等；重建過了就放棄。
 *   · 每句最多重建一次（上一句「沒開口／唸失敗」時，下一句一開始就先重建，也算這句那一次）。
 *   · 放棄要照實回報「引擎沒起來」，不能安靜。
 *   · 每句一筆 TalkLog「唸話」：唸了／靜音只震／只給字（附原因）／引擎沒起來／唸失敗／沒開口／被停。
 *   · 重試只發生在本來就要唸的那一句；要不要唸還是 SayPolicy 說了算，這裡不新增任何出聲的路。
 *
 * ⚠ 已查證為誤判，不要照這條修：「錶在震動模式，所以沒聲音」是錯的 —— 震動模式下照樣唸得出來
 *   （Speaker 開口前會把鬧鐘音軌的音量拉起來）。所以「唸了」不看鈴聲模式；
 *   鈴聲模式、isStreamMute 只當原始事實寫進紀錄（isStreamMute 在震動模式下準不準，還沒在真機上驗過），
 *   只有音量真的是 0 才記「靜音只震」。
 */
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
