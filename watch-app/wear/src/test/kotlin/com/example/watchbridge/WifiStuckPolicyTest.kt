package com.example.watchbridge

/** 離線測試（自帶 main，不用 JUnit）：Wi-Fi 開著但掃不到 → 沒充電先重起 radio（最多兩次），充電中／不行就安靜通知一次。 */
object WifiStuckPolicyTest {
    @JvmStatic
    fun main(args: Array<String>) {
        var passed = 0; var total = 0
        fun case(name: String, block: () -> Unit) { total++; block(); passed++; println("PASS $name") }
        val M = 60_000L
        val NEVER = Long.MAX_VALUE
        val P = WifiStuckPolicy

        case("stuck: radio on, keep wanted, no Wi-Fi 15 min") { check(P.isStuck(true, true, false, 15 * M)) }
        case("not stuck: only 10 min") { check(!P.isStuck(true, true, false, 10 * M)) }
        case("not stuck: connected") { check(!P.isStuck(true, true, true, 60 * M)) }
        case("not stuck: radio off (the system turned it off on purpose)") { check(!P.isStuck(false, true, false, 60 * M)) }
        case("not stuck: the keep-Wi-Fi switch is off") { check(!P.isStuck(true, false, false, 60 * M)) }

        case("not charging -> cycle radio first") { check(P.decide(true, false, 0, NEVER, false) == WifiStuckPolicy.Act.CYCLE) }
        case("cycled 5 min ago -> wait") { check(P.decide(true, false, 1, 5 * M, false) == WifiStuckPolicy.Act.NONE) }
        case("second cycle after 15 min") { check(P.decide(true, false, 1, 15 * M, false) == WifiStuckPolicy.Act.CYCLE) }
        case("two cycles used -> quiet notify") { check(P.decide(true, false, 2, NEVER, false) == WifiStuckPolicy.Act.NOTIFY) }
        case("charging (the system keeps the radio on) -> notify, don't cycle") {
            check(P.decide(true, true, 0, NEVER, false) == WifiStuckPolicy.Act.NOTIFY)
        }
        case("notify only once per episode") { check(P.decide(true, true, 0, NEVER, true) == WifiStuckPolicy.Act.NONE) }
        case("not stuck -> nothing") { check(P.decide(false, false, 0, NEVER, false) == WifiStuckPolicy.Act.NONE) }
        case("stuck while charging all along -> one notify at 15 min, then silent") {
            var notified = false; val acts = mutableListOf<Pair<Int, WifiStuckPolicy.Act>>()
            for (m in 0..23) {   // 卡住之後第 m 分鐘
                val stuck = P.isStuck(true, true, false, m * M)
                val a = P.decide(stuck, true, 0, NEVER, notified)
                if (a != WifiStuckPolicy.Act.NONE) acts += m to a
                if (a == WifiStuckPolicy.Act.NOTIFY) notified = true
            }
            check(acts == listOf(15 to WifiStuckPolicy.Act.NOTIFY)) { "got $acts" }
        }
        println("WifiStuckPolicyTest: $passed/$total passed")
    }
}
