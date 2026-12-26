package com.example.watchbridge

/** 離線測試（自帶 main，不用 JUnit）：放在充電座上只修復無線偵錯、不在新網路新開（不會在陌生網路一直跳允許提示）。 */
object ChargeAdbPolicyTest {
    @JvmStatic
    fun main(args: Array<String>) {
        var passed = 0; var total = 0
        fun case(name: String, block: () -> Unit) { total++; block(); passed++; println("PASS $name") }
        val P = ChargeAdbPolicy
        val HOME = "192.0.2"; val OTHER = "198.51.100"      // 說明文件專用的網段

        case("插電、看到開著 → 記住這個網段") { check(P.nextSeen(true, 1, HOME, null) == HOME) }
        case("插電、關著 → 維持原本記住的") { check(P.nextSeen(true, 0, HOME, HOME) == HOME) }
        case("插電、關著、從沒看過開著 → 還是沒有") { check(P.nextSeen(true, 0, OTHER, null) == null) }
        case("拔掉 → 忘掉") { check(P.nextSeen(false, 1, HOME, HOME) == null) }
        case("插電、沒有 Wi-Fi → 不改記住的") { check(P.nextSeen(true, 1, null, HOME) == HOME) }

        case("家裡充電、Wi-Fi 一閃被關成 0 → 寫回") { check(P.mayRestore(false, false, true, HOME, HOME)) }
        case("陌生網路充電、從沒開過 → 不碰（不跳允許提示）") { check(!P.mayRestore(false, false, true, OTHER, null)) }
        case("在家記住、換到別的網段 → 不碰") { check(!P.mayRestore(false, false, true, OTHER, HOME)) }
        case("沒插電、沒保持Wi-Fi → 照舊不碰") { check(!P.mayRestore(false, false, false, HOME, HOME)) }
        case("保持Wi-Fi 開著 → 照舊") { check(P.mayRestore(false, true, false, OTHER, null)) }
        case("手動 adb_on → 照舊") { check(P.mayRestore(true, false, false, null, null)) }
        case("插電但沒有 Wi-Fi → 不碰") { check(!P.mayRestore(false, false, true, null, HOME)) }

        case("陌生網路充一整晚、從來沒有按過允許 → 一次都不寫，不會一直問") {
            var seen: String? = null; var writes = 0
            repeat(480) {   // 8 小時、每分鐘一次
                val state = 0                       // 一直是關著的
                seen = P.nextSeen(true, state, OTHER, seen)
                if (state == 0 && P.mayRestore(false, false, true, OTHER, seen)) writes++
            }
            check(writes == 0) { "writes=$writes" }
        }
        case("重演：家裡充電、開著 → Wi-Fi 閃一下被關 → 下一分鐘寫回 → 拔掉後不再寫") {
            var seen: String? = null; var state = 1; val log = mutableListOf<String>()
            fun tick(plugged: Boolean) {
                seen = P.nextSeen(plugged, state, HOME, seen)
                if (state == 0 && P.mayRestore(false, false, plugged, HOME, seen)) { state = 1; log += "寫回" }
            }
            tick(true); check(seen == HOME)
            state = 0; tick(true); check(state == 1 && log == listOf("寫回"))
            tick(false); state = 0; tick(false); check(state == 0 && log.size == 1)
        }
        println("ChargeAdbPolicyTest: $passed/$total passed")
        check(passed == total)
    }
}
