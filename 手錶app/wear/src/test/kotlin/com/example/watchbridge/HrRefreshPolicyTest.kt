package com.example.watchbridge

import com.example.watchbridge.HrRefreshPolicy.HardAct
import com.example.watchbridge.HrRefreshPolicy.SdkCheck

/**
 * Standalone offline test (11-07 code99)：心率重掛與權限缺失紀錄。跑法同 SayPolicyTest（見 工程日誌 11-06）。
 * 12-02 加：silent-3 脫錶不重掛、徹底重連、三星補連、hard_restart 防連發。
 * 12-02 複查改：「脫錶」要別的感測器也沒說戴著才算、OFF_BODY 滿一小時過期、戴著時的假 OFF_BODY 不歸零；
 *   加 4 段真資料重放（11-18、11-12、11-17、12-01，輸入怎麼抽的見各段註解）。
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
        case("11-07 real case: two background perms revoked") {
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

        // ── 12-02 silent-3 ① 脫錶時看門狗不重掛，遠端照掛 ──
        case("watchdog, off body -> do NOT re-register (12-01 20:09/20:29 on the table)") {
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
        // ── 12-02 複查：isOffBody(raw, 那句幾毫秒前, 佩戴融合判斷是 off, 別的感測器說戴著) ──
        val MIN1 = 60_000L
        val HOUR = 60 * MIN1
        case("isOffBody: HS says OFF_BODY (fresh) and skin/motion don't say worn -> off body (table)") {
            check(P.isOffBody(P.AVAIL_OFF_BODY, 5 * MIN1, wearOff = false, worn = false))
            check(P.isOffBody(P.AVAIL_OFF_BODY, HOUR, wearOff = false, worn = false))   // 剛好一小時還算
        }
        case("isOffBody: fused off and skin/motion don't say worn -> off body (her off button / table)") {
            check(P.isOffBody(P.AVAIL_ACQUIRING, 5 * MIN1, wearOff = true, worn = false))
            check(P.isOffBody("", Long.MAX_VALUE, wearOff = true, worn = false))
        }
        case("isOffBody: skin+delta+motion say worn -> NOT off body, whatever HS/fused say (fake OFF_BODY while stuck)") {
            check(!P.isOffBody(P.AVAIL_OFF_BODY, 1 * MIN1, wearOff = true, worn = true))
            check(!P.isOffBody(P.AVAIL_ACQUIRING, 10 * MIN1, wearOff = true, worn = true))   // 舊測試第 62 行鎖死的就是這種，改掉
        }
        case("isOffBody: OFF_BODY older than an hour no longer counts (11-11 22:42 word blocked 23:43-00:30)") {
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
        case("acq streak: worn + (fake) OFF_BODY still counts as stuck (11-18 ACQUIRING/OFF_BODY alternation)") {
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
        case("worn: 11-17 asleep numbers (skin 34.2, delta 2.8, peak 632)") {
            check(P.wornByOtherSensors(34.2, 2.8, FRESH, FRESH, 632.0))
        }
        case("not worn: 12-01 on the table (skin 27.4, delta 0.5, peak 6.2)") {
            check(!P.wornByOtherSensors(27.4, 0.5, FRESH, FRESH, 6.2))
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

        // ── 12-02 複查：拿真資料重放看門狗（修正後的判法）──
        //   每一踢的輸入是 生理資料/手錶橋接/<日>.jsonl 在那一刻看得到的東西（抽法：scratchpad fix_offbody/dump_kicks2.py，只讀）：
        //   reset＝這一踢和上一踢之間發生過什麼（"restart" 服務重啟、"chg" 充電過、"pulse" 心率回來過），照 CollectorService 的歸零規則；
        //   raw＝HS 最後一句、rawAgeS＝那句幾秒前、wearOff＝佩戴融合判斷是不是 off、skin／delta／tempAgeS＝皮溫、溫差、溫度幾秒前、
        //   peak＝上次歸零以來到這一踢每分鐘動作量的最大值。動作是這一分鐘剛進來的（看門狗就跑在動作窗口上）→ motionAge＝0。
        //   每一踢輸出：go＝不算脫錶、照舊重掛 HS；skip＝算脫錶、不重掛；HARD＝這一踢改做徹底重連。
        class K(val at: String, val reset: String, val raw: String, val rawAgeS: Long, val wearOff: Boolean,
                val skin: Double, val delta: Double, val tempAgeS: Long, val peak: Double)
        fun replay(kicks: List<K>): List<String> {
            val out = mutableListOf<String>()
            var streak = 0; var peak = 0.0; var tries = 0; var gaveUp = false; var lastHardS = -1L
            for (k in kicks) {
                val hms = k.at.split(":").map { it.toLong() }
                val t = hms[0] * 3600 + hms[1] * 60 + hms[2]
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

        
        
        //   複查時的版本：7 踢裡 5 踢判成脫錶跳過、連第幾踢一直被歸零，這段一次徹底重連都不會做。
        case("replay 11-18 19:40-21:34 (worn, stuck, fake OFF_BODY): never skipped, hard reconnect at 20:43") {
            val got = replay(listOf(
                K("19:40:27", "restart", OFFB, 71, true, 36.12, 5.66, 38, 62.28),
                K("20:01:27", "", ACQ, 132, true, 33.24, 2.89, 48, 631.15),
                K("20:22:24", "", ACQ, 823, true, 34.59, 3.15, 56, 61.70),
                K("20:43:23", "", ACQ, 177, true, 34.16, 1.81, 57, 568.25),
                K("21:03:32", "", ACQ, 1208, true, 34.15, 1.09, 2, 473.45),
                K("21:18:37", "", ACQ, 904, false, 35.41, 0.99, 0, 191.64),
                K("21:34:24", "", ACQ, 947, false, 36.50, 1.41, 47, 155.50),
            ))
            check(got == listOf("go", "go", "go", "HARD", "go", "go", "go")) { got.toString() }
        }

        
        //   徹底重連未必救得了，這裡只驗「不會被擋」）。01:44 服務重啟；01:49～02:30、03:22～03:37、04:10～04:30、05:24～05:30
        //   四次放上充電座（那幾句 OFF_BODY 多半是拿去充電）。05:31 剛下充電座、錶身 40.1 度 → 不算戴著、佩戴判斷 off → 跳過。
        case("replay 11-12 00:57-05:31 (worn, 4 charger breaks): hard reconnect at 03:20; only 05:31 (skin 40.1 off charger) skipped") {
            val got = replay(listOf(
                K("00:57:37", "", ACQ, 959, false, 33.34, 1.74, 48, 679.28),
                K("01:13:35", "", ACQ, 957, false, 33.79, 1.73, 57, 310.79),
                K("01:28:35", "", ACQ, 900, false, 33.94, 2.00, 0, 132.55),
                K("01:46:09", "restart", ACQ, 65, true, 38.99, 4.93, 12, 56.59),
                K("02:31:01", "chg", ACQ, 6, true, 33.85, 1.59, 49, 37.99),
                K("02:49:10", "", ACQ, 1089, false, 34.54, 2.24, 8, 416.87),
                K("03:04:18", "", ACQ, 907, false, 35.05, 2.26, 0, 368.42),
                K("03:20:11", "", ACQ, 951, false, 34.70, 2.01, 41, 297.88),
                K("03:41:09", "chg", OFFB, 85, true, 37.16, 2.55, 57, 91.71),
                K("04:02:06", "", ACQ, 809, true, 35.24, 3.01, 56, 303.56),
                K("04:31:16", "chg", ACQ, 31, true, 33.61, 1.79, 0, 148.06),
                K("04:47:16", "", ACQ, 959, false, 36.34, 2.43, 58, 864.54),
                K("05:08:12", "", ACQ, 714, true, 35.63, 3.18, 56, 741.34),
                K("05:31:10", "chg", ACQ, 57, true, 40.14, 4.80, 57, 159.09),
            ))
            check(got == listOf("go", "go", "go", "go", "go", "go", "go", "HARD", "go", "go", "go", "go", "go", "skip")) { got.toString() }
        }

        // 11-17 01:08～01:44（複查員要的那一段）：00:53 脫下（OFF_BODY），01:19 戴回去（皮溫 26.5→32.9、動作 200～700），
        //   HS 01:18 只說了 ACQUIRING，佩戴判斷 off 會停到 01:53。01:08 那踢真的在桌上 → 跳過；
        //   01:29 那踢（raw=ACQUIRING、wearOff=true）要算戴著、要重掛、連第幾踢 +1。
        case("replay 11-17: 01:08 table kick skipped; 01:29 back on wrist (ACQUIRING, fused off, skin 32.9) -> re-register, streak 1") {
            val got = replay(listOf(
                K("01:08:16", "pulse", OFFB, 889, true, 28.38, 0.95, 52, 142.77),
                K("01:29:02", "", ACQ, 642, true, 32.89, 4.50, 44, 581.12),
                K("01:44:10", "", ACQ, 907, false, 33.49, 3.38, 0, 909.01),
            ))
            check(got == listOf("skip", "go", "go")) { got.toString() }
            val worn = P.wornByOtherSensors(32.89, 4.50, 44_000L, 0L, 581.12)
            check(worn)
            check(!P.isOffBody(ACQ, 642_000L, wearOff = true, worn = worn))
            check(P.shouldReregister("watchdog", NEVER, NEVER, offBody = false))
            check(P.nextAcqStreak(0, ACQ, hrFresh = false, offBody = false, charging = false, worn = worn) == 1)
        }

        // 12-01 19:49～20:50：錶放桌上（19:25 脫下，21:04 戴回去）。20:09、20:29 照樣不重掛（漏洞大掃描當初要擋的就是這種）。
        //   已知代價，寫下來免得以後以為是 bug：
        //   19:49 錶身還熱（皮溫 35.9、溫差 2.5）又剛被拿動（動作 173）→ 別的感測器以為戴著 → 照舊重掛一次（code118 也會）；
        //   20:50 HS 那句 OFF_BODY 已經滿一小時 → 不算數 → 重掛一次（重掛後 HS 通常馬上又說 OFF_BODY，所以桌上大約一小時一次）。
        case("replay 12-01 19:49-20:50 on the table: 20:09/20:29 skipped; known costs at 19:49 (warm+moved) and 20:50 (word > 1 h)") {
            val got = replay(listOf(
                K("19:49:10", "chg", OFFB, 1435, true, 35.87, 2.47, 0, 173.50),
                K("20:09:13", "", OFFB, 1202, true, 28.31, 0.68, 0, 7.96),
                K("20:29:19", "", OFFB, 2408, true, 26.23, 0.30, 0, 9.11),
                K("20:50:07", "", OFFB, 3656, false, 25.62, 0.22, 36, 9.16),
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
