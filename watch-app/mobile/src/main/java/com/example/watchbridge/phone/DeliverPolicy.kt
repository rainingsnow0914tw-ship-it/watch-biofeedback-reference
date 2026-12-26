package com.example.watchbridge.phone

/**
 * 📬 從中轉站拿到的話，什麼時候才算「送到錶了」。純邏輯，不碰 Android，離線可測。
 *
 * 為什麼需要這支：最早的寫法是一拿到就把游標往前推，不管錶有沒有收到。
 *   錶剛好沒連手機（手機放遠了、藍牙斷一下）→ 送到 0 支 → 那一則永遠不會再送，
 *   而雲端和電腦還一路把它記成「已叫過」。提醒、回話、警報全都會這樣不見。
 *
 * 規則：
 *   · 至少一支錶收到 → 這一則算完成。
 *   · 沒有錶收到 → 留著，每 RETRY_MS 再試；要緊的（提醒、叫醒、警報）手機自己先跳一則通知（每則只跳一次）。
 *   · 放太久就放棄：要緊的 30 分鐘、其他 10 分鐘。「放多久」用雲端的鐘算，手機的鐘可能不準。
 *   · 每一則各自判斷，不是「第一則卡住、後面全部等」。
 *     照順序等的話，前面卡一則普通回話，後面到點的提醒連手機通知都跳不出來，警報也會被拖到過期。
 *     所以游標只推到第一則還沒完成的前面，後面已經完成的另外記著、不重送。
 *   · 「要緊」不只看 kind，帶 wake（叫醒）的也算。
 *   · 同一則提醒的追叫（第 1、2、3 次）一起等到錶連回來時，只送最新那一則，不要一秒內連跳三張。
 *   · 送到了別支錶、但主錶（規矩只有一份，在 WearReceiver.isMainWatch）沒收到：不重送（那支會一直震），
 *     但要緊的照樣補一則手機通知。
 *
 * kind 是送話的那一端給的種類名，兩邊要用同一組字：
 *   「提醒」到點的提醒、「叫醒」叫人起床、「警報」家裡的警報；其他（例如「回話」）都當一般訊息。
 */
object DeliverPolicy {
    const val RETRY_MS = 10_000L
    const val KEEP_URGENT_MS = 30 * 60_000L
    const val KEEP_OTHER_MS = 10 * 60_000L

    enum class Next { ADVANCE, HOLD, GIVE_UP }

    private val URGENT_KINDS = setOf("提醒", "叫醒", "警報")

    fun isUrgent(kind: String?, wake: Boolean = false): Boolean = wake || (kind != null && kind in URGENT_KINDS)

    fun keepMs(kind: String?, wake: Boolean = false): Long = if (isUrgent(kind, wake)) KEEP_URGENT_MS else KEEP_OTHER_MS

    /** sent＝這次送到幾支錶；ageMs＝這一則在雲端放了多久。 */
    fun next(sent: Int, kind: String?, ageMs: Long, wake: Boolean = false): Next = when {
        sent > 0 -> Next.ADVANCE
        ageMs > keepMs(kind, wake) -> Next.GIVE_UP
        else -> Next.HOLD
    }

    /** 要緊的那一則，主錶沒收到（一支都沒送到，或只送到別支）→ 手機自己跳一次通知。alreadyShown＝這一則已經跳過了。 */
    fun phoneFallback(sent: Int, kind: String?, alreadyShown: Boolean, wake: Boolean = false, mainGotIt: Boolean = sent > 0): Boolean =
        isUrgent(kind, wake) && !alreadyShown && (sent == 0 || !mainGotIt)

    /** 游標只能推到「第一則還沒完成的」前面。ids＝這次拿到、比 since 新的全部編號；done＝已完成的。 */
    fun cursor(since: Long, ids: List<Long>, done: Set<Long>): Long {
        var c = since
        for (id in ids.sorted()) {
            if (id <= c) continue
            if (id in done) c = id else break
        }
        return c
    }

    /** 同一則提醒的追叫，認得出是同一件事：「⏰ 09:00 了：澆花（晚了…）」和「⏰ 第 2 次：澆花」都回「澆花」。不是提醒回 null。 */
    fun chaseKey(kind: String?, text: String): String? {
        if (kind != "提醒" || !text.contains("：")) return null
        return text.substringAfter("：").substringBefore("（晚了").trim().ifBlank { null }
    }

    /** 這一輪要送的清單（編號、種類、內容）裡，同一則提醒只留編號最大的；回傳該略過的編號。 */
    fun dropOlderChases(items: List<Triple<Long, String?, String>>): Set<Long> {
        val newest = HashMap<String, Long>()
        for ((id, kind, text) in items) {
            val k = chaseKey(kind, text) ?: continue
            if (id > (newest[k] ?: Long.MIN_VALUE)) newest[k] = id
        }
        val drop = HashSet<Long>()
        for ((id, kind, text) in items) {
            val k = chaseKey(kind, text) ?: continue
            if (newest[k] != id) drop.add(id)
        }
        return drop
    }
}
