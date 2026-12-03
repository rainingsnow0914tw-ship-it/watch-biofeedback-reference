package com.example.watchbridge

/**
 * Standalone offline test (11-07 code103)：SDK 啟動 3 分鐘還沒連上就重 bind，最多 3 次。
 * 12-02 複查加：徹底重連之後舊的停擺保護不踢（hardBusy）、遠端 restart_collector 遇到資料流停了改成 rebind。
 */
object SdkRebindPolicyTest {
    @JvmStatic
    fun main(args: Array<String>) {
        var passed = 0; var total = 0
        fun case(name: String, block: () -> Unit) { total++; block(); passed++; println("PASS $name") }
        val M = 60_000L
        val NEVER = Long.MAX_VALUE
        case("connected -> never rebind") { check(!SdkRebindPolicy.shouldRebind(true, 30 * M, NEVER, 0)) }
        case("not connected, 2 min after start -> wait (20:09 case took 4 min but first try at 3 is cheap)") {
            check(!SdkRebindPolicy.shouldRebind(false, 2 * M, NEVER, 0))
        }
        case("not connected, 3 min after start -> rebind") { check(SdkRebindPolicy.shouldRebind(false, 3 * M, NEVER, 0)) }
        case("just tried 1 min ago -> wait") { check(!SdkRebindPolicy.shouldRebind(false, 6 * M, 1 * M, 1)) }
        case("tried 3 min ago, 1 try so far -> rebind again") { check(SdkRebindPolicy.shouldRebind(false, 6 * M, 3 * M, 1)) }
        case("3 tries used -> stop (no endless loop)") { check(!SdkRebindPolicy.shouldRebind(false, 60 * M, 30 * M, 3)) }
        case("schedule: tries at 3, 6, 9 min then stop") {
            var tries = 0; var last = -NEVER / 2; val at = mutableListOf<Long>()
            for (m in 0..30) {
                val now = m * M
                if (SdkRebindPolicy.shouldRebind(false, now, now - last, tries)) { tries++; last = now; at += m.toLong() }
            }
            check(at == listOf(3L, 6L, 9L)) { "got $at" }
        }
        // code104：資料流停擺
        case("stall: stream silent 5 min while connected -> kick") { check(SdkRebindPolicy.shouldKickStall(true, 5 * M, NEVER)) }
        case("stall: stream fresh -> no") { check(!SdkRebindPolicy.shouldKickStall(true, 4 * M, NEVER)) }
        case("stall: kicked 2 min ago -> wait") { check(!SdkRebindPolicy.shouldKickStall(true, 20 * M, 2 * M)) }
        case("stall: not connected -> leave it to rebind") { check(!SdkRebindPolicy.shouldKickStall(false, 20 * M, NEVER)) }
        case("stall: 20:40 incident would self-heal by 20:45") {
            // 驅動 20:40:00 崩、動作最後一筆 20:39:45 → 每分鐘看一次，第一次符合是 5 分鐘後
            val firstKick = (0..20).first { SdkRebindPolicy.shouldKickStall(true, it * M, NEVER) }
            check(firstKick == 5) { "got $firstKick" }
        }
        // 12-02 複查：心率「徹底重連」把三星斷開之後（空檔、看三星回不回來的那幾分鐘、補連放棄後）舊的停擺保護不踢
        case("stall: hard reconnect busy -> leave it to the capped rebind (old rule would kick every 5 min forever)") {
            check(!SdkRebindPolicy.shouldKickStall(true, 20 * M, NEVER, hardBusy = true))
            check(SdkRebindPolicy.shouldKickStall(true, 20 * M, NEVER, hardBusy = false))
            // 補連放棄後的一小時：hardBusy 一次都不踢；沒有 hardBusy 的舊規則 0、5、10…60 分各踢一次，沒有上限
            var busy = 0; var old = 0; var lastB = -NEVER / 2; var lastO = -NEVER / 2
            for (m in 0..60) {
                val now = m * M; val streamAge = (m + 10) * M
                if (SdkRebindPolicy.shouldKickStall(true, streamAge, now - lastB, hardBusy = true)) { busy++; lastB = now }
                if (SdkRebindPolicy.shouldKickStall(true, streamAge, now - lastO)) { old++; lastO = now }
            }
            check(busy == 0 && old == 13) { "busy=$busy old=$old" }
        }
        case("remote restart_collector: stream alive -> cheap restartTrackers, not rebind") {
            check(!SdkRebindPolicy.remoteKickRebinds(60_000L, false))
            check(!SdkRebindPolicy.remoteKickRebinds(5 * M - 1, false))
        }
        case("remote restart_collector: stream dead 5 min -> rebind (restartTrackers can't reconnect, F18)") {
            check(SdkRebindPolicy.remoteKickRebinds(5 * M, false))
        }
        case("remote restart_collector: after hard-reconnect gave up -> rebind even if stream age looks fresh") {
            check(SdkRebindPolicy.remoteKickRebinds(0L, true))
        }
        println("SdkRebindPolicyTest: $passed/$total passed")
    }
}
