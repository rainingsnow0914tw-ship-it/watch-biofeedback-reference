package com.example.watchbridge

/** 離線測試（自帶 main，不用 JUnit）：錄音的回執。沒問到的那一輪，一筆都不能記成送到。 */
object AudioReceiptPolicyTest {
    private var n = 0
    private var bad = 0
    private fun case(name: String, ok: Boolean) { n++; if (ok) println("PASS $name") else { bad++; println("FAIL $name") } }

    @JvmStatic fun main(a: Array<String>) {
        val pending = mapOf("one.m4a_100" to "/audio/1_100", "two.m4a_200" to "/audio/2_200")
        case("不見的那一筆是手機收走了，還在的繼續等", AudioReceiptPolicy.delivered(pending, setOf("/audio/2_200")) == setOf("one.m4a_100"))
        case("兩筆都還在，就都還沒送到", AudioReceiptPolicy.delivered(pending, setOf("/audio/1_100", "/audio/2_200")).isEmpty())
        case("真的一筆都不在：全部送到", AudioReceiptPolicy.delivered(pending, emptySet()) == pending.keys)
        case("★ 這一輪沒問到：一筆都不能算送到", AudioReceiptPolicy.delivered(pending, null).isEmpty())
        case("沒有在等的，就沒有東西要記", AudioReceiptPolicy.delivered(emptyMap(), emptySet()).isEmpty())

        println("AudioReceiptPolicyTest: ${n - bad}/$n passed")
        if (bad > 0) kotlin.system.exitProcess(1)
    }
}
