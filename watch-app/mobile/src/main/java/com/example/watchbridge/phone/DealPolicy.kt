package com.example.watchbridge.phone

/**
 * 優惠過濾：哪些通知要轉到錶上。純函式（不碰 Android），離線測試在 src/test 的 DealPolicyTest。
 *
 * 要同時符合兩個條件：
 *   ① 來源是在意的地方：三星商店／Samsung Members／三星購物，或 Facebook 裡提到三星的；
 *   ② 內容跟手錶有關（WATCH_WORDS）。
 *
 * 想連自己電信商的活動一起看，在 res/values/deal_carrier.xml 填三格：套件名、顯示的名字、貼文裡會出現的字。
 * 預設是空的 —— 電信商每個地方都不一樣，寫死一家對別人沒有用；沒設定時，跟電信商有關的判斷全部不作用。
 */
object DealPolicy {
    const val STORE = "com.sec.android.app.samsungapps"   // Galaxy Store
    const val FACEBOOK = "com.facebook.katana"            // Facebook（只收提到三星、或自己電信商的）
    private val WATCHED = setOf(
        STORE, FACEBOOK,
        "com.samsung.android.voc",              // Samsung Members
        "com.samsung.ecomm.global",             // Shop Samsung
    )
    private val WATCH_WORDS = listOf("手錶", "手表", "智能錶", "智能手錶", "智慧手錶", "穿戴", "Watch", "watch", "WATCH", "Ultra", "ULTRA", "ultra")
    private val FB_SOURCE = listOf("Samsung", "三星")

    /** 自己的電信商（設定檔原樣傳進來）。套件名空白＝沒設定。words 用逗號分開。 */
    class Carrier(pkg: String = "", label: String = "", words: String = "") {
        val pkg = pkg.trim()
        val label = label.trim().ifEmpty { "電信商" }
        val on = this.pkg.isNotEmpty()
        private val words = words.split(",").map { it.trim() }.filter { it.isNotEmpty() }
        fun mentionedIn(all: String): Boolean = on && words.any { all.contains(it, ignoreCase = true) }
    }

    fun watched(pkg: String, carrier: Carrier): Boolean = pkg in WATCHED || (carrier.on && pkg == carrier.pkg)

    /** all＝標題＋內文。 */
    fun matches(pkg: String, all: String, carrier: Carrier): Boolean {
        if (!watched(pkg, carrier)) return false
        if (WATCH_WORDS.none { all.contains(it) }) return false
        if (pkg == FACEBOOK && FB_SOURCE.none { all.contains(it) } && !carrier.mentionedIn(all)) return false
        return true
    }

    /** 這則算誰發的（錶上那句話要用）。 */
    fun source(pkg: String, all: String, carrier: Carrier): String = when {
        carrier.on && pkg == carrier.pkg -> carrier.label
        pkg == FACEBOOK -> if (carrier.mentionedIn(all)) carrier.label + " 臉書" else "三星臉書"
        else -> "三星"
    }
}
