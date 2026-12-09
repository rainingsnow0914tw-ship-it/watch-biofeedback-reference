package com.example.watchbridge

/** Standalone offline test (12-02 critic-4)：語音引擎等多久、何時重建、每句回報怎麼寫。跑法同 SayPolicyTest（見 工程日誌 11-06）。 */
object TtsPolicyTest {
    @JvmStatic
    fun main(args: Array<String>) {
        var passed = 0; var total = 0
        fun case(name: String, block: () -> Unit) { total++; block(); passed++; println("PASS $name") }
        val P = TtsPolicy
        val SPEAK = TtsPolicy.Step.SPEAK; val WAIT = TtsPolicy.Step.WAIT; val REINIT = TtsPolicy.Step.REINIT; val GIVE_UP = TtsPolicy.Step.GIVE_UP

        // 引擎等多久
        case("engine ready -> speak right away") { check(P.engineStep(true, 0, false) == SPEAK) }
        case("not ready at 0 s / 3.8 s -> wait") {
            check(P.engineStep(false, 0, false) == WAIT); check(P.engineStep(false, 3_800, false) == WAIT)
        }
        case("not ready at 4 s, not rebuilt yet -> rebuild once") { check(P.engineStep(false, 4_000, false) == REINIT) }
        case("already rebuilt -> keep waiting, never rebuild twice") {
            check(P.engineStep(false, 4_000, true) == WAIT); check(P.engineStep(false, 7_800, true) == WAIT)
        }
        case("8 s and still not ready -> give up (and report)") {
            check(P.engineStep(false, 8_000, true) == GIVE_UP); check(P.engineStep(false, 8_000, false) == GIVE_UP)
        }
        case("ready right at the deadline still speaks") { check(P.engineStep(true, 8_200, true) == SPEAK) }

        // 11-21 20:44 溫泉鎮重播：引擎一直沒好。以前 4 秒安靜放棄；現在 4 秒重建一次、8 秒照實回報，有上限
        case("11-21 replay: engine never ready -> exactly one rebuild, give up at 8 s, bounded") {
            var t = 0L; var rebuilt = false; var rebuilds = 0; var ticks = 0
            while (true) {
                val s = P.engineStep(false, t, rebuilt)
                if (s == GIVE_UP) break
                if (s == REINIT) { rebuilt = true; rebuilds++ }
                t += P.TICK_MS; ticks++
                check(ticks < 1000) { "not bounded" }
            }
            check(rebuilds == 1) { "rebuilds=$rebuilds" }
            check(t == P.GIVE_UP_MS) { "gave up at $t" }
        }

        // 引擎不收這句（speak 回錯誤，多半是斷線）
        case("speak() refused, not rebuilt -> rebuild") { check(P.onSpeakError(false) == REINIT) }
        case("speak() refused after rebuild -> give up") { check(P.onSpeakError(true) == GIVE_UP) }
        case("refused -> rebuilt engine ready at 1.5 s -> refused again -> give up, no third try") {
            check(P.onSpeakError(false) == REINIT)
            check(P.engineStep(true, 1_500, true) == SPEAK)
            check(P.onSpeakError(true) == GIVE_UP)
        }

        // 唸了沒（引擎 onStart 之後）
        case("engine started, volume 7 -> spoke") { check(P.heardResult(7) == "唸了") }
        case("engine started, volume 0 -> muted, vibrate only") { check(P.heardResult(0) == "靜音只震") }
        case("volume unreadable (-1) -> do not guess silence") { check(P.heardResult(-1) == "唸了") }

        // 只給字的原因（跟 SayPolicy.shouldSpeak 同一條判斷）
        case("will speak -> no reason") { check(P.textOnlyWhy(true, false, false, false, false) == null) }
        case("computer asked text only") { check(P.textOnlyWhy(false, false, false, false, false) == "電腦要只給字") }
        case("app quiet mode") { check(P.textOnlyWhy(true, false, true, false, false) == "安靜模式") }
        case("DND / sleep mode") { check(P.textOnlyWhy(true, false, false, true, false) == "勿擾或睡眠模式") }
        case("theater mode") { check(P.textOnlyWhy(true, false, false, false, true) == "劇院模式") }
        case("wake call always speaks, even with everything quiet") { check(P.textOnlyWhy(false, true, true, true, true) == null) }
        case("a reason exists exactly when SayPolicy says text only, never 不明") {
            val tf = listOf(true, false)
            for (sp in tf) for (w in tf) for (q in tf) for (d in tf) for (th in tf) {
                val speaks = SayPolicy.shouldSpeak(sp, w, q, d || th)
                val why = P.textOnlyWhy(sp, w, q, d, th)
                check((why == null) == speaks) { "sp=$sp w=$w q=$q d=$d th=$th" }
                check(why != "不明") { "sp=$sp w=$w q=$q d=$d th=$th" }
            }
        }
        case("ringer names") {
            check(P.ringerName(0) == "靜音"); check(P.ringerName(1) == "震動"); check(P.ringerName(2) == "聲音"); check(P.ringerName(-1) == "讀不到")
        }

        println("$passed/$total passed")
    }
}
