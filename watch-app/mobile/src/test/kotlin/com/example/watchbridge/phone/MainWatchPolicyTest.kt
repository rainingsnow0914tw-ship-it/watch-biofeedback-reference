package com.example.watchbridge.phone

/** Standalone offline test（12-10 code64）：哪支錶是主錶、/day 可以要哪些檔名。跑法同 DeliverPolicyTest（自帶 main，不用 JUnit）。 */
object MainWatchPolicyTest {
    @JvmStatic
    fun main(args: Array<String>) {
        var passed = 0
        var failed = 0
        fun case(name: String, ok: Boolean) {
            if (ok) { passed++; println("PASS $name") } else { failed++; println("FAIL $name") }
        }
        fun d(name: String, node: String, remembered: String?, plain: Boolean, ultra: Boolean) =
            MainWatchPolicy.decide(name, node, remembered, { plain }, { ultra })

        case("★ Ultra 照舊是主錶（有沒有主檔都一樣）", d("Galaxy Watch Ultra2 (1R8R)", "n1", null, true, true).main)
        case("★ Ultra 不會被記成別的", !d("Galaxy Watch Ultra2 (1R8R)", "n1", null, true, true).remember)
        case("★ 已經有 Ultra 的手機，第二支錶不搶主錶", !d("Galaxy Watch7", "n2", null, true, true).main)
        case("有主檔但 Ultra 剛好沒連 → 第二支也不搶", !d("Galaxy Watch7", "n2", null, true, false).main)
        case("沒主檔但 Ultra 連著 → 不搶", !d("Galaxy Watch7", "n2", null, false, true).main)
        case("★ 只有一支非 Ultra、全新手機 → 它是主錶，而且記下來", d("Galaxy Watch7", "n2", null, false, false).let { it.main && it.remember })
        case("記住的那支之後一直是主錶", d("Galaxy Watch7", "n2", "n2", true, false).main)
        case("記住之後再接第三支 → 第三支進旁邊的檔", !d("Pixel Watch", "n3", "n2", true, false).main)
        case("沒有節點編號（舊資料）→ 主檔", d("", "", null, true, true).main)
        case("純日期檔名才算主檔", MainWatchPolicy.isPlainDayFile("2026-12-10.jsonl") && !MainWatchPolicy.isPlainDayFile("2026-12-10_GalaxyWatch7.jsonl") && !MainWatchPolicy.isPlainDayFile("notes.jsonl"))
        case("/day 收日期", MainWatchPolicy.safeDayName("2026-12-10") == "2026-12-10")
        case("/day 收 日期_錶名（含中文）", MainWatchPolicy.safeDayName("2026-12-10_GalaxyWatch7") != null && MainWatchPolicy.safeDayName("2026-12-10_我的錶") != null)
        case("★ /day 不收路徑", MainWatchPolicy.safeDayName("../x") == null && MainWatchPolicy.safeDayName("a/b") == null && MainWatchPolicy.safeDayName("a\b") == null && MainWatchPolicy.safeDayName("..") == null)
        case("/day 不收空的、太長的", MainWatchPolicy.safeDayName("") == null && MainWatchPolicy.safeDayName("a".repeat(81)) == null)
        println("$passed PASS / $failed FAIL")
        if (failed > 0) kotlin.system.exitProcess(1)
    }
}
