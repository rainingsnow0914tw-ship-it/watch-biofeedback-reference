package com.example.watchbridge

import android.content.Context
import android.hardware.Sensor
import android.hardware.SensorEvent
import android.hardware.SensorEventListener
import android.hardware.SensorManager
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import android.os.Handler
import android.os.HandlerThread
import android.os.SystemClock
import android.provider.Settings
import android.util.Log
import com.google.android.gms.tasks.Tasks
import com.google.android.gms.wearable.MessageEvent
import com.google.android.gms.wearable.Wearable
import com.google.android.gms.wearable.WearableListenerService
import org.json.JSONArray
import org.json.JSONObject
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit

/**
 * 🩺 遠端診斷：不靠 adb、不靠無線偵錯，也能問錶「你現在怎樣」。
 *
 * 電腦 → 手機 BridgeServer /watch_diag → MessageClient /diag → 這裡 → /diag_reply 回手機 → 手機把 JSON 交回電腦。
 * 走的是本來就通的藍牙資料層，不用一直去開無線偵錯。
 *
 * ⚠ 白名單，刻意很小：只讀（status、log）＋幾個可逆的小動作。沒有安裝、沒有刪除、沒有任意 shell ——
 *   這條路沒有 adb 那種配對碼，不能開大門。
 * hard_restart 是唯一比較重的：結束**這個 App 自己的行程**再用鬧鐘叫回來，效果等於「強制停止再打開」。
 *   只由人或電腦下，錶自己不會叫；行程起來不到 3 分鐘就拒絕，防腳本連發。
 *   ⚠ 「保持 Wi-Fi」是行程撐著的，會跟著斷，所以事後要經藍牙看 status，不要靠 Wi-Fi adb 驗。
 * ⚠ 名單有三份：這裡、手機的 RemoteCommandPolicy、電腦的 bridge/call_phone.py，要一起改。
 *   現在 hard_restart 和 voices 只有錶認得，手機和電腦還沒放行，所以從電腦叫不到。
 */
class DiagService : WearableListenerService() {
    override fun onMessageReceived(event: MessageEvent) {
        if (event.path != Diag.REQ_PATH) return
        // WearableListenerService 的回呼本來就在背景執行緒，可以 Tasks.await。
        val req = runCatching { JSONObject(String(event.data, Charsets.UTF_8)) }.getOrNull() ?: return
        val id = req.optString("id")
        val cmd = req.optString("cmd")
        val out = runCatching { Diag.run(applicationContext, cmd) }
            .getOrElse { JSONObject().put("ok", false).put("error", it.toString()) }
        out.put("id", id).put("cmd", cmd).put("t_watch", System.currentTimeMillis())
        Log.i(Diag.TAG, "診斷 $cmd → ok=${out.optBoolean("ok")}")
        runCatching {
            Tasks.await(Wearable.getMessageClient(applicationContext)
                .sendMessage(event.sourceNodeId, Diag.REPLY_PATH, out.toString().toByteArray(Charsets.UTF_8)))
        }.onFailure { Log.w(Diag.TAG, "診斷回覆送不出去", it) }
    }
}

object Diag {
    const val TAG = "WatchDiag"
    const val REQ_PATH = "/diag"
    const val REPLY_PATH = "/diag_reply"
    val COMMANDS = setOf("status", "log", "restart_collector", "wifi_on", "wifi_off", "adb_on", "adb_keep_on", "adb_keep_off", "send_now", "voices", "hard_restart", "call_start", "call_stop", "call_half", "call_full", "call_route_alarm", "call_route_comm")

    fun run(ctx: Context, cmd: String): JSONObject = when (cmd) {
        "status" -> status(ctx)
        "log" -> JSONObject().put("ok", true).put("lines", recentLog())
        "restart_collector" -> {
            val svc = CollectorService.live
            if (svc != null) JSONObject().put("ok", true).put("result", svc.kickSensors())
            else {
                // 服務不在：試著叫起來。背景啟動前景服務可能被系統擋，擋了就照實回報。
                val r = runCatching { CollectorService.start(ctx); "started" }.getOrElse { "start_blocked: $it" }
                JSONObject().put("ok", r == "started").put("result", r)
            }
        }
        "wifi_on" -> { WifiKeeper.setOn(ctx, true); JSONObject().put("ok", true).put("keep_wifi", true) }
        "wifi_off" -> { WifiKeeper.setOn(ctx, false); JSONObject().put("ok", true).put("keep_wifi", false) }
        // 無線偵錯只能「開」：這條路不能關它，也不能改別的設定
        "adb_on" -> AdbKeeper.ensure(ctx, manual = true).let {
            JSONObject().put("ok", it == "turned_on" || it == "already_on").put("result", it)
        }
        "adb_keep_on" -> { AdbKeeper.setWanted(ctx, true); JSONObject().put("ok", true).put("adb_keep", true).put("result", AdbKeeper.ensure(ctx)) }
        "voices" -> { Speaker.warmUp(ctx); Speaker.voicesJson().put("ok", true) }   // 列出手錶上的中文聲音
        // 立刻把未送的資料送一輪。可逆、沒有副作用：只是提早做鬧鐘本來 10 分鐘內就會做的事。
        "send_now" -> {
            val r = CollectorService.live?.sendNow() ?: "collector_not_running"
            JSONObject().put("ok", r == "sent").put("result", r)
        }
        // 錶上通話：電腦可以幫忙開／掛一通（測試用；錶會亮起通話畫面並震一下，不會偷偷開麥克風）、切換「輪流講」。
        "call_start" -> {
            val r = runCatching { ctx.startActivity(android.content.Intent(ctx, CallActivity::class.java).addFlags(android.content.Intent.FLAG_ACTIVITY_NEW_TASK)); "started" }.getOrElse { "blocked: $it" }
            JSONObject().put("ok", r == "started").put("result", r)
        }
        "call_stop" -> { CallService.stop(ctx); JSONObject().put("ok", true).put("state", CallService.state) }
        "call_half" -> { CallPrefs.setHalf(ctx, true); JSONObject().put("ok", true).put("half", true) }
        "call_route_alarm" -> { CallPrefs.setAlarm(ctx, true); JSONObject().put("ok", true).put("alarm", true) }
        "call_route_comm" -> { CallPrefs.setAlarm(ctx, false); JSONObject().put("ok", true).put("alarm", false) }
        "call_full" -> { CallPrefs.setHalf(ctx, false); JSONObject().put("ok", true).put("half", false) }
        "adb_keep_off" -> { AdbKeeper.setWanted(ctx, false); JSONObject().put("ok", true).put("adb_keep", false) }
        // 等於「強制停止再打開」（見 CollectorService.hardRestart）。回覆先送出，3 秒後才結束行程。
        "hard_restart" -> {
            val upMs = SystemClock.elapsedRealtime() - android.os.Process.getStartElapsedRealtime()
            val svc = CollectorService.live
            when {
                !HrRefreshPolicy.hardRestartAllowed(upMs) ->
                    JSONObject().put("ok", false).put("error", "too_soon").put("process_uptime_s", upMs / 1000)
                svc == null -> {
                    // 服務本來就不在：沒有東西要殺，跟 restart_collector 一樣試著叫起來
                    val r = runCatching { CollectorService.start(ctx); "started" }.getOrElse { "start_blocked: $it" }
                    JSONObject().put("ok", r == "started").put("result", r)
                }
                else -> JSONObject().put("ok", true).put("result", svc.hardRestart())
                    .put("back_in_s", CollectorService.HARD_RESTART_ALARM_MS / 1000)
                    .put("next", "1～2 分鐘後經藍牙問 status：process_uptime_s 變小、collector.running=true、hr_age_s 變新才算好；心率還是不來就在錶上點開 App 一次。" +
                        "保持Wi-Fi 跟著行程斷了：也要看 keep_wifi_holding=true、adb_wifi_enabled=1、wifi_ip 有值（不要靠 Wi-Fi adb 驗，會斷）")
            }
        }
        else -> JSONObject().put("ok", false).put("error", "unknown_cmd")
    }

    private fun status(ctx: Context): JSONObject {
        val pi = ctx.packageManager.getPackageInfo(ctx.packageName, 0)
        val j = JSONObject().put("ok", true)
            .put("version_code", pi.longVersionCode).put("version_name", pi.versionName)
            .put("uptime_min", SystemClock.elapsedRealtime() / 60_000)
            .put("update_last", Update.last(ctx))   // Bluetooth self-update: last step reached
            // uptime_min 是整支錶開機多久；hard_restart 之後要看的是「這個 App 的行程」有沒有重來
            .put("process_uptime_s", (SystemClock.elapsedRealtime() - android.os.Process.getStartElapsedRealtime()) / 1000)
            .put("call_last", CallPrefs.last(ctx)).put("call_state", CallService.state).put("call_half", CallPrefs.half(ctx))   // watch call: last step, state, half-duplex
        // Wi-Fi 與 adb：這兩個決定電腦能不能直接 adb 連進來。
        val cm = ctx.getSystemService(ConnectivityManager::class.java)
        var wifiIp: String? = null
        var wifiValidated: Boolean? = null
        runCatching {
            for (n in cm.allNetworks) {
                val caps = cm.getNetworkCapabilities(n) ?: continue
                if (!caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI)) continue
                wifiIp = cm.getLinkProperties(n)?.linkAddresses
                    ?.firstOrNull { it.address is java.net.Inet4Address }?.address?.hostAddress
                // 同一個網路，系統有沒有驗證過「真的連得到」。有位址 ≠ 連得到 ——
                //   實測錶戴著、Wi-Fi 打盹時：位址一直都在，但同一個網路上的電腦怎麼都敲不到它。
                //   ⚠ VALIDATED 是系統最後一次驗證的結果，Wi-Fi 打盹時不一定會掉成 false；false 一定有問題，true 不保證敲得到。
                wifiValidated = caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_VALIDATED)
            }
        }
        j.put("wifi_ip", wifiIp ?: JSONObject.NULL)   // 舊欄位照留：電腦端的 watch_connect.py 會讀它
            .put("wifi_validated", wifiValidated ?: JSONObject.NULL)
            .put("keep_wifi_holding", WifiKeeper.holding)
            .put("keep_wifi_remembered", WifiKeeper.remembered(ctx))
            .put("adb_charge_seen", AdbKeeper.seenOnKey ?: JSONObject.NULL)   // 這次充電看過無線偵錯開著的網段（充電時只在這裡修復）
            // 保持 Wi-Fi 開著卻 wifi_ip=null 時，要分得出「總開關關了」還是「連不到基地台」
            .put("wifi_radio_on", runCatching { ctx.getSystemService(android.net.wifi.WifiManager::class.java).isWifiEnabled }.getOrNull() ?: JSONObject.NULL)
            .put("keep_wifi_got_age_s", if (WifiKeeper.gotAt > 0) (System.currentTimeMillis() - WifiKeeper.gotAt) / 1000 else -1)
            .put("keep_wifi_lost_age_s", if (WifiKeeper.lostAt > 0) (System.currentTimeMillis() - WifiKeeper.lostAt) / 1000 else -1)
            .put("adb_keep_wanted", AdbKeeper.wanted(ctx))
            .put("adb_write_permission", AdbKeeper.canWrite(ctx))
            .put("adb_fixes", AdbKeeper.fixes)
            .put("adb_last_fix_age_s", if (AdbKeeper.lastFix > 0) (System.currentTimeMillis() - AdbKeeper.lastFix) / 1000 else -1)
            .put("adb_wifi_enabled", runCatching { Settings.Global.getString(ctx.contentResolver, "adb_wifi_enabled") }.getOrNull() ?: JSONObject.NULL)
        // 收集服務的佩戴融合判斷
        val svc = CollectorService.live
        j.put("collector", svc?.diagSnapshot() ?: JSONObject().put("running", false))
        // 系統 offbody 感測器自己怎麼說。它卡死過，所以要看 age_s 是不是停在很久以前
        j.put("offbody_sensor", offbodyNow(ctx))
        return j
    }

    /** 跟 Android 直接要一筆 LOW_LATENCY_OFFBODY_DETECT（on-change 感測器註冊時會先送目前狀態）。1＝在手上、0＝離開。 */
    private fun offbodyNow(ctx: Context): JSONObject {
        val sm = ctx.getSystemService(SensorManager::class.java)
        val s = sm.getDefaultSensor(Sensor.TYPE_LOW_LATENCY_OFFBODY_DETECT, true)
            ?: sm.getDefaultSensor(Sensor.TYPE_LOW_LATENCY_OFFBODY_DETECT)
            ?: return JSONObject().put("present", false)
        val latch = CountDownLatch(1)
        var value = Float.NaN
        var ts = 0L
        val l = object : SensorEventListener {
            override fun onSensorChanged(e: SensorEvent) { value = e.values[0]; ts = e.timestamp; latch.countDown() }
            override fun onAccuracyChanged(s: Sensor?, a: Int) {}
        }
        val ht = HandlerThread("diag-offbody").apply { start() }
        val reg = sm.registerListener(l, s, SensorManager.SENSOR_DELAY_NORMAL, Handler(ht.looper))
        val got = reg && latch.await(3, TimeUnit.SECONDS)
        sm.unregisterListener(l)
        ht.quitSafely()
        val j = JSONObject().put("present", true).put("name", s.name).put("registered", reg).put("got_event", got)
        if (got) {
            j.put("value", value.toDouble())
            j.put("state", if (value >= 0.5f) "on_body" else "off_body")
            // 事件時間戳是開機後的奈秒：算這筆狀態是幾秒前「最後一次變化」的
            j.put("age_s", (SystemClock.elapsedRealtimeNanos() - ts) / 1_000_000_000L)
        }
        return j
    }

    /** 這個 App 自己的最近 log（App 只讀得到自己的），挑我們的標籤，最多 40 行。 */
    private fun recentLog(): JSONArray {
        val arr = JSONArray()
        runCatching {
            val p = ProcessBuilder("logcat", "-d", "-t", "600", "-v", "time").redirectErrorStream(true).start()
            val lines = p.inputStream.bufferedReader().readLines()
            p.waitFor(3, TimeUnit.SECONDS)
            lines.filter { l -> TAGS.any { l.contains(it) } }.takeLast(40).forEach { arr.put(it.take(240)) }
        }.onFailure { arr.put("logcat 讀不到：$it") }
        return arr
    }

    private val TAGS = listOf("WatchBridge", "WifiKeeper", "WatchDiag", "SamsungSensors", "FallWatcher", "AbaoCall")
}
