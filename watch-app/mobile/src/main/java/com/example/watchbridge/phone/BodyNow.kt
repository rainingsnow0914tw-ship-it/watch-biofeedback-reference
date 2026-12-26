package com.example.watchbridge.phone

import android.content.Context
import org.json.JSONObject
import java.io.File
import java.io.RandomAccessFile
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/**
 * 身體現況：一小份「現在怎樣」的摘要，由手機自己算，給 GET /body/now 和雲端的備用腦用（Relay.pushBody）。
 *
 * 為什麼由手機算：原本的路是 錶 → 手機 → 家裡電腦整理成摘要 → 腦，電腦一關機，雲端的腦就什麼都看不到。
 * 可是資料本來就一直在手機上。
 *
 * 只放數字摘要（最近心率、皮膚溫、動作量、有沒有戴、電量、手機情境、最近一次位置），不放原始資料。
 * 每個數字都帶「幾分鐘前」：藍牙是成批送的，腦要能說「這是 N 分鐘前的」。沒有就不放，不補值。
 */
object BodyNow {
    private const val TAIL_BYTES = 250_000L
    private fun iso() = SimpleDateFormat("yyyy-MM-dd'T'HH:mm:ss", Locale.US)

    private fun tail(f: File): List<String> = runCatching {
        RandomAccessFile(f, "r").use { raf ->
            val from = maxOf(0L, raf.length() - TAIL_BYTES)
            raf.seek(from)
            if (from > 0) raf.readLine()          // 丟掉被切一半的那行
            val out = ArrayList<String>(2000)
            while (true) out.add(raf.readLine() ?: break)
            out
        }
    }.getOrDefault(emptyList())

    private fun ageMin(t: String?, now: Long): Long {
        if (t == null || t.length < 19) return -1
        val ms = runCatching { iso().parse(t.substring(0, 19))!!.time }.getOrNull() ?: return -1
        return (now - ms) / 60_000
    }

    private fun onBodyOf(o: JSONObject): String = when {
        o.opt("on_body") is String -> o.optString("on_body")
        o.has("on_body") -> if (o.optBoolean("on_body")) "on" else "off"
        else -> "unknown"
    }

    private fun r1(v: Double) = Math.round(v * 10) / 10.0

    fun snapshot(ctx: Context): JSONObject {
        val now = System.currentTimeMillis()
        val out = JSONObject().put("t", now)
        val day = SimpleDateFormat("yyyy-MM-dd", Locale.US).format(Date(now))
        val f = File(ctx.filesDir, "手錶資料").listFiles().orEmpty()
            .filter { it.name.startsWith(day) && it.name.endsWith(".jsonl") }
            .maxByOrNull { it.lastModified() }

        if (f != null) {
            val cut10 = iso().format(Date(now - 10 * 60_000L))
            val cut30 = iso().format(Date(now - 30 * 60_000L))
            var lastT: String? = null; var onBody = "unknown"; var batt = -1; var chg = false
            val hrs = ArrayList<Int>(); var hrLast = 0; var hrT: String? = null
            var skin = Double.NaN; var skinT: String? = null
            val acts = ArrayList<Double>(); var still = Double.NaN; var motT: String? = null
            var lux = Double.NaN
            for (l in tail(f)) {
                if (l.isEmpty() || l[0] != '{') continue
                val o = runCatching { JSONObject(l) }.getOrNull() ?: continue
                val t = o.optString("t"); if (t.isEmpty()) continue
                val type = o.optString("type")
                if (o.has("batt") && o.optInt("batt", -1) >= 0) { batt = o.optInt("batt"); chg = o.optBoolean("charging") }
                if (o.has("on_body")) { onBody = onBodyOf(o); lastT = t }
                when (type) {
                    "hr_ibi" -> if (o.optInt("status") == 1 && o.optInt("hr") > 40) {
                        hrLast = o.optInt("hr"); hrT = t; if (t >= cut10) hrs.add(hrLast)
                    }
                    "hr" -> if (o.optInt("bpm") > 40) {
                        hrLast = o.optInt("bpm"); hrT = t; if (t >= cut10) hrs.add(hrLast)
                    }
                    "skin_temp" -> if (o.opt("skin") is Number) { skin = o.optDouble("skin"); skinT = t }
                    "motion" -> {
                        if (t >= cut10) acts.add(o.optDouble("activity", 0.0))
                        still = o.optDouble("still_ratio", Double.NaN); motT = t
                    }
                    "env" -> if (o.opt("lux") is Number) lux = o.optDouble("lux")
                }
            }
            out.put("last_t", lastT ?: JSONObject.NULL).put("data_age_min", ageMin(lastT, now))
                .put("on_body", onBody).put("batt", batt).put("charging", chg)
            if (hrT != null && hrT!! >= cut30) {
                val h = JSONObject().put("last", hrLast).put("age_min", ageMin(hrT, now)).put("n", hrs.size)
                if (hrs.isNotEmpty()) {
                    val s = hrs.sorted()
                    h.put("min", s.first()).put("max", s.last()).put("med", s[s.size / 2])
                }
                out.put("hr", h)
            }
            if (skinT != null && skinT!! >= cut30 && !skin.isNaN())
                out.put("skin", JSONObject().put("last", r1(skin)).put("age_min", ageMin(skinT, now)))
            if (motT != null && motT!! >= cut30) {
                val m = JSONObject().put("age_min", ageMin(motT, now))
                if (acts.isNotEmpty()) m.put("activity", r1(acts.average()))
                if (!still.isNaN()) m.put("still_ratio", Math.round(still * 100) / 100.0)
                out.put("motion", m)
            }
            if (!lux.isNaN()) out.put("lux", r1(lux))
        } else {
            out.put("data_age_min", -1)
        }

        runCatching {
            val p = PhoneContext.snapshot(ctx)
            val ph = JSONObject().put("home", p.optBoolean("home")).put("screen", p.optBoolean("screen"))
                .put("battery", p.opt("battery")).put("charging", p.optBoolean("charging")).put("spot", p.optString("spot"))
            if (p.optBoolean("usage_access") && !p.isNull("app")) {
                ph.put("app", p.optString("app")).put("app_label", p.optString("app_label")).put("app_min", p.optLong("app_min"))
            }
            out.put("phone", ph)
        }
        runCatching { lastLocation(ctx)?.let { out.put("loc", it) } }   // 最近一次的位置（有給定位權限才有）
        // 手機現在的時區（會自動跟著所在地）。電腦拿來跟自己的時區比，就知道當地幾點，不用人講、也不用開什麼旅行模式。
        runCatching {
            val tz = java.util.TimeZone.getDefault()
            out.put("tz_id", tz.id).put("tz_off_min", tz.getOffset(System.currentTimeMillis()) / 60000)
        }
        return out
    }

    /**
     * 主動跟系統要一次新的定位，最多等 waitMs。回 true＝等到了；沒權限、系統太舊、等不到都回 false，不擋後面的事。
     *
     * 平常只讀系統現成的「最近一次位置」（lastLocation，省電）。但沒有別的 App 在定位的時候，那個值會一直是舊的，
     * 也沒有速度（實測坐車時十幾分鐘都沒有新的）。所以只在使用者開口、而且人不在家裡 Wi-Fi 時要一次（Relay.freshenBody）。
     * 要到的定位，系統會記成「最近一次」，lastLocation 下次讀就是新的。
     */
    fun freshLocation(ctx: Context, waitMs: Long = 8000): Boolean {
        if (android.os.Build.VERSION.SDK_INT < 30) return false
        if (ctx.checkSelfPermission(android.Manifest.permission.ACCESS_FINE_LOCATION) != android.content.pm.PackageManager.PERMISSION_GRANTED) return false
        val lm = ctx.getSystemService(Context.LOCATION_SERVICE) as? android.location.LocationManager ?: return false
        val provider = when {
            lm.allProviders.contains("fused") && lm.isProviderEnabled("fused") -> "fused"
            lm.isProviderEnabled(android.location.LocationManager.GPS_PROVIDER) -> android.location.LocationManager.GPS_PROVIDER
            else -> return false
        }
        val latch = java.util.concurrent.CountDownLatch(1)
        val got = java.util.concurrent.atomic.AtomicBoolean(false)
        val cancel = android.os.CancellationSignal()
        val asked = runCatching {
            lm.getCurrentLocation(provider, cancel, ctx.mainExecutor) { loc -> got.set(loc != null); latch.countDown() }
        }
        if (asked.isFailure) return false
        val done = runCatching { latch.await(waitMs, java.util.concurrent.TimeUnit.MILLISECONDS) }.getOrDefault(false)
        if (!done) runCatching { cancel.cancel() }
        return got.get()
    }

    /** 手機最近一次的位置：不主動開 GPS，只讀系統已經有的。沒權限或沒有就回 null。座標留到小數第 4 位（約 10 公尺）。 */
    private fun lastLocation(ctx: Context): JSONObject? {
        val fine = ctx.checkSelfPermission(android.Manifest.permission.ACCESS_FINE_LOCATION) == android.content.pm.PackageManager.PERMISSION_GRANTED
        val coarse = ctx.checkSelfPermission(android.Manifest.permission.ACCESS_COARSE_LOCATION) == android.content.pm.PackageManager.PERMISSION_GRANTED
        if (!fine && !coarse) return null
        val lm = ctx.getSystemService(Context.LOCATION_SERVICE) as? android.location.LocationManager ?: return null
        var best: android.location.Location? = null
        for (p in listOf("fused", android.location.LocationManager.GPS_PROVIDER, android.location.LocationManager.NETWORK_PROVIDER, android.location.LocationManager.PASSIVE_PROVIDER)) {
            val l = runCatching { lm.getLastKnownLocation(p) }.getOrNull() ?: continue
            if (best == null || l.time > best!!.time) best = l
        }
        val l = best ?: return null
        val now = System.currentTimeMillis()
        fun r4(x: Double) = Math.round(x * 10000) / 10000.0
        return JSONObject().put("lat", r4(l.latitude)).put("lon", r4(l.longitude))
            .put("acc_m", Math.round(l.accuracy)).put("age_min", ((now - l.time) / 60000L).toInt())
            .put("src", l.provider ?: "").put("speed_kmh", if (l.hasSpeed()) Math.round(l.speed * 3.6) else JSONObject.NULL)
    }
}
