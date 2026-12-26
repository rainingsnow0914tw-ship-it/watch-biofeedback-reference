package com.example.watchbridge

/** 離線測試（自帶 main，不用 JUnit）：走路判斷、計步器停擺、忘了帶手機。動作量的數字是編的，離門檻近的特地各留幾個。 */
object WalkPolicyTest {
    @JvmStatic
    fun main(args: Array<String>) {
        var passed = 0; var total = 0
        fun case(name: String, block: () -> Unit) { total++; block(); passed++; println("PASS $name") }
        val M = 60_000L

        // 走路的一分鐘（動作量／靜止比例）
        case("walking 620/0.06 -> walking") { check(WalkPolicy.isWalkingMinute(620.0, 0.06)) }
        case("slow walk 410/0.24 -> walking") { check(WalkPolicy.isWalkingMinute(410.0, 0.24)) }
        case("just under / just over the line -> not") { check(!WalkPolicy.isWalkingMinute(399.0, 0.10)); check(!WalkPolicy.isWalkingMinute(500.0, 0.26)) }
        case("sitting 30/0.85 -> not") { check(!WalkPolicy.isWalkingMinute(30.0, 0.85)) }
        case("shuffling 300/0.20 -> not (only the activity is too low)") { check(!WalkPolicy.isWalkingMinute(300.0, 0.20)) }
        case("big arm move but mostly still 600/0.6 -> not") { check(!WalkPolicy.isWalkingMinute(600.0, 0.6)) }
        case("NaN -> not") { check(!WalkPolicy.isWalkingMinute(Double.NaN, 0.1)); check(!WalkPolicy.isWalkingMinute(500.0, Double.NaN)) }
        case("a 12-minute walk: every minute counts, so a dead step counter shows up") {
            val acts = listOf(480, 620, 550, 700, 430, 590, 660, 510, 460, 640, 570, 410)
            val stills = listOf(0.10, 0.05, 0.08, 0.03, 0.20, 0.07, 0.04, 0.12, 0.18, 0.06, 0.09, 0.24)
            var streak = 0
            for ((a, s) in acts.zip(stills)) streak = if (WalkPolicy.isWalkingMinute(a.toDouble(), s)) streak + 1 else 0
            check(streak == 12) { "streak=$streak" }
            check(WalkPolicy.isStepStall(streak, 0, true, true))
        }

        // ① 計步器停擺
        case("stall: 5 walking minutes, 0 steps -> stall") { check(WalkPolicy.isStepStall(5, 0, true, true)) }
        case("stall: 4 minutes -> not yet") { check(!WalkPolicy.isStepStall(4, 0, true, true)) }
        case("stall: steps moved -> fine") { check(!WalkPolicy.isStepStall(12, 600, true, true)) }
        case("stall: no permission -> not a sensor stall") { check(!WalkPolicy.isStepStall(12, 0, true, false)) }
        case("stall: no sensor -> not") { check(!WalkPolicy.isStepStall(12, 0, false, true)) }
        case("rereg at most every 30 min") {
            check(WalkPolicy.shouldReregister(true, Long.MAX_VALUE))
            check(!WalkPolicy.shouldReregister(true, 10 * M))
            check(WalkPolicy.shouldReregister(true, 30 * M))
            check(!WalkPolicy.shouldReregister(false, Long.MAX_VALUE))
        }

        // ② 忘了帶手機
        fun alert(away: Long = 3 * M, walk: Int = 3, wifi: Boolean = false, worn: Boolean = true, chg: Boolean = false, done: Boolean = false) =
            WalkPolicy.shouldAlertPhoneLeft(away, walk, wifi, worn, chg, done)
        case("phone left: walking outside 3 min without phone -> alert") { check(alert()) }
        case("phone left: only 1 min away -> wait") { check(!alert(away = 1 * M)) }
        case("phone left: walking around at home on Wi-Fi -> silent") { check(!alert(wifi = true)) }
        case("phone left: not walking (sitting at cafe) -> silent") { check(!alert(walk = 1)) }
        case("phone left: watch off wrist / charging -> silent") { check(!alert(worn = false)); check(!alert(chg = true)) }
        case("phone left: already alerted this disconnect -> once only") { check(!alert(done = true)) }

        println("WalkPolicyTest: $passed/$total passed")
    }
}
