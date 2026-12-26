package com.example.watchbridge

/** 離線測試（自帶 main，不用 JUnit）：段落之間的「沒聽到」先續聽、不要馬上送。 */
object ListenGracePolicyTest {
    @JvmStatic
    fun main(args: Array<String>) {
        var passed = 0; var total = 0
        fun case(name: String, block: () -> Unit) { total++; block(); passed++; println("PASS $name") }
        val P = ListenGracePolicy
        val KEEP = ListenGracePolicy.Act.KEEP_LISTENING
        val SEND = ListenGracePolicy.Act.SEND_NOW
        val NONE = ListenGracePolicy.Act.NO_TEXT

        // 最常見的一種：兩句中間停一下，新的那段幾十毫秒就回 code 7，而字早就收好了（partial 是空的）。
        // 第一版在這裡直接送出 —— 後半句還沒講，前半句已經出去了。
        case("code 7 between segments, words already heard -> keep listening, not send") {
            check(P.onError(7, 15, true, true, 0) == KEEP)
        }
        case("code 6 (speech timeout) between segments -> keep listening") { check(P.onError(6, 20, true, true, 0) == KEEP) }

        // 其他錯誤碼照舊：有字先送（不能丟字）
        case("network error 2 with words -> send now (unchanged)") { check(P.onError(2, 20, true, true, 0) == SEND) }
        case("client error 5 with words -> send now (unchanged)") { check(P.onError(5, 20, true, true, 0) == SEND) }
        case("other codes with words -> send now") {
            for (c in intArrayOf(1, 3, 4, 8, 9, 11, 12, 13)) check(P.onError(c, 20, true, true, 0) == SEND) { "code $c" }
        }

        // 新的那段已經冒出半句：續聽的話下一段會把那半句蓋掉 → 先送（舊做法）
        case("code 7 while half a sentence is still pending -> send now") { check(P.onError(7, 7, false, true, 0) == SEND) }
        case("only partial, no onResults yet -> send now (old behaviour)") { check(P.onError(7, 0, false, false, 0) == SEND) }
        case("heard but this segment was not restarted after results -> send now") { check(P.onError(7, 15, true, false, 0) == SEND) }

        // 一個字都沒有：交給原本「15 秒內重聽 3 次」和網路那幾條，不吃它們的計數
        case("nothing heard, code 7 -> NO_TEXT (old 15 s / 3-retry branch)") { check(P.onError(7, 0, true, false, 0) == NONE) }
        case("nothing heard, code 2 -> NO_TEXT (old network branch)") { check(P.onError(2, 0, true, false, 0) == NONE) }
        case("nothing heard after a blank result -> NO_TEXT") { check(P.onError(7, 0, true, true, 0) == NONE) }

        // 次數上限：連續續聽最多 3 次，第 4 次就送，不會變成迴圈（外面還有 60 秒上限）
        case("cap: at most 3 quiet continues in a row, then send") {
            var n = 0
            while (P.onError(7, 15, true, true, n) == KEEP) { n++; check(n <= 10) { "loop not bounded" } }
            check(n == ListenGracePolicy.MAX_QUIET_CONTINUES) { "continued $n times" }
            check(P.onError(7, 15, true, true, n) == SEND)
            check(P.onError(6, 15, true, true, n) == SEND)
        }
        case("new words reset the count (caller sets quietContinues=0 in onResults)") { check(P.onError(7, 30, true, true, 0) == KEEP) }

        println("$passed/$total passed")
    }
}
