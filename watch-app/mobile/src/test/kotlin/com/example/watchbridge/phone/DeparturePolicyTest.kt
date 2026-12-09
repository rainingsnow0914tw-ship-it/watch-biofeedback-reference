package com.example.watchbridge.phone

import com.example.watchbridge.phone.DeparturePolicy.Ev
import com.example.watchbridge.phone.DeparturePolicy.Watch
import java.io.File
import java.util.Calendar
import java.util.TimeZone

/**
 * Standalone offline test (11-08 code26)：出門前提醒。跑法同 RemoteCommandPolicyTest。
 * 帶一個參數＝手機情境資料夾（電腦上的 生理資料/手機情境）→ 另外用真資料印出學到的時段。
 */
object DeparturePolicyTest {
    val TZ: TimeZone = TimeZone.getTimeZone("Asia/Macau")
    val PFX = listOf("192.168.0.", "192.168.1.")
    const val HOME = "192.168.0."; const val CLINIC = "192.168.1."

    fun at(day: Int, h: Int, m: Int): Long =
        Calendar.getInstance(TZ).apply { clear(); set(2026, Calendar.NOVEMBER, day, h, m, 0) }.timeInMillis

    /** 一次通勤：在 A（ip），離開，trip 分鐘後到 B。 */
    fun trip(day: Int, h: Int, m: Int, fromIp: String, toIp: String, tripMin: Int = 15) = listOf(
        Ev(at(day, h, m) - 60_000, "tick", fromIp),
        Ev(at(day, h, m), "away", null),
        Ev(at(day, h, m) + tripMin * 60_000L, "home", toIp),
    )

    @JvmStatic
    fun main(args: Array<String>) {
        var passed = 0
        fun case(name: String, block: () -> Unit) { block(); passed += 1; println("PASS $name") }
        val P = DeparturePolicy

        // ── departures ──
        case("家→診所 15 分鐘＝一次通勤") {
            val d = P.departures(trip(5, 16, 20, "192.168.0.43", "192.168.1.83"), PFX)
            check(d.size == 1 && d[0].from == HOME && d[0].to == CLINIC) { d.toString() }
        }
        case("Wi-Fi 斷 1.4 秒又連回同一地 → 不算") {
            val e = listOf(Ev(at(8, 0, 27), "tick", "192.168.1.78"), Ev(at(8, 0, 28), "away", null), Ev(at(8, 0, 28) + 1400, "home", "192.168.1.83"))
            check(P.departures(e, PFX).isEmpty())
        }
        case("出門買東西 67 分鐘回家（A→A）→ 不算") {
            check(P.departures(trip(5, 19, 3, "192.168.0.43", "192.168.0.43", 67), PFX).isEmpty())
        }
        case("離開 466 分鐘才到別處 → 不算通勤") {
            check(P.departures(trip(5, 9, 0, "192.168.0.43", "192.168.1.83", 466), PFX).isEmpty())
        }
        case("離開時不知道人在哪（沒有前一筆 ip）→ 不算") {
            check(P.departures(listOf(Ev(at(5, 9, 0), "away", null), Ev(at(5, 9, 15), "home", "192.168.1.148")), PFX).isEmpty())
        }

        // ── learn ──
        val evs = listOf(1, 2, 3, 4, 5).flatMap { trip(it, 16, 15 + it, "192.168.0.43", "192.168.1.83") } +
            listOf(1, 2, 3, 4).flatMap { trip(it + 1, 0, 20 + it * 5, "192.168.1.83", "192.168.0.43") }
        val now = at(7, 12, 0)
        val slots = P.learn(P.departures(evs.sortedBy { it.t }, PFX), now, TZ)
        case("學到兩個時段：診所→家（半夜）、家→診所（16 點多）") {
            check(slots.size == 2) { slots.toString() }
            val toClinic = slots.first { it.to == CLINIC }
            check(toClinic.days == 5 && toClinic.medianMin == 16 * 60 + 18) { toClinic.toString() }
            check(toClinic.remindMin == 16 * 60 + 7) { "p25=16:17 再提早 10 分＝16:07，拿到 ${P.hhmm(toClinic.remindMin)}" }
        }
        case("只有 2 天的路線 → 學不到（不瞎猜）") {
            val two = P.departures(listOf(1, 2).flatMap { trip(it, 9, 0, "192.168.0.43", "192.168.1.83") }, PFX)
            check(P.learn(two, now, TZ).isEmpty())
        }
        case("14 天以前的不算") {
            val old = P.departures(listOf(1, 2, 3).flatMap { trip(it, 9, 0, "192.168.0.43", "192.168.1.83") }, PFX)
            check(P.learn(old, at(20, 12, 0), TZ).isEmpty())
        }
        case("跨午夜一群：23:55、00:05、00:10 合成一個時段") {
            val e = trip(1, 23, 55, "192.168.1.83", "192.168.0.43") + trip(3, 0, 5, "192.168.1.83", "192.168.0.43") +
                trip(4, 0, 10, "192.168.1.83", "192.168.0.43")
            val s = P.learn(P.departures(e.sortedBy { it.t }, PFX), now, TZ)
            check(s.size == 1 && s[0].days == 3) { s.toString() }
            check(s[0].remindMin == 23 * 60 + 45) { P.hhmm(s[0].remindMin) }
        }

        // ── shouldRemind ──
        val slot = slots.first { it.to == CLINIC }      // 提醒 16:07
        val charging = Watch(ageMin = 5, charging = true, offBody = false)
        case("16:10 在家、錶在充電 → 響") { check(P.shouldRemind(slot, at(8, 16, 10), TZ, HOME, charging, emptySet()) != null) }
        case("已經響過 → 不再響") {
            val k = P.shouldRemind(slot, at(8, 16, 10), TZ, HOME, charging, emptySet())!!
            check(P.shouldRemind(slot, at(8, 16, 25), TZ, HOME, charging, setOf(k)) == null)
        }
        case("錶戴著（沒充電、沒脫）→ 不響") { check(P.shouldRemind(slot, at(8, 16, 10), TZ, HOME, Watch(3, false, false), emptySet()) == null) }
        case("錶脫下放著 → 響") { check(P.shouldRemind(slot, at(8, 16, 10), TZ, HOME, Watch(3, false, true), emptySet()) != null) }
        case("錶資料 2 小時沒更新（不知道）→ 不響") { check(P.shouldRemind(slot, at(8, 16, 10), TZ, HOME, Watch(120, true, false), emptySet()) == null) }
        case("沒有錶資料 → 不響") { check(P.shouldRemind(slot, at(8, 16, 10), TZ, HOME, null, emptySet()) == null) }
        case("人已經在診所 → 不響") { check(P.shouldRemind(slot, at(8, 16, 10), TZ, CLINIC, charging, emptySet()) == null) }
        case("還沒到時間（15:50）→ 不響") { check(P.shouldRemind(slot, at(8, 15, 50), TZ, HOME, charging, emptySet()) == null) }
        case("過了 25 分鐘窗（16:40）→ 不響") { check(P.shouldRemind(slot, at(8, 16, 40), TZ, HOME, charging, emptySet()) == null) }
        case("只在週一三出門的時段，週日不響") {
            val s2 = slot.copy(weekdays = setOf(Calendar.MONDAY, Calendar.WEDNESDAY))
            check(P.shouldRemind(s2, at(8, 16, 10), TZ, HOME, charging, emptySet()) == null)   // 11-08 是週日
        }
        println("ALL $passed PASSED")

        if (args.isNotEmpty()) realRun(File(args[0]))
    }

    /** 用電腦上的真資料跑一次學習。只用正規表示式抓 t／kind／ip（單元測試環境沒有 org.json）。 */
    fun realRun(dir: File) {
        val re = Regex("\"t\":(\\d+).*?\"ip\":(null|\"([0-9.]+)\").*?\"kind\":\"([a-z_]+)\"")
        val evs = dir.listFiles().orEmpty().filter { it.name.endsWith(".jsonl") }.sortedBy { it.name }.flatMap { f ->
            f.readLines(Charsets.UTF_8).mapNotNull { l -> re.find(l)?.let { m -> Ev(m.groupValues[1].toLong(), m.groupValues[4], m.groupValues[3].ifEmpty { null }) } }
        }.sortedBy { it.t }
        val deps = DeparturePolicy.departures(evs, PFX)
        val now = evs.last().t
        val name = mapOf(HOME to "家", CLINIC to "診所")
        println("\n== 真資料：${dir.listFiles()?.size} 天、${evs.size} 筆事件、通勤 ${deps.size} 次")
        deps.forEach { println("   ${DeparturePolicy.dayKey(it.t, TZ)} ${DeparturePolicy.hhmm(DeparturePolicy.minuteOfDay(it.t, TZ))} ${name[it.from]}→${name[it.to]}") }
        val slots = DeparturePolicy.learn(deps, now, TZ)
        println("== 學到的時段（近 14 天、≥3 天）：")
        if (slots.isEmpty()) println("   （沒有）")
        slots.forEach { s ->
            println("   ${name[s.from]}→${name[s.to]}：平常 ${DeparturePolicy.hhmm(s.medianMin)} 出門（最早 ${DeparturePolicy.hhmm(s.earliestMin)}、最晚 ${DeparturePolicy.hhmm(s.latestMin)}，${s.days} 天 ${s.n} 次，星期 ${s.weekdays.sorted()}）→ ${DeparturePolicy.hhmm(s.remindMin)} 提醒")
        }
    }
}
