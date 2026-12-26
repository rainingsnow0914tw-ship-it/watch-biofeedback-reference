package com.example.watchbridge.phone

import com.example.watchbridge.phone.DeparturePolicy.Ev
import com.example.watchbridge.phone.DeparturePolicy.Watch
import java.io.File
import java.util.Calendar
import java.util.TimeZone

/**
 * 離線測試（自帶 main，不用 JUnit）：出門前提醒。裡面的地點、時刻、網段全部是編的。
 * 想用自己的紀錄試學一次：第一個參數給「手機情境」資料夾，第二個給自己的網段（跟 /context_config 的 home_prefix 同一種寫法），
 * 會另外印出學到的時段。
 */
object DeparturePolicyTest {
    val TZ: TimeZone = TimeZone.getTimeZone("UTC")
    const val A = "192.0.2."; const val B = "198.51.100."          // 說明文件專用的網段
    val PFX = listOf(A, B)
    const val A_IP = "192.0.2.10"; const val B_IP = "198.51.100.20"

    fun at(day: Int, h: Int, m: Int): Long =
        Calendar.getInstance(TZ).apply { clear(); set(2026, Calendar.MARCH, day, h, m, 0) }.timeInMillis

    /** 走一趟：在一個地方（ip），離開，trip 分鐘後到另一個地方。 */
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
        case("A 地→B 地 15 分鐘＝一趟") {
            val d = P.departures(trip(5, 10, 5, A_IP, B_IP), PFX)
            check(d.size == 1 && d[0].from == A && d[0].to == B) { d.toString() }
        }
        case("Wi-Fi 斷 1.4 秒又連回同一地 → 不算") {
            val e = listOf(Ev(at(8, 13, 40), "tick", "198.51.100.21"), Ev(at(8, 13, 41), "away", null), Ev(at(8, 13, 41) + 1400, "home", B_IP))
            check(P.departures(e, PFX).isEmpty())
        }
        case("出去 45 分鐘又回到原地（A→A）→ 不算") {
            check(P.departures(trip(5, 14, 0, A_IP, A_IP, 45), PFX).isEmpty())
        }
        case("離開超過 90 分鐘才到別處 → 不算（剛好 90 分鐘還算）") {
            check(P.departures(trip(5, 9, 0, A_IP, B_IP, 91), PFX).isEmpty()); check(P.departures(trip(5, 9, 0, A_IP, B_IP, 90), PFX).size == 1)
        }
        case("離開時不知道人在哪（沒有前一筆 ip）→ 不算") {
            check(P.departures(listOf(Ev(at(5, 9, 0), "away", null), Ev(at(5, 9, 15), "home", "198.51.100.30")), PFX).isEmpty())
        }

        // ── learn ──
        val evs = listOf(1, 2, 3, 4, 5).flatMap { trip(it, 10, 5 + it, A_IP, B_IP) } +
            listOf(1, 2, 3, 4).flatMap { trip(it + 1, 15, 20 + it * 5, B_IP, A_IP) }
        val now = at(7, 12, 0)
        val slots = P.learn(P.departures(evs.sortedBy { it.t }, PFX), now, TZ)
        case("學到兩個時段：A→B（10 點多）、B→A（15 點多）") {
            check(slots.size == 2) { slots.toString() }
            val toB = slots.first { it.to == B }
            check(toB.days == 5 && toB.medianMin == 10 * 60 + 8) { toB.toString() }
            check(toB.remindMin == 9 * 60 + 57) { "p25=10:07 再提早 10 分＝09:57，拿到 ${P.hhmm(toB.remindMin)}" }
        }
        case("只有 2 天的路線 → 學不到（不瞎猜）") {
            val two = P.departures(listOf(1, 2).flatMap { trip(it, 9, 0, A_IP, B_IP) }, PFX)
            check(P.learn(two, now, TZ).isEmpty())
        }
        case("14 天以前的不算") {
            val old = P.departures(listOf(1, 2, 3).flatMap { trip(it, 9, 0, A_IP, B_IP) }, PFX)
            check(P.learn(old, at(20, 12, 0), TZ).isEmpty())
        }
        case("跨午夜一群：23:50、00:02、00:14 合成一個時段") {
            val e = trip(1, 23, 50, A_IP, B_IP) + trip(3, 0, 2, A_IP, B_IP) + trip(4, 0, 14, A_IP, B_IP)
            val s = P.learn(P.departures(e.sortedBy { it.t }, PFX), now, TZ)
            check(s.size == 1 && s[0].days == 3) { s.toString() }
            check(s[0].remindMin == 23 * 60 + 40) { P.hhmm(s[0].remindMin) }
        }

        // ── 時區：用手機自己的，不可以寫死 ──
        case("★ 時區跟著手機走，換了就跟著換（不寫死、不記住第一次的）") {
            val keep = TimeZone.getDefault()
            try {
                val t = at(5, 12, 0)                    // UTC 中午
                val got = listOf("Asia/Tokyo", "America/New_York", "UTC").map {
                    TimeZone.setDefault(TimeZone.getTimeZone(it)); P.hhmm(P.minuteOfDay(t, P.localZone()))
                }
                check(got == listOf("21:00", "07:00", "12:00")) { got.toString() }
            } finally { TimeZone.setDefault(keep) }
        }
        case("同一批紀錄，換個時區學到的是當地的幾點") {
            val s = P.learn(P.departures(evs.sortedBy { it.t }, PFX), now, TimeZone.getTimeZone("Asia/Tokyo")).first { it.to == B }
            check(s.medianMin == 19 * 60 + 8) { P.hhmm(s.medianMin) }      // UTC 10:08 ＝ 東京 19:08
        }

        // ── shouldRemind ──
        val slot = slots.first { it.to == B }      // 提醒 09:57
        val charging = Watch(ageMin = 5, charging = true, offBody = false)
        case("10:00 人在 A 地、錶在充電 → 響") { check(P.shouldRemind(slot, at(8, 10, 0), TZ, A, charging, emptySet()) != null) }
        case("已經響過 → 不再響") {
            val k = P.shouldRemind(slot, at(8, 10, 0), TZ, A, charging, emptySet())!!
            check(P.shouldRemind(slot, at(8, 10, 15), TZ, A, charging, setOf(k)) == null)
        }
        case("錶戴著（沒充電、沒脫）→ 不響") { check(P.shouldRemind(slot, at(8, 10, 0), TZ, A, Watch(3, false, false), emptySet()) == null) }
        case("錶脫下放著 → 響") { check(P.shouldRemind(slot, at(8, 10, 0), TZ, A, Watch(3, false, true), emptySet()) != null) }
        case("錶資料 2 小時沒更新（不知道）→ 不響") { check(P.shouldRemind(slot, at(8, 10, 0), TZ, A, Watch(120, true, false), emptySet()) == null) }
        case("沒有錶資料 → 不響") { check(P.shouldRemind(slot, at(8, 10, 0), TZ, A, null, emptySet()) == null) }
        case("人已經在 B 地 → 不響") { check(P.shouldRemind(slot, at(8, 10, 0), TZ, B, charging, emptySet()) == null) }
        case("還沒到時間（09:40）→ 不響") { check(P.shouldRemind(slot, at(8, 9, 40), TZ, A, charging, emptySet()) == null) }
        case("過了 25 分鐘窗（10:30）→ 不響") { check(P.shouldRemind(slot, at(8, 10, 30), TZ, A, charging, emptySet()) == null) }
        case("只在週一三出門的時段，週日不響") {
            val s2 = slot.copy(weekdays = setOf(Calendar.MONDAY, Calendar.WEDNESDAY))
            check(P.shouldRemind(s2, at(8, 10, 0), TZ, A, charging, emptySet()) == null)   // 8 日是週日
            check(P.shouldRemind(s2, at(9, 10, 0), TZ, A, charging, emptySet()) != null)   // 9 日是週一，會響
        }
        println("ALL $passed PASSED")

        if (args.isNotEmpty()) realRun(File(args[0]), args.getOrElse(1) { "192.168.0.,192.168.1." }.split(",").map { it.trim() }.filter { it.isNotEmpty() })
    }

    /** 用自己的紀錄跑一次學習，只印不判。只用正規表示式抓 t／kind／ip（單元測試環境沒有 org.json）。 */
    fun realRun(dir: File, prefixes: List<String>) {
        val re = Regex("\"t\":(\\d+).*?\"ip\":(null|\"([0-9.]+)\").*?\"kind\":\"([a-z_]+)\"")
        val evs = dir.listFiles().orEmpty().filter { it.name.endsWith(".jsonl") }.sortedBy { it.name }.flatMap { f ->
            f.readLines(Charsets.UTF_8).mapNotNull { l -> re.find(l)?.let { m -> Ev(m.groupValues[1].toLong(), m.groupValues[4], m.groupValues[3].ifEmpty { null }) } }
        }.sortedBy { it.t }
        if (evs.isEmpty()) { println("\n${dir.path} 裡沒有可以用的紀錄"); return }
        val tz = DeparturePolicy.localZone()
        val deps = DeparturePolicy.departures(evs, prefixes)
        fun name(p: String) = "第 ${prefixes.indexOf(p) + 1} 組網段"
        println("\n== 自己的紀錄：${dir.listFiles()?.size} 天、${evs.size} 筆事件、走了 ${deps.size} 趟")
        deps.forEach { println("   ${DeparturePolicy.dayKey(it.t, tz)} ${DeparturePolicy.hhmm(DeparturePolicy.minuteOfDay(it.t, tz))} ${name(it.from)}→${name(it.to)}") }
        val slots = DeparturePolicy.learn(deps, evs.last().t, tz)
        println("== 學到的時段（近 14 天、≥3 天）：")
        if (slots.isEmpty()) println("   （沒有）")
        slots.forEach { s ->
            println("   ${name(s.from)}→${name(s.to)}：平常 ${DeparturePolicy.hhmm(s.medianMin)} 出門（最早 ${DeparturePolicy.hhmm(s.earliestMin)}、最晚 ${DeparturePolicy.hhmm(s.latestMin)}，${s.days} 天 ${s.n} 次，星期 ${s.weekdays.sorted()}）→ ${DeparturePolicy.hhmm(s.remindMin)} 提醒")
        }
    }
}
