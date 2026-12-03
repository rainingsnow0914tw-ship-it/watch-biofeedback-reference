package com.example.watchbridge

import android.app.Activity
import android.content.Context
import android.graphics.Color
import android.net.ConnectivityManager
import android.net.Network
import android.net.NetworkCapabilities
import android.net.NetworkRequest
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.util.Log
import android.view.Gravity
import android.widget.TextView


object WifiKeeper {
    private const val TAG = "WifiKeeper"
    private val h = Handler(Looper.getMainLooper())
    private var cb: ConnectivityManager.NetworkCallback? = null
    var until = 0L; private set
    val holding get() = cb != null
    var onWifi: ((Boolean) -> Unit)? = null

    fun hold(ctx: Context, minutes: Int) {
        val cm = ctx.applicationContext.getSystemService(ConnectivityManager::class.java)
        release(ctx)
        val c = object : ConnectivityManager.NetworkCallback() {
            override fun onAvailable(n: Network) { gotAt = System.currentTimeMillis(); Log.i(TAG, "Wi-Fi 到手"); h.post { onWifi?.invoke(true) } }
            override fun onLost(n: Network) { lostAt = System.currentTimeMillis(); Log.i(TAG, "Wi-Fi 掉了"); h.post { onWifi?.invoke(false) } }
        }
        val req = NetworkRequest.Builder()
            .addTransportType(NetworkCapabilities.TRANSPORT_WIFI)
            .addCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET)
            .build()
        runCatching { cm.requestNetwork(req, c) }.onFailure { Log.w(TAG, "requestNetwork 失敗：$it"); return }
        cb = c
        until = System.currentTimeMillis() + minutes * 60_000L
        h.removeCallbacksAndMessages(null)
        if (minutes > 0) h.postDelayed({ release(ctx) }, minutes * 60_000L) else until = Long.MAX_VALUE
        Log.i(TAG, if (minutes > 0) "保持 Wi-Fi $minutes 分鐘" else "保持 Wi-Fi：開著，直到再點一次")
    }

    /** 11-06 診斷用：保持Wi-Fi 最近一次真的拿到／掉了 Wi-Fi 的時間（0＝這次開機還沒有過）。 */
    @Volatile var gotAt = 0L
    @Volatile var lostAt = 0L

    
    fun pauseForBluetooth(ctx: Context, ms: Long) {
        if (!holding) return
        release(ctx)
        Log.i(TAG, "辨識要網路：暫時放掉 Wi-Fi 走藍牙，${ms / 1000} 秒後接回")
        h.postDelayed({ if (remembered(ctx) && !holding) hold(ctx, 0) }, ms)
    }

    // ── 11-05 code92 記住狀態（以前裝新版就被重設成關）──
    private const val PREFS = "keep_wifi"
    fun remembered(ctx: Context) = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).getBoolean("on", false)
    
    fun setOn(ctx: Context, on: Boolean) {
        ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit().putBoolean("on", on).apply()
        if (on) hold(ctx, 0) else release(ctx)
    }
    /** CollectorService.onCreate 呼叫：上次是開的就再開。 */
    fun restore(ctx: Context) { if (remembered(ctx) && !holding) { Log.i(TAG, "恢復上次的「保持Wi-Fi：開」"); hold(ctx, 0) } }

    fun release(ctx: Context) {
        val c = cb ?: return
        runCatching { ctx.applicationContext.getSystemService(ConnectivityManager::class.java).unregisterNetworkCallback(c) }
        cb = null; until = 0L
        Log.i(TAG, "放掉 Wi-Fi，回到省電")
    }
}


object AdbKeeper {
    private const val TAG = "AdbKeeper"
    private const val PREFS = "adb_keep"
    private const val KEY = "adb_wifi_enabled"

    fun wanted(ctx: Context) = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).getBoolean("on", true)
    fun setWanted(ctx: Context, on: Boolean) =
        ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit().putBoolean("on", on).apply()
    fun canWrite(ctx: Context) =
        ctx.checkSelfPermission(android.Manifest.permission.WRITE_SECURE_SETTINGS) ==
            android.content.pm.PackageManager.PERMISSION_GRANTED
    fun state(ctx: Context) = android.provider.Settings.Global.getInt(ctx.contentResolver, KEY, -1)
    var lastFix = 0L; private set
    var fixes = 0; private set

    
    // 充電時系統本來就讓 Wi-Fi 開著（WifiStuckPolicy 註解：Mediator ON_CHARGING），卡住是因為 Wi-Fi 一閃，系統就把無線偵錯關成 0，
    
    // 新網路一律不碰，不會在旅館跳允許提示。不 requestNetwork，所以拿起來沒有東西要放。adb_keep_off（wanted=false）照樣全部停掉。
    @Volatile var seenOnKey: String? = null; private set
    fun plugged(ctx: Context): Boolean = runCatching {
        val i = ctx.applicationContext.registerReceiver(null, android.content.IntentFilter(android.content.Intent.ACTION_BATTERY_CHANGED))
        (i?.getIntExtra(android.os.BatteryManager.EXTRA_PLUGGED, 0) ?: 0) != 0
    }.getOrDefault(false)
    /** 目前 Wi-Fi 的網段（IPv4 前三段，例如 192.168.0）；沒有 Wi-Fi 回 null。不需要定位權限。 */
    fun wifiKey(ctx: Context): String? = runCatching {
        val cm = ctx.getSystemService(ConnectivityManager::class.java)
        val n = cm.allNetworks.firstOrNull { cm.getNetworkCapabilities(it)?.hasTransport(NetworkCapabilities.TRANSPORT_WIFI) == true }
            ?: return@runCatching null
        val a = cm.getLinkProperties(n)?.linkAddresses?.firstOrNull { it.address is java.net.Inet4Address }?.address?.hostAddress
            ?: return@runCatching null
        a.substringBeforeLast('.')
    }.getOrNull()

    private fun wifiUp(ctx: Context): Boolean {
        val cm = ctx.getSystemService(ConnectivityManager::class.java)
        return cm.allNetworks.any { cm.getNetworkCapabilities(it)?.hasTransport(NetworkCapabilities.TRANSPORT_WIFI) == true }
    }

    /** 回一句：turned_on／already_on／not_wanted／keep_wifi_off／no_permission／no_wifi／failed:… */
    fun ensure(ctx: Context, manual: Boolean = false): String {
        if (!manual && !wanted(ctx)) return "not_wanted"
        val pl = plugged(ctx)
        val key = wifiKey(ctx)
        seenOnKey = ChargeAdbPolicy.nextSeen(pl, state(ctx), key, seenOnKey)
        if (!ChargeAdbPolicy.mayRestore(manual, WifiKeeper.holding, pl, key, seenOnKey)) return "keep_wifi_off"
        if (!canWrite(ctx)) return "no_permission"
        if (state(ctx) == 1) return "already_on"
        if (!wifiUp(ctx)) return "no_wifi"
        return runCatching {
            android.provider.Settings.Global.putInt(ctx.contentResolver, KEY, 1)
            lastFix = System.currentTimeMillis(); fixes++
            Log.i(TAG, "無線偵錯被關掉了 → 寫回 1（第 $fixes 次）")
            "turned_on"
        }.getOrElse { Log.w(TAG, "寫不回去：$it"); "failed: $it" }
    }
}

/**
 * 🔌 12-02 充電時只修復無線偵錯的判斷（純函式）。
 * nextSeen：插著電時，看到開著（state==1）就記住這個網段；拔掉就忘掉（下次充電重新看）。
 * mayRestore：手動或保持Wi-Fi 照舊；否則只有插著電、而且目前網段＝這次充電看過開著的網段才寫回。
 */
object ChargeAdbPolicy {
    fun nextSeen(plugged: Boolean, state: Int, key: String?, seen: String?): String? = when {
        !plugged -> null
        state == 1 && key != null -> key
        else -> seen
    }
    fun mayRestore(manual: Boolean, holding: Boolean, plugged: Boolean, key: String?, seen: String?): Boolean =
        manual || holding || (plugged && key != null && key == seen)
}

/** App 列表上的「📶 保持Wi-Fi」：開關。關著→點＝打開（一直開著）；開著→點＝關掉回省電。 */
class KeepWifiActivity : Activity() {
    private lateinit var msg: TextView

    override fun onCreate(saved: Bundle?) {
        super.onCreate(saved)
        msg = TextView(this).apply {
            text = "📶 正在叫醒 Wi-Fi…"
            textSize = 17f
            setTextColor(Color.parseColor("#C9B6F2"))
            gravity = Gravity.CENTER
            setPadding(30, 30, 30, 30)
            setBackgroundColor(Color.BLACK)
        }
        setContentView(msg)
        if (WifiKeeper.holding) {
            WifiKeeper.setOn(this, false)
            msg.text = "📶 保持 Wi-Fi：關\n\n回到省電了 🌙"
            msg.postDelayed({ finish() }, 2000)
            return
        }
        WifiKeeper.onWifi = { ok ->
            msg.text = if (ok) "📶 保持 Wi-Fi：開\n\n現在可以去開「無線偵錯」\n不用關手機藍牙\n\n用完再點一次就關掉"
                       else "Wi-Fi 還沒連上\n確認錶的 Wi-Fi 有連到網路"
        }
        WifiKeeper.setOn(this, true)
    }

    override fun onDestroy() { WifiKeeper.onWifi = null; super.onDestroy() }
}
