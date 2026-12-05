package com.example.watchbridge


object SayPolicy {
    fun shouldSpeak(speakRequested: Boolean, wake: Boolean, appQuiet: Boolean, systemQuiet: Boolean): Boolean =
        wake || (speakRequested && !appQuiet && !systemQuiet)

    /** 叫床那組：長、每段開到最大。 */
    val WAKE_PATTERN = longArrayOf(0, 600, 150, 600, 150, 600, 150, 1000)
    val STRONG_PATTERN = longArrayOf(0, 400, 120, 400, 120, 400, 120, 800)
    
    val REMIND_PATTERN = longArrayOf(0, 900, 150, 900, 150, 900, 150, 900, 150, 900, 150, 1500)
    val SPEAK_PATTERN = longArrayOf(0, 80, 80, 80)
    val TEXT_PATTERN = longArrayOf(0, 140, 90, 140, 90, 220)

    fun pattern(buzz: String, wake: Boolean, willSpeak: Boolean): LongArray = when {
        wake -> WAKE_PATTERN
        buzz == "remind" -> REMIND_PATTERN
        buzz == "strong" -> STRONG_PATTERN
        willSpeak -> SPEAK_PATTERN
        else -> TEXT_PATTERN
    }

    
    fun hush(buzz: String) = buzz == "none"

    /** 每段開到 255：叫床與出門那組。 */
    fun fullAmplitude(buzz: String, wake: Boolean) = wake || buzz == "strong" || buzz == "remind"

    
    fun alarmUsage(wake: Boolean) = wake

    /** 11-13：提醒也走鬧鐘類別的震動（勿擾／睡眠模式不擋；只有震動，不出聲）。 */
    fun alarmUsage(wake: Boolean, buzz: String) = wake || buzz == "remind"
}
