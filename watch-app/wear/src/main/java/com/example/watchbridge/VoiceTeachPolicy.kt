package com.example.watchbridge

/**
 * 🗣 用講的教動作：在錶上說的這句話，要「開錄」「停錄」還是「不理」。純函式（不碰 Android），離線測試在 VoiceTeachPolicyTest。
 *
 * 錶這邊只管「要不要開 50 Hz 錄音」；那句話是哪個動作，由電腦端 bridge/動作學習.py 用時間對回去。
 * 所以**寧可多錄**：多錄的檔對不到標籤，會標成 voice?、不拿來學。
 * 但明顯不是動作的（問句、「我在家」這種只講地點、「我在想」）不開，省電，也少一點垃圾檔。
 *
 * 規則（照順序）：
 *  1. 問句（嗎／？／還是）→ 不理
 *  2. 錄動作頁正在錄別的（current 不是 null 也不是 voice）→ 不理，不搶
 *  3. 有開始詞、而且不是只講地點／在想 → 開錄（正在 voice 也重開：換下一個動作）
 *  4. 正在 voice、短句（12 字以內）有結束詞 → 停錄
 *  5. 其他 → 不理
 */
object VoiceTeachPolicy {
    enum class Act { START, STOP, IGNORE }

    const val TAG_V = "voice"
    const val MAX_MS = 10 * 60_000L

    val START = listOf("我在", "我正在", "我現在在", "我现在在", "教你", "學一下", "学一下", "學這個", "学这个", "學起來", "学起来")
    val END = listOf("好了", "完了", "做完", "結束", "结束", "停了", "停一下", "不錄", "不录")
    private val ASK = listOf("嗎", "吗", "?", "？", "還是", "还是")
    /** 「我在」後面只接這些（＋語助詞）＝講地點，不是動作。「我在床上滑手機」後面還有動作，照開。 */
    private val PLACES = listOf("家", "家裡", "家里", "公司", "學校", "学校", "外面", "路上", "店裡", "店里", "車上", "车上", "這裡", "这里", "那裡", "那里")
    /** 「我在想…」「我在等…」不是身體動作。 */
    private val NOT_MOTION = listOf("想", "等", "猜", "忙", "看你", "聽你", "听你", "問你", "问你")
    private val FILLER = Regex("[，,。.!！~～、\\s啦了喔哦呢耶唷呀啊嘛]+$")
    private val LEAD = Regex("^(阿寶|阿宝|寶寶|宝宝|欸|嘿)?[，,\\s]*(幫我|帮我)?(記一下|记一下)?\\s*")

    fun decide(text: String, current: String?): Act {
        val t = text.trim()
        if (t.isEmpty() || ASK.any { it in t }) return Act.IGNORE
        if (current != null && current != TAG_V) return Act.IGNORE
        if (START.any { it in t } && !onlyPlaceOrThinking(t)) return Act.START
        if (current == TAG_V && t.length <= 12 && END.any { it in t }) return Act.STOP
        return Act.IGNORE
    }

    private fun onlyPlaceOrThinking(t: String): Boolean {
        val body = t.replace(LEAD, "")
        val m = Regex("(我現在在|我现在在|我正在|我在)(.*)").find(body) ?: return false
        val rest = m.groupValues[2].replace(FILLER, "").trim()
        if (rest.isEmpty()) return true
        if (rest in PLACES) return true
        return NOT_MOTION.any { rest.startsWith(it) }
    }
}
