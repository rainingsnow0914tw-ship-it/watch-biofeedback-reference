package com.example.watchbridge.phone

/**
 * 哪一支錶是「主錶」（2026-12-10）。純邏輯，方便測。規則見 WearReceiver.isMainWatch 的說明。
 * hasPlainFiles／ultraConnected 用 lambda：只有真的要「認領主錶」那一刻才去查（查連線要等藍牙）。
 */
object MainWatchPolicy {
    data class Decision(val main: Boolean, val remember: Boolean = false)

    private val PLAIN = Regex("""\d{4}-\d{2}-\d{2}\.jsonl""")
    fun isPlainDayFile(fileName: String): Boolean = PLAIN.matches(fileName)

    fun decide(name: String, node: String, rememberedNode: String?, hasPlainFiles: () -> Boolean, ultraConnected: () -> Boolean): Decision {
        if (node.isEmpty()) return Decision(true)
        if (name.contains("Ultra", ignoreCase = true)) return Decision(true)          // 原本的行為不變
        if (rememberedNode != null) return Decision(rememberedNode == node)
        if (hasPlainFiles() || ultraConnected()) return Decision(false)                // 這支手機已經有主錶了
        return Decision(true, remember = true)
    }

    /** /day?d=… 可以要的檔名（不含 .jsonl）：日期，或 日期_錶名。只准字母、數字、底線、減號，不准路徑。 */
    private val DAY_NAME = Regex("""[\p{L}\p{N}_-]{1,80}""")
    fun safeDayName(raw: String?): String? = raw?.takeIf { DAY_NAME.matches(it) && !it.contains("..") }
}
