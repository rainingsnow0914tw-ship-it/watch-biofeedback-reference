package com.example.watchbridge

import com.example.watchbridge.HrRefreshPolicy.HardAct
import com.example.watchbridge.HrRefreshPolicy.SdkCheck

/**
 * 離線測試（自帶 main，不用 JUnit）：心率重掛與權限缺失紀錄、脫錶不重掛、徹底重連、三星補連、hard_restart 防連發。
 * 「脫錶」要別的感測器也沒說戴著才算、OFF_BODY 滿一小時過期、戴著時的假 OFF_BODY 不歸零。
 * 後面有四段情境重播：**數字全部是編的**，只保留實際遇過的形狀（先後順序、隔多久、哪一句話卡在那裡）。
 */
object HrRefreshPolicyTest {
    @JvmStatic
    fun main(args: Array<String>) {
        var passed = 0
        fun case(name: String, block: () -> Unit) { block(); passed += 1; println("PASS $name") }
        val P = HrRefreshPolicy
        val all = P.NEEDED.associateWith { true }
        val bg = "android.permission.health.READ_HEALTH_DATA_IN_BACKGROUND"
        val bsb = "android.permission.BODY_SENSORS_BACKGROUND"

        // missing
        case("all granted -> nothing missing") { check(P.missing(all).isEmpty()) }
        case("two background perms revoked after an update") {
            val g = all + mapOf(bg to false, bsb to false)
            check(P.missing(g) == listOf(bsb, bg)) { P.missing(g).toString() }
        }
        case("unknown perm counts as missing") { check(P.missing(emptyMap()) == P.NEEDED) }

        // shouldReportPerms
        case("first check, all fine -> no record") { check(!P.shouldReportPerms(emptyList(), null, 0, 1000)) }
        case("first check, missing -> record") { check(P.shouldReportPerms(listOf(bg), null, 0, 1000)) }
        case("same missing within an hour -> quiet") { check(!P.shouldReportPerms(listOf(bg), listOf(bg), 0, 30 * 60_000L)) }
        case("same missing after an hour -> record again") { check(P.shouldReportPerms(listOf(bg), listOf(bg), 0, 60 * 60_000L)) }
        case("list changed -> record now") { check(P.shouldReportPerms(listOf(bg, bsb), listOf(bg), 0, 1000)) }
        case("fixed (missing -> none) -> record now, so we see it recovered") { check(P.shouldReportPerms(emptyList(), listOf(bg), 0, 1000)) }
        case("still fine -> quiet") { check(!P.shouldReportPerms(emptyList(), emptyList(), 0, 99 * 60 * 60_000L)) }

        // shouldReregister
        val NEVER = Long.MAX_VALUE
        case("remote always re-registers") { check(P.shouldReregister("remote", 0, 0)) }
        case("open, hr fresh -> leave it") { check(!P.shouldReregister("open", 30_000, NEVER)) }
        case("open, hr stale, never re-registered -> re-register") { check(P.shouldReregister("open", NEVER, NEVER)) }
        case("open, hr stale, re-registered 1 min ago -> wait") { check(!P.shouldReregister("open", NEVER, 60_000)) }
        case("watchdog, hr stale 10 min, last rereg 5 min ago -> re-register") { check(P.shouldReregister("watchdog", 600_000, 300_000)) }
        case("watchdog, hr fresh -> leave it") { check(!P.shouldReregister("watchdog", 5_000, NEVER)) }

        // ── ① 脫錶時看門狗不重掛，遠端照掛 ──
        case("watchdog, off body -> do NOT re-register (watch lying on the table)") {
            check(!P.shouldReregister("watchdog", 600_000, NEVER, offBody = true))
        }
        case("watchdog, worn, hr dead -> still re-registers as before") {
            check(P.shouldReregister("watchdog", 600_000, NEVER, offBody = false))
        }
        case("remote while off body -> still re-registers (a person asked)") {
            check(P.shouldReregister("remote", 0, 0, offBody = true))
        }
        case("open / stall keep old behaviour even if the flag were passed") {
            check(P.shouldReregister("open", NEVER, NEVER, offBody = true))
            check(P.shouldReregister("stall", NEVER, NEVER, offBody = true))
        }
        // ── isOffBody(raw, 那句幾毫秒前, 佩戴融合判斷是 off, 別的感測器說戴著) ──
        val MIN1 = 60_000L
        val HOUR = 60 * MIN1
        case("isOffBody: HS says OFF_BODY (fresh) and skin/motion don't say worn -> off body (table)") {
            check(P.isOffBody(P.AVAIL_OFF_BODY, 5 * MIN1, wearOff = false, worn = false))
            check(P.isOffBody(P.AVAIL_OFF_BODY, HOUR, wearOff = false, worn = false))   // 剛好一小時還算
        }
        case("isOffBody: fused off and skin/motion don't say worn -> off body (off button / table)") {
            check(P.isOffBody(P.AVAIL_ACQUIRING, 5 * MIN1, wearOff = true, worn = false))
            check(P.isOffBody("", Long.MAX_VALUE, wearOff = true, worn = false))
        }
        case("isOffBody: skin+delta+motion say worn -> NOT off body, whatever HS/fused say (fake OFF_BODY while stuck)") {
            check(!P.isOffBody(P.AVAIL_OFF_BODY, 1 * MIN1, wearOff = true, worn = true))
            check(!P.isOffBody(P.AVAIL_ACQUIRING, 10 * MIN1, wearOff = true, worn = true))   // 第一版把這種當成脫錶，重掛就這樣被擋掉
        }
        case("isOffBody: OFF_BODY older than an hour no longer counts (one old word must not block forever)") {
            check(!P.isOffBody(P.AVAIL_OFF_BODY, HOUR + 1, wearOff = false, worn = false))
            check(!P.isOffBody(P.AVAIL_OFF_BODY, 61 * MIN1, wearOff = false, worn = false))
        }
        case("isOffBody: nothing says off -> not off body") {
            check(!P.isOffBody(P.AVAIL_ACQUIRING, 5 * MIN1, wearOff = false, worn = false))
            check(!P.isOffBody("", Long.MAX_VALUE, wearOff = false, worn = false))
            check(!P.isOffBody(P.AVAIL_UNAVAILABLE, 1 * MIN1, wearOff = false, worn = false))
        }
        case("skip log: first of an off-body stretch only, resets when worn again") {
            var logged = false
            val (a, l1) = P.offBodySkipLog(true, logged); logged = l1
            val (b, l2) = P.offBodySkipLog(true, logged); logged = l2
            val (c, l3) = P.offBodySkipLog(false, logged); logged = l3
            val (d, l4) = P.offBodySkipLog(true, logged); logged = l4
            check(a && !b && !c && d && logged) { "$a $b $c $d $logged" }
        }

        // ── ② 連續 ACQUIRING 計數 ──
        val ACQ = P.AVAIL_ACQUIRING
        case("acq streak counts kicks still ACQUIRING") {
            var s = 0
            repeat(4) { s = P.nextAcqStreak(s, ACQ, hrFresh = false, offBody = false, charging = false, worn = false) }
            check(s == 4) { "s=$s" }
        }
        case("acq streak: worn + (fake) OFF_BODY still counts as stuck (ACQUIRING/OFF_BODY take turns)") {
            var s = 0
            for (raw in listOf(P.AVAIL_OFF_BODY, ACQ, P.AVAIL_OFF_BODY, ACQ)) {
                s = P.nextAcqStreak(s, raw, hrFresh = false, offBody = false, charging = false, worn = true)
            }
            check(s == 4) { "s=$s" }
        }
        case("acq streak: OFF_BODY without skin/motion saying worn -> reset") {
            check(P.nextAcqStreak(3, P.AVAIL_OFF_BODY, hrFresh = false, offBody = false, charging = false, worn = false) == 0)
        }
        case("acq streak resets on hr back / off body / charging / AVAILABLE / UNAVAILABLE / never heard") {
            check(P.nextAcqStreak(3, ACQ, hrFresh = true, offBody = false, charging = false, worn = true) == 0)
            check(P.nextAcqStreak(3, ACQ, hrFresh = false, offBody = true, charging = false, worn = false) == 0)
            check(P.nextAcqStreak(3, ACQ, hrFresh = false, offBody = false, charging = true, worn = true) == 0)
            check(P.nextAcqStreak(3, P.AVAIL_AVAILABLE, hrFresh = false, offBody = false, charging = false, worn = true) == 0)
            check(P.nextAcqStreak(3, P.AVAIL_UNAVAILABLE, hrFresh = false, offBody = false, charging = false, worn = true) == 0)
            check(P.nextAcqStreak(3, "", hrFresh = false, offBody = false, charging = false, worn = true) == 0)
        }

        // ── 「戴著」不靠心率 ──
        val FRESH = 60_000L
        case("worn: asleep (made up: skin 33.0, delta 2.0, peak 300)") {
            check(P.wornByOtherSensors(33.0, 2.0, FRESH, FRESH, 300.0))
        }
        case("not worn: on the table (made up: skin 25.0, delta 0.3, peak 3)") {
            check(!P.wornByOtherSensors(25.0, 0.3, FRESH, FRESH, 3.0))
        }
        case("worn: exactly on every threshold counts, a hair outside any one does not") {
            val tMax = P.WORN_TEMP_FRESH_MS; val mMax = P.WORN_MOTION_FRESH_MS
            check(P.wornByOtherSensors(30.0, 1.0, tMax, mMax, 20.0))
            check(P.wornByOtherSensors(40.0, 1.0, tMax, mMax, 20.0))
            check(!P.wornByOtherSensors(29.9, 1.0, tMax, mMax, 20.0))
            check(!P.wornByOtherSensors(40.1, 1.0, tMax, mMax, 20.0))
            check(!P.wornByOtherSensors(30.0, 0.9, tMax, mMax, 20.0))
            check(!P.wornByOtherSensors(30.0, 1.0, tMax + 1, mMax, 20.0))
            check(!P.wornByOtherSensors(30.0, 1.0, tMax, mMax + 1, 20.0))
            check(!P.wornByOtherSensors(30.0, 1.0, tMax, mMax, 19.9))
        }
        case("not worn: warm skin but dead-still hour (table right after hand)") {
            check(!P.wornByOtherSensors(33.0, 2.0, FRESH, FRESH, 7.0))
        }
        case("not worn: just off the charger (skin 42.5) -> wait for next kick") {
            check(!P.wornByOtherSensors(42.5, 3.0, FRESH, FRESH, 300.0))
        }
        case("not worn: no temperature yet / stale / motion stream dead") {
            check(!P.wornByOtherSensors(Double.NaN, Double.NaN, Long.MAX_VALUE, FRESH, 300.0))
            check(!P.wornByOtherSensors(34.0, 2.5, 46 * 60_000L, FRESH, 300.0))
            check(!P.wornByOtherSensors(34.0, 2.5, FRESH, 6 * 60_000L, 300.0))
        }

        // ── 徹底重連決策 ──
        val TWO_H = 2 * 60 * 60_000L
        case("4 ACQUIRING kicks + worn + not charging -> hard reconnect") {
            check(P.decideHard(4, true, false, false, NEVER, 0, false) == HardAct.RECONNECT)
        }
        case("3 kicks -> not yet") {
            check(P.decideHard(3, true, false, false, NEVER, 0, false) == HardAct.NONE)
        }
        case("within 2 hours of last one -> no repeat") {
            check(P.decideHard(9, true, false, false, TWO_H - 1, 1, false) == HardAct.NONE)
            check(P.decideHard(9, true, false, false, TWO_H, 1, false) == HardAct.RECONNECT)
        }
        case("charging -> never") { check(P.decideHard(9, true, false, true, NEVER, 0, false) == HardAct.NONE) }
        case("off body -> never") { check(P.decideHard(9, true, true, false, NEVER, 0, false) == HardAct.NONE) }
        case("not worn by skin/motion -> never") { check(P.decideHard(9, false, false, false, NEVER, 0, false) == HardAct.NONE) }
        case("3 tries used -> one GIVE_UP record, then quiet (no loop)") {
            check(P.decideHard(9, true, false, false, NEVER, 3, false) == HardAct.GIVE_UP)
            check(P.decideHard(9, true, false, false, NEVER, 3, true) == HardAct.NONE)
        }

        // ── 情境重播：看門狗一踢一踢會怎麼判。數字是編的，形狀是實際遇過的 ──
        //   每一踢的輸入，就是 CollectorService 在那一刻看得到的東西：
        //   atMin＝從這段開始算第幾分鐘；
        //   reset＝這一踢和上一踢之間發生過什麼（"restart" 服務重啟、"chg" 充電過、"pulse" 心率回來過），照 CollectorService 的歸零規則；
        //   raw＝Health Services 最後一句、rawAgeS＝那句幾秒前、wearOff＝佩戴融合判斷是不是 off、
        //   skin／delta／tempAgeS＝皮膚溫度、溫差、溫度幾秒前、peak＝上次歸零以來到這一踢每分鐘動作量的最大值。
        //   動作是這一分鐘剛進來的（看門狗就跑在動作窗口上）→ motionAge＝0。
        //   每一踢輸出：go＝不算脫錶、照舊重掛；skip＝算脫錶、不重掛；HARD＝這一踢改做徹底重連。
        class K(val atMin: Long, val reset: String, val raw: String, val rawAgeS: Long, val wearOff: Boolean,
                val skin: Double, val delta: Double, val tempAgeS: Long, val peak: Double)
        fun replay(kicks: List<K>): List<String> {
            val out = mutableListOf<String>()
            var streak = 0; var peak = 0.0; var tries = 0; var gaveUp = false; var lastHardS = -1L
            for (k in kicks) {
                val t = k.atMin * 60
                when (k.reset) {
                    "restart" -> { streak = 0; peak = 0.0; tries = 0; gaveUp = false; lastHardS = -1L }
                    "chg" -> { streak = 0; peak = 0.0 }
                    "pulse" -> { streak = 0; peak = 0.0; tries = 0; gaveUp = false }
                }
                peak = maxOf(peak, k.peak)
                val worn = P.wornByOtherSensors(k.skin, k.delta, k.tempAgeS * 1000, 0L, peak)
                val off = P.isOffBody(k.raw, k.rawAgeS * 1000, k.wearOff, worn)
                streak = P.nextAcqStreak(streak, k.raw, false, off, false, worn)
                val sinceHard = if (lastHardS >= 0) (t - lastHardS) * 1000 else Long.MAX_VALUE
                val act = P.decideHard(streak, worn, off, false, sinceHard, tries, gaveUp)
                if (act == HardAct.GIVE_UP) gaveUp = true
                if (act == HardAct.RECONNECT) {
                    tries++; lastHardS = t; streak = 0; peak = 0.0; out += "HARD"
                } else {
                    if (streak == 0) peak = 0.0
                    out += if (P.shouldReregister("watchdog", NEVER, NEVER, off)) "go" else "skip"
                }
            }
            return out
        }
        val OFFB = P.AVAIL_OFF_BODY

        // 情境一：一直戴著，心率卡死。服務剛重啟，Health Services 第一句就是 OFF_BODY，之後又自己冒出一次假的，
        //   佩戴判斷跟著停在 off —— 但皮膚一直是暖的，也一直有在動。
        //   第一版的規則：七踢裡大半被當成脫錶跳過、連第幾踢一直被歸零，一次徹底重連都不會做。
        case("replay: worn, stuck, fake OFF_BODY -> never skipped, hard reconnect on the 4th kick") {
            val got = replay(listOf(
                K(0, "restart", OFFB, 45, true, 32.0, 2.2, 25, 90.0),
                K(18, "", ACQ, 240, true, 32.6, 1.9, 30, 260.0),
                K(36, "", OFFB, 300, true, 33.1, 2.4, 20, 110.0),     // 又冒一次假的，照樣算「還卡著」
                K(54, "", ACQ, 420, true, 32.8, 1.6, 40, 340.0),
                K(72, "", ACQ, 1000, true, 33.4, 1.3, 15, 180.0),
                K(90, "", ACQ, 800, false, 34.2, 0.7, 30, 220.0),     // 溫差不夠、說不準戴沒戴；佩戴判斷沒說脫下 → 照舊重掛
                K(108, "", ACQ, 800, false, 33.9, 1.7, 20, 75.0),
            ))
            check(got == listOf("go", "go", "go", "HARD", "go", "go", "go")) { got.toString() }
        }

        // 情境二：戴著好幾個小時、心率一直卡著，中間服務重啟一次、放上充電座三次（每次都要從頭數）。
        //   徹底重連未必救得了，這裡只驗「不會被擋」。最後一踢剛下充電座、錶身超過 40 度 → 不算戴著、佩戴判斷 off → 跳過。
        case("replay: worn for hours with a restart and charger breaks -> one hard reconnect; only the kick right off the hot charger is skipped") {
            val got = replay(listOf(
                K(0, "", ACQ, 800, false, 32.4, 1.6, 20, 380.0),
                K(20, "", ACQ, 800, false, 32.9, 1.5, 30, 210.0),
                K(45, "restart", ACQ, 40, true, 36.8, 3.2, 20, 35.0),
                K(70, "chg", ACQ, 15, true, 32.7, 1.3, 40, 65.0),
                K(90, "", ACQ, 1100, false, 33.2, 1.7, 15, 330.0),
                K(110, "", ACQ, 1100, false, 33.7, 1.9, 25, 280.0),
                K(130, "", ACQ, 1100, false, 33.9, 2.1, 35, 240.0),   // 放下充電座之後連第四踢
                K(155, "chg", OFFB, 110, true, 36.2, 2.7, 45, 75.0),
                K(175, "", ACQ, 900, true, 34.3, 2.6, 50, 190.0),
                K(200, "chg", ACQ, 45, true, 41.0, 4.2, 30, 120.0),
            ))
            check(got == listOf("go", "go", "go", "go", "go", "go", "HARD", "go", "go", "skip")) { got.toString() }
        }

        // 情境三：先放在桌上，後來戴回去。Health Services 只說了 ACQUIRING，佩戴判斷還停在 off。
        //   第一踢真的在桌上（剛放下，溫差和動作都還像戴著，只有皮膚溫度不夠）→ 跳過；
        //   第二踢（raw=ACQUIRING、wearOff=true）要算戴著、要重掛、連第幾踢 +1。
        case("replay: on the table -> skipped; back on the wrist (ACQUIRING, fused still off, warm skin) -> re-register, streak 1") {
            val got = replay(listOf(
                K(0, "pulse", OFFB, 700, true, 26.5, 1.2, 30, 90.0),
                K(18, "", ACQ, 500, true, 32.0, 2.3, 20, 310.0),
                K(36, "", ACQ, 900, false, 32.7, 2.8, 10, 420.0),
            ))
            check(got == listOf("skip", "go", "go")) { got.toString() }
            val worn = P.wornByOtherSensors(32.0, 2.3, 20_000L, 0L, 310.0)
            check(worn)
            check(!P.isOffBody(ACQ, 500_000L, wearOff = true, worn = worn))
            check(P.shouldReregister("watchdog", NEVER, NEVER, offBody = false))
            check(P.nextAcqStreak(0, ACQ, hrFresh = false, offBody = false, charging = false, worn = worn) == 1)
        }

        // 情境四：脫下來放桌上。中間兩踢不重掛（當初要擋的就是這種）。
        //   已知代價，寫下來免得以後以為是 bug：
        //   第一踢：錶身還熱、又剛被拿動 → 別的感測器以為戴著 → 照舊重掛一次；
        //   最後一踢：那句 OFF_BODY 已經滿一小時 → 不算數 → 重掛一次（重掛後它通常馬上又說 OFF_BODY，所以桌上大約一小時一次）。
        case("replay: taken off and left on the table -> middle kicks skipped; known costs at the first (warm + moved) and the last (word > 1 h)") {
            val got = replay(listOf(
                K(0, "chg", OFFB, 900, true, 34.5, 1.8, 20, 130.0),
                K(25, "", OFFB, 1500, true, 27.5, 0.5, 30, 5.0),
                K(50, "", OFFB, 3000, true, 24.5, 0.2, 40, 4.0),
                K(62, "", OFFB, 3720, false, 24.0, 0.1, 10, 4.0),
            ))
            check(got == listOf("go", "skip", "skip", "go")) { got.toString() }
        }

        // ── 重連後三星沒回來的補救，有上限 ──
        val M3 = 3 * 60_000L
        case("sdk: motion back -> done") { check(P.checkSdkAfterHard(10_000, true, 0, NEVER) == SdkCheck.BACK) }
        case("sdk: too early -> wait") { check(P.checkSdkAfterHard(M3 - 1, false, 0, NEVER) == SdkCheck.WAIT) }
        case("sdk: 3 min no motion -> retry, then wait 3 min between retries") {
            check(P.checkSdkAfterHard(M3, false, 0, NEVER) == SdkCheck.RETRY)
            check(P.checkSdkAfterHard(M3 + 60_000, false, 1, 60_000) == SdkCheck.WAIT)
            check(P.checkSdkAfterHard(2 * M3, false, 1, M3) == SdkCheck.RETRY)
        }
        case("sdk: 2 retries used and still dead -> give up (no loop)") {
            check(P.checkSdkAfterHard(3 * M3, false, 2, M3) == SdkCheck.GIVE_UP)
        }

        // ── ③ hard_restart 防連發 ──
        case("hard_restart refused within 3 min of process start") {
            check(!P.hardRestartAllowed(2 * 60_000L))
            check(P.hardRestartAllowed(3 * 60_000L))
        }
        println("ALL $passed PASSED")
    }
}
