package com.example.watchbridge.phone

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.PackageManager
import android.app.PendingIntent
import android.app.AppOpsManager
import android.app.usage.UsageEvents
import android.app.usage.UsageStatsManager
import android.os.Process
import org.json.JSONArray
import com.google.android.gms.location.ActivityRecognition
import com.google.android.gms.location.ActivityTransition
import com.google.android.gms.location.ActivityTransitionRequest
import com.google.android.gms.location.DetectedActivity
import android.net.ConnectivityManager
import android.net.LinkProperties
import android.net.Network
import android.net.NetworkCapabilities
import android.net.NetworkRequest
import android.os.BatteryManager
import android.os.Build
import android.os.PowerManager
import android.util.Log
import org.json.JSONObject
import java.io.File
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/**
 * 手機情境。錶看的是身體；手機看的是**人在哪、在幹嘛**。全部不用輪詢：
 *   ① 在家／出門 —— 手機連著已知的 Wi-Fi（自己的 IPv4 落在設定的網段）就算在。
 *      不用 SSID：Android 10 之後讀 SSID 要定位權限＋定位開著。而且手機常駐 VPN 的話，「預設網路」會是 VPN，
 *      所以直接找 **Wi-Fi 傳輸層**那條網路的位址（VPN 疊在上面不影響）。
 *   ② 螢幕亮／暗、解鎖 —— 系統廣播。配「錶很靜」一起看：錶靜＋螢幕亮＝躺著滑手機，不是睡著。
 *   ③ 電量、充電 —— 系統廣播＋黏性 intent。
 *   ④ 活動辨識（靜止／走路／跑步／車上／騎車）—— Google 的 ActivityTransition API，只在轉換時叫醒一次。
 *      要執行期權限 ACTIVITY_RECOGNITION；沒權限就安靜跳過，看門狗每 15 分鐘再試。
 *   ⑤ 正在用哪個 App、用了多久 —— 見下面 ⑤ 那一段。
 *
 * 每一次**狀態改變**才寫一行到 filesDir/手機情境/<日期>.jsonl；另外搭看門狗的鬧鐘補一筆 tick（電量的時間線靠這個）。
 * 電腦端用 GET /context?d=<日期> 拉回去。
 */
object PhoneContext {
    private const val TAG = "WatchBridgePhone"
    const val DIR = "手機情境"
    private const val PREF = "context"
    // 已知地點的網段，逗號分開可以多組，第一組當作「家」。這兩組只是最常見的路由器預設值，
    // 不一樣的話，電腦可用 POST /context_config {home_prefix} 改 —— 沒改對，手機會一直以為人在外面。
    private const val DEFAULT_HOME_PREFIX = "192.168.0.,192.168.1."

    @Volatile private var started = false
    @Volatile private var wifiIp: String? = null     // Wi-Fi 那條網路目前的 IPv4（沒連就 null）
    @Volatile private var lastHome: Boolean? = null
    /** 現在是不是「離開已知地點」狀態（出門沒帶錶那支做確認用）。 */
    fun awayNow(): Boolean = lastHome == false
    @Volatile private var lastScreen: Boolean? = null
    @Volatile private var lastCharging: Boolean? = null
    @Volatile private var activity: String? = null          // 最近一次「進入」的活動；離開且沒新的 → null（不知道）
    @Volatile private var activityRegistered = false

    fun homePrefix(ctx: Context): String =
        ctx.getSharedPreferences(PREF, Context.MODE_PRIVATE).getString("home_prefix", DEFAULT_HOME_PREFIX).orEmpty()

    fun configure(ctx: Context, homePrefix: String) {
        ctx.getSharedPreferences(PREF, Context.MODE_PRIVATE).edit().putString("home_prefix", homePrefix.trim()).apply()
        record(ctx, "config", JSONObject().put("home_prefix", homePrefix.trim()))
    }

    /** BridgeServer.onCreate 叫一次。重複叫不會重複註冊。 */
    @Synchronized
    fun start(ctx: Context) {
        if (started) return
        started = true
        val app = ctx.applicationContext

        // ② 螢幕、③ 充電：系統廣播（只能動態註冊，manifest 收不到 SCREEN_ON/OFF）
        val f = IntentFilter().apply {
            addAction(Intent.ACTION_SCREEN_ON); addAction(Intent.ACTION_SCREEN_OFF); addAction(Intent.ACTION_USER_PRESENT)
            addAction(Intent.ACTION_POWER_CONNECTED); addAction(Intent.ACTION_POWER_DISCONNECTED)
        }
        val r = object : BroadcastReceiver() {
            override fun onReceive(c: Context, i: Intent) {
                val kind = when (i.action) {
                    Intent.ACTION_SCREEN_ON -> "screen_on"
                    Intent.ACTION_SCREEN_OFF -> "screen_off"
                    Intent.ACTION_USER_PRESENT -> "unlock"
                    Intent.ACTION_POWER_CONNECTED -> "charge_on"
                    Intent.ACTION_POWER_DISCONNECTED -> "charge_off"
                    else -> return
                }
                record(app, kind)
                runCatching { PhoneSpot.onEvent(app, kind) }   // 亮滅屏、解鎖時看一眼手機在哪
            }
        }
        runCatching {
            if (Build.VERSION.SDK_INT >= 33) app.registerReceiver(r, f, Context.RECEIVER_NOT_EXPORTED)   // 系統廣播照收
            else app.registerReceiver(r, f)
        }.onFailure { Log.e(TAG, "情境：螢幕／充電廣播註冊失敗", it) }

        // ① Wi-Fi：只盯「有 Wi-Fi 傳輸層」的網路，VPN 疊在上面不管
        runCatching {
            val cm = app.getSystemService(ConnectivityManager::class.java)
            val req = NetworkRequest.Builder().addTransportType(NetworkCapabilities.TRANSPORT_WIFI).build()
            cm.registerNetworkCallback(req, object : ConnectivityManager.NetworkCallback() {
                override fun onLinkPropertiesChanged(n: Network, lp: LinkProperties) { onWifi(app, ipv4Of(lp)) }
                override fun onAvailable(n: Network) { onWifi(app, ipv4Of(cm.getLinkProperties(n))) }
                override fun onLost(n: Network) { onWifi(app, null) }
            })
            // 開機當下的狀態（callback 對已連著的網路也會補一次 onAvailable，但先讀一次比較穩）
            wifiIp = currentWifiIp(cm)
        }.onFailure { Log.e(TAG, "情境：Wi-Fi 回呼註冊失敗", it) }

        lastHome = isHome(app); lastScreen = screenOn(app); lastCharging = charging(app)
        startActivity(app)   // ④ 有權限才會真的註冊
        record(app, "start")
        runCatching { PhoneSpot.start(app) }   // 手機在哪（只在事件時取樣 2.5 秒）
        Log.i(TAG, "情境偵測開了：home=$lastHome screen=$lastScreen charging=$lastCharging ip=$wifiIp")
    }

    private fun onWifi(ctx: Context, ip: String?) {
        if (ip == wifiIp) return
        wifiIp = ip
        val home = isHome(ctx)
        if (home != lastHome) {
            val wasHome = lastHome
            lastHome = home
            record(ctx, if (home) "home" else "away")
            if (wasHome == true && !home) WatchLeftBehind.onLeftKnownPlace(ctx)   // 剛離開已知地點 → 看錶有沒有帶
        } else record(ctx, "wifi")
    }

    private fun ipv4Of(lp: LinkProperties?): String? =
        lp?.linkAddresses?.map { it.address }?.firstOrNull { it is java.net.Inet4Address }?.hostAddress

    private fun currentWifiIp(cm: ConnectivityManager): String? =
        cm.allNetworks.firstOrNull { n ->
            val c = cm.getNetworkCapabilities(n) ?: return@firstOrNull false
            c.hasTransport(NetworkCapabilities.TRANSPORT_WIFI) && !c.hasTransport(NetworkCapabilities.TRANSPORT_VPN)
        }?.let { ipv4Of(cm.getLinkProperties(it)) }

    /** Wi-Fi 那條網路目前的 IPv4（出門前提醒用它判斷人在哪個已知地點）。 */
    fun currentIp(): String? = wifiIp

    /** 落在任何一組已知網段就算「在」。常待的地方不只一個時，逗號分開多寫幾組。 */
    fun isHome(ctx: Context): Boolean {
        val ip = wifiIp ?: return false
        return homePrefix(ctx).split(",").map { it.trim() }.filter { it.isNotEmpty() }.any { ip.startsWith(it) }
    }
    fun screenOn(ctx: Context): Boolean = runCatching { ctx.getSystemService(PowerManager::class.java).isInteractive }.getOrDefault(false)

    private fun batteryIntent(ctx: Context): Intent? =
        runCatching { ctx.registerReceiver(null, IntentFilter(Intent.ACTION_BATTERY_CHANGED)) }.getOrNull()
    fun battery(ctx: Context): Int {
        val i = batteryIntent(ctx) ?: return -1
        val level = i.getIntExtra(BatteryManager.EXTRA_LEVEL, -1); val scale = i.getIntExtra(BatteryManager.EXTRA_SCALE, 100)
        return if (level < 0 || scale <= 0) -1 else level * 100 / scale
    }
    fun charging(ctx: Context): Boolean = (batteryIntent(ctx)?.getIntExtra(BatteryManager.EXTRA_PLUGGED, 0) ?: 0) != 0

    /** 現況一包。GET /context/now 回這個；每一行紀錄也都帶著它（之後讀的人不用自己重建狀態）。 */
    fun snapshot(ctx: Context): JSONObject = JSONObject()
        .put("t", System.currentTimeMillis())
        .put("home", isHome(ctx))
        .put("wifi", wifiIp != null)
        .put("ip", wifiIp ?: JSONObject.NULL)
        .put("screen", screenOn(ctx))
        .put("battery", battery(ctx))
        .put("charging", charging(ctx))
        .put("activity", activity ?: JSONObject.NULL)
        .put("activity_on", activityRegistered)
        .put("spot", PhoneSpot.last.name.lowercase())                                       // 手機在哪
        .put("spot_age_s", if (PhoneSpot.lastAt == 0L) -1 else (System.currentTimeMillis() - PhoneSpot.lastAt) / 1000)
        .also { putUsage(ctx, it) }                                                         // 正在用哪個 App

    // ── ⑤ 正在用哪個 App、用了多久 ────────────────────────────────
    // 只記「哪個 App、幾分鐘」，不讀內容。這是特殊權限，要使用者本人在
    // 設定 → 應用程式 → 特殊存取權 → 使用情況資料存取 開給這支 App；沒開就只回 usage_access=false，其他照常。
    fun hasUsageAccess(ctx: Context): Boolean = runCatching {
        val ops = ctx.getSystemService(AppOpsManager::class.java)
        ops.unsafeCheckOpNoThrow(AppOpsManager.OPSTR_GET_USAGE_STATS, Process.myUid(), ctx.packageName) == AppOpsManager.MODE_ALLOWED
    }.getOrDefault(false)

    private fun appLabel(ctx: Context, pkg: String): String = runCatching {
        val pm = ctx.packageManager
        pm.getApplicationLabel(pm.getApplicationInfo(pkg, 0)).toString()
    }.getOrDefault(pkg)

    private const val USAGE_WINDOW_MS = 20 * 60_000L     // 「最近各看幾分鐘」的窗
    private const val USAGE_LOOKBACK_MS = 3 * 3600_000L  // 往回找「連續看多久」最多看 3 小時
    private const val SAME_RUN_GAP_MS = 90_000L          // 切走 90 秒內又回來，算同一段

    private fun putUsage(ctx: Context, out: JSONObject) {
        val ok = hasUsageAccess(ctx)
        out.put("usage_access", ok)
        if (!ok) return
        runCatching {
            val usm = ctx.getSystemService(UsageStatsManager::class.java)
            val now = System.currentTimeMillis()
            val ev = usm.queryEvents(now - USAGE_LOOKBACK_MS, now)
            val e = UsageEvents.Event()
            var cur: String? = null; var curStart = 0L
            var lastPkg: String? = null; var lastEnd = 0L
            var since = 0L
            val totals = HashMap<String, Long>()
            fun close(until: Long) {
                val p = cur ?: return
                val from = maxOf(curStart, now - USAGE_WINDOW_MS)
                if (until > from) totals[p] = (totals[p] ?: 0L) + (until - from)
                lastPkg = p; lastEnd = until; cur = null
            }
            while (ev.hasNextEvent()) {
                ev.getNextEvent(e)
                val pkg = e.packageName ?: continue
                when (e.eventType) {
                    UsageEvents.Event.ACTIVITY_RESUMED -> if (cur != pkg) {
                        close(e.timeStamp)
                        if (!(pkg == lastPkg && e.timeStamp - lastEnd < SAME_RUN_GAP_MS)) since = e.timeStamp
                        cur = pkg; curStart = e.timeStamp
                    }
                    UsageEvents.Event.ACTIVITY_PAUSED -> if (cur == pkg) close(e.timeStamp)
                    UsageEvents.Event.SCREEN_NON_INTERACTIVE, UsageEvents.Event.KEYGUARD_SHOWN -> close(e.timeStamp)
                }
            }
            val front = cur
            if (front != null && screenOn(ctx)) {
                out.put("app", front).put("app_label", appLabel(ctx, front)).put("app_min", (now - since) / 60_000)
            } else {
                out.put("app", JSONObject.NULL)
            }
            close(now)
            val arr = JSONArray()
            totals.entries.filter { it.value >= 30_000 }.sortedByDescending { it.value }.take(5).forEach {
                arr.put(JSONObject().put("p", it.key).put("n", appLabel(ctx, it.key)).put("s", it.value / 1000))
            }
            out.put("apps", arr)
        }.onFailure { Log.w(TAG, "讀 app 使用情況失敗", it) }
    }

    /** 看門狗每 15 分鐘叫一次：補一筆 tick，順便校正（廣播偶爾漏，狀態不一致就補一筆變化）。 */
    fun tick(ctx: Context) {
        if (!started) return
        val s = screenOn(ctx); val c = charging(ctx)
        if (lastScreen != null && s != lastScreen) record(ctx, if (s) "screen_on" else "screen_off", JSONObject().put("missed", true))
        if (lastCharging != null && c != lastCharging) record(ctx, if (c) "charge_on" else "charge_off", JSONObject().put("missed", true))
        runCatching { ctx.getSystemService(ConnectivityManager::class.java) }.getOrNull()?.let { onWifi(ctx, currentWifiIp(it)) }
        if (!activityRegistered) startActivity(ctx)   // 後來才給權限的話，15 分鐘內自動接上
        record(ctx, "tick")
        runCatching { PhoneSpot.onEvent(ctx, "tick") }
    }

    // ── ④ 活動辨識 ────────────────────────────────────────────
    fun hasActivityPermission(ctx: Context): Boolean =
        ctx.checkSelfPermission(android.Manifest.permission.ACTIVITY_RECOGNITION) == PackageManager.PERMISSION_GRANTED

    fun activityName(type: Int): String = when (type) {
        DetectedActivity.STILL -> "still"
        DetectedActivity.WALKING -> "walking"
        DetectedActivity.RUNNING -> "running"
        DetectedActivity.ON_FOOT -> "on_foot"
        DetectedActivity.IN_VEHICLE -> "in_vehicle"
        DetectedActivity.ON_BICYCLE -> "on_bicycle"
        else -> "unknown"
    }

    /** 向 Google Play 服務登記「轉換就叫我」。沒權限→不做、回 false。重複叫安全（同一個 PendingIntent 會覆蓋）。 */
    @Synchronized
    fun startActivity(ctx: Context): Boolean {
        if (activityRegistered) return true
        if (!hasActivityPermission(ctx)) return false
        val app = ctx.applicationContext
        return runCatching {
            val types = listOf(DetectedActivity.STILL, DetectedActivity.WALKING, DetectedActivity.RUNNING,
                               DetectedActivity.IN_VEHICLE, DetectedActivity.ON_BICYCLE)
            val transitions = types.flatMap { t ->
                listOf(ActivityTransition.ACTIVITY_TRANSITION_ENTER, ActivityTransition.ACTIVITY_TRANSITION_EXIT).map { tr ->
                    ActivityTransition.Builder().setActivityType(t).setActivityTransition(tr).build()
                }
            }
            val pi = PendingIntent.getBroadcast(
                app, 14, Intent(app, ActivityReceiver::class.java).setAction("com.example.watchbridge.ACTIVITY"),
                PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_MUTABLE,   // Play 服務要往裡面塞結果 → 必須 MUTABLE
            )
            ActivityRecognition.getClient(app)
                .requestActivityTransitionUpdates(ActivityTransitionRequest(transitions), pi)
                .addOnSuccessListener { Log.i(TAG, "活動辨識登記成功"); record(app, "activity_on") }
                .addOnFailureListener { Log.w(TAG, "活動辨識登記失敗", it); activityRegistered = false }
            activityRegistered = true
            true
        }.onFailure { Log.w(TAG, "活動辨識登記例外", it) }.getOrDefault(false)
    }

    /** ActivityReceiver 叫。只有狀態真的變了才寫一行。 */
    fun onActivity(ctx: Context, name: String, enter: Boolean) {
        val next: String? = if (enter) name else (if (activity == name) null else activity)
        if (next == activity) return
        activity = next
        record(ctx, "activity", JSONObject().put("state", next ?: JSONObject.NULL).put("transition", if (enter) "enter" else "exit").put("what", name))
        runCatching { PhoneSpot.onEvent(ctx, "activity") }
        if (enter && name == "walking" && lastHome == true) WatchLeftBehind.onWalkingAtHome(ctx)   // 在家開始走路 → 看錶的藍牙會不會斷
    }

    @Synchronized
    fun record(ctx: Context, kind: String, extra: JSONObject? = null) {
        runCatching {
            val snap = snapshot(ctx).put("kind", kind)
            extra?.keys()?.forEach { k -> snap.put(k, extra.get(k)) }
            lastScreen = snap.getBoolean("screen"); lastCharging = snap.getBoolean("charging")
            val day = SimpleDateFormat("yyyy-MM-dd", Locale.US).format(Date())
            val dir = File(ctx.filesDir, DIR).apply { mkdirs() }
            File(dir, "$day.jsonl").appendText(snap.toString() + "\n", Charsets.UTF_8)
        }.onFailure { Log.w(TAG, "情境寫檔失敗：$kind", it) }
    }

    fun dayFile(ctx: Context, day: String): File = File(File(ctx.filesDir, DIR), "$day.jsonl")
}
