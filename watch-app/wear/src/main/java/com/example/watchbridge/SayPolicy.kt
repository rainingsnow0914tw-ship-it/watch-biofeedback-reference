package com.example.watchbridge

/**
 * 阿寶的話來了：要不要出聲、怎麼震。純函式（不碰 Android），離線測試在 SayPolicyTest。
 *
 * 為什麼要有 wake：睡覺時開著睡眠模式＝系統勿擾，叫醒人的那則訊息會被吃成「只給字」，人當然不會醒。
 * 規則：只有 wake=true（要叫醒人的訊息才會帶）可以略過 🤫 安靜模式與勿擾，一定唸出來＋強震（走鬧鐘類別，勿擾下也會震）；
 *      其他訊息照舊：使用者要安靜就安靜。
 */
object SayPolicy {
    fun shouldSpeak(speakRequested: Boolean, wake: Boolean, appQuiet: Boolean, systemQuiet: Boolean): Boolean =
        wake || (speakRequested && !appQuiet && !systemQuiet)

    /** 叫醒那組：長、每段開到最大。 */
    val WAKE_PATTERN = longArrayOf(0, 600, 150, 600, 150, 600, 150, 1000)
    val STRONG_PATTERN = longArrayOf(0, 400, 120, 400, 120, 400, 120, 800)
    /** 提醒那組（buzz="remind"）：給不方便出聲的場合、或睡熟了感覺不到單次震動的時候。長而強，將近 7 秒。 */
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

    /** 安靜卡（buzz="none"）：不震、不發通知、不點亮螢幕，抬手才看得到。給「等使用者同意」那種卡用 —— 對方可能在睡，不能吵醒。 */
    fun hush(buzz: String) = buzz == "none"

    /** 每段開到 255：叫醒、提醒、出門那幾組。 */
    fun fullAmplitude(buzz: String, wake: Boolean) = wake || buzz == "strong" || buzz == "remind"

    /** 用鬧鐘類別震（勿擾不會擋、強度走鬧鐘那級）：只有叫醒。其他照舊，不改平常的感覺。 */
    fun alarmUsage(wake: Boolean) = wake

    /** 提醒也走鬧鐘類別的震動（勿擾／睡眠模式不擋；只有震動，不出聲）。 */
    fun alarmUsage(wake: Boolean, buzz: String) = wake || buzz == "remind"
}
