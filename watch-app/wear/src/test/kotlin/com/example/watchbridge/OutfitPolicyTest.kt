package com.example.watchbridge

import java.time.LocalDate
import java.util.TimeZone

/** 離線測試（自帶 main，不用 JUnit）：一天換一套，而且是「錶自己的那一天」。 */
object OutfitPolicyTest {
    private var n = 0
    private var bad = 0
    private fun case(name: String, ok: Boolean) { n++; if (ok) println("PASS $name") else { bad++; println("FAIL $name") } }

    @JvmStatic fun main(a: Array<String>) {
        val d = LocalDate.of(2026, 1, 1)
        val row = (0L until 10L).map { OutfitPolicy.pick(5, d.plusDays(it)) }
        case("每天換下一套，五套輪一圈", (1 until row.size).all { row[it] == row[it - 1] % 5 + 1 })
        case("五套都會輪到，不會超出範圍", row.toSet() == setOf(1, 2, 3, 4, 5))
        case("同一天問幾次都一樣", OutfitPolicy.pick(5, d) == OutfitPolicy.pick(5, d))

        // 這兩個時區差 25 小時，任何時刻的日期都不同天 → 一定是不同的衣服。寫死時區的話，兩邊會一樣。
        val keep = TimeZone.getDefault()
        try {
            fun wornIn(tz: String): Int { TimeZone.setDefault(TimeZone.getTimeZone(tz)); return OutfitPolicy.pick(5) }
            val east = wornIn("Pacific/Kiritimati"); val west = wornIn("Pacific/Pago_Pago")
            case("★ 日期跟著錶的時區走，不寫死（$east、$west）", east != west)
        } finally { TimeZone.setDefault(keep) }

        println("OutfitPolicyTest: ${n - bad}/$n passed")
        if (bad > 0) kotlin.system.exitProcess(1)
    }
}
