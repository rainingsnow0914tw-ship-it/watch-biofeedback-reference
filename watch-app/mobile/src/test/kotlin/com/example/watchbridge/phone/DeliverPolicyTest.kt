package com.example.watchbridge.phone

/** Standalone offline unit test: no Android runtime, network, phone, watch, or ADB. */
object DeliverPolicyTest {
    @JvmStatic
    fun main(args: Array<String>) {
        var passed = 0
        val min = 60_000L

        fun case(name: String, block: () -> Unit) {
            block()
            passed += 1
            println("PASS $name")
        }

        fun eq(a: Any?, b: Any?) = check(a == b) { "expected $a, got $b" }

        case("錶收到了就完成，不管放了多久") {
            eq(DeliverPolicy.Next.ADVANCE, DeliverPolicy.next(1, "提醒", 0))
            eq(DeliverPolicy.Next.ADVANCE, DeliverPolicy.next(2, "回話", 5 * 60 * min))
            eq(DeliverPolicy.Next.ADVANCE, DeliverPolicy.next(1, null, 99 * min))
        }
        case("錶沒收到的提醒留著重試，三十分鐘內不放棄") {
            eq(DeliverPolicy.Next.HOLD, DeliverPolicy.next(0, "提醒", 0))
            eq(DeliverPolicy.Next.HOLD, DeliverPolicy.next(0, "提醒", 29 * min))
            eq(DeliverPolicy.Next.GIVE_UP, DeliverPolicy.next(0, "提醒", 31 * min))
        }
        case("錶沒收到的一般回話只留十分鐘") {
            eq(DeliverPolicy.Next.HOLD, DeliverPolicy.next(0, "回話", 9 * min))
            eq(DeliverPolicy.Next.GIVE_UP, DeliverPolicy.next(0, "回話", 11 * min))
            eq(DeliverPolicy.Next.GIVE_UP, DeliverPolicy.next(0, null, 11 * min))
            eq(DeliverPolicy.Next.GIVE_UP, DeliverPolicy.next(0, "", 11 * min))
        }
        case("叫醒、警報、帶 wake 的也算要緊") {
            check(DeliverPolicy.isUrgent("叫醒")); check(DeliverPolicy.isUrgent("警報")); check(DeliverPolicy.isUrgent("提醒"))
            check(DeliverPolicy.isUrgent("回話", wake = true)); check(DeliverPolicy.isUrgent(null, wake = true))
            check(!DeliverPolicy.isUrgent("回話")); check(!DeliverPolicy.isUrgent(null)); check(!DeliverPolicy.isUrgent(""))
            eq(DeliverPolicy.Next.HOLD, DeliverPolicy.next(0, "警報", 20 * min))
            eq(DeliverPolicy.Next.HOLD, DeliverPolicy.next(0, "叫醒", 20 * min))
            eq(DeliverPolicy.Next.HOLD, DeliverPolicy.next(0, null, 20 * min, wake = true))
            check(DeliverPolicy.phoneFallback(0, "警報", alreadyShown = false))
            check(DeliverPolicy.phoneFallback(0, "叫醒", alreadyShown = false))
            check(DeliverPolicy.phoneFallback(0, "回話", alreadyShown = false, wake = true))
        }
        case("只有沒送到的要緊訊息才改叫手機，而且只叫一次") {
            check(DeliverPolicy.phoneFallback(0, "提醒", alreadyShown = false))
            check(!DeliverPolicy.phoneFallback(0, "提醒", alreadyShown = true))
            check(!DeliverPolicy.phoneFallback(1, "提醒", alreadyShown = false))
            check(!DeliverPolicy.phoneFallback(0, "回話", alreadyShown = false))
            check(!DeliverPolicy.phoneFallback(0, null, alreadyShown = false))
        }
        case("送到別支錶、主錶沒收到：不重送，但提醒要補叫手機") {
            eq(DeliverPolicy.Next.ADVANCE, DeliverPolicy.next(1, "提醒", 0))
            check(DeliverPolicy.phoneFallback(1, "提醒", alreadyShown = false, mainGotIt = false))
            check(!DeliverPolicy.phoneFallback(1, "提醒", alreadyShown = false, mainGotIt = true))
            check(!DeliverPolicy.phoneFallback(1, "回話", alreadyShown = false, mainGotIt = false))
        }
        case("游標只推到第一則沒完成的前面；後面完成的不算（不會整串卡住）") {
            eq(100L, DeliverPolicy.cursor(100, listOf(101, 102, 103), setOf(102, 103)))     // 101 卡住 → 不動
            eq(102L, DeliverPolicy.cursor(100, listOf(101, 102, 103), setOf(101, 102)))     // 103 卡住 → 推到 102
            eq(103L, DeliverPolicy.cursor(100, listOf(103, 101, 102), setOf(101, 102, 103)))
            eq(100L, DeliverPolicy.cursor(100, emptyList(), emptySet()))
            eq(100L, DeliverPolicy.cursor(100, listOf(99, 100), setOf(99, 100)))
        }
        case("同一則提醒的追叫只留最新一則") {
            eq("澆花", DeliverPolicy.chaseKey("提醒", "⏰ 09:00 了：澆花"))
            eq("澆花", DeliverPolicy.chaseKey("提醒", "⏰ 09:00 了：澆花（晚了 7 分鐘，對不起）"))
            eq("澆花", DeliverPolicy.chaseKey("提醒", "⏰ 第 2 次：澆花"))
            eq(null, DeliverPolicy.chaseKey("回話", "⏰ 第 2 次：澆花"))
            eq(null, DeliverPolicy.chaseKey("提醒", "沒有冒號的字"))
            val items = listOf(
                Triple(1L, "提醒" as String?, "⏰ 09:00 了：澆花"), Triple(2L, "回話" as String?, "好喔"),
                Triple(3L, "提醒" as String?, "⏰ 第 2 次：澆花"), Triple(4L, "提醒" as String?, "⏰ 09:05 了：收衣服"),
                Triple(5L, "提醒" as String?, "⏰ 第 3 次：澆花"))
            eq(setOf(1L, 3L), DeliverPolicy.dropOlderChases(items))
            eq(emptySet<Long>(), DeliverPolicy.dropOlderChases(listOf(Triple(1L, "提醒" as String?, "⏰ 09:00 了：澆花"))))
            eq(emptySet<Long>(), DeliverPolicy.dropOlderChases(emptyList()))
        }
        println("DeliverPolicyTest: $passed passed")
    }
}
