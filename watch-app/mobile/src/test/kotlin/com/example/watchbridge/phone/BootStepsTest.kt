package com.example.watchbridge.phone

/** 離線測試（自帶 main，不用 JUnit）：開機時一件失敗，不能害其他件沒做到。 */
object BootStepsTest {
    private var n = 0
    private var bad = 0
    private fun case(name: String, ok: Boolean) { n++; if (ok) println("PASS $name") else { bad++; println("FAIL $name") } }

    @JvmStatic fun main(a: Array<String>) {
        val did = ArrayList<String>()
        val refused = IllegalStateException("系統還在忙")
        val failed = BootSteps.runAll("一" to { did += "一" }, "二" to { throw refused }, "三" to { did += "三" })
        case("★ 中間那件丟例外，後面的照做", did == listOf("一", "三"))
        case("哪一件失敗、為什麼，都回得出來", failed == mapOf("二" to refused))

        did.clear()
        case("都成功就沒有東西要回報", BootSteps.runAll("一" to { did += "一" }, "二" to { did += "二" }).isEmpty() && did == listOf("一", "二"))
        case("連 Error 也接得住（舊系統少了某個類別時丟的就是這種）", BootSteps.runAll("一" to { throw NoClassDefFoundError("x") }, "二" to { did += "三" }).keys == setOf("一") && did.last() == "三")

        println("BootStepsTest: ${n - bad}/$n passed")
        if (bad > 0) kotlin.system.exitProcess(1)
    }
}
