package com.example.watchbridge.phone

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.content.Context
import android.util.Log
import com.google.android.gms.tasks.Tasks
import com.google.android.gms.wearable.Wearable
import org.json.JSONObject
import java.io.File
import java.io.RandomAccessFile
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.concurrent.TimeUnit
import kotlin.concurrent.thread


object WatchLeftBehind {
    private const val TAG = "WatchBridgePhone"
    private const val CH = "watch_left_behind_v2"   
    private const val NOTIF_ID = 7788
    /** 離開已知 Wi-Fi 後先等多久再查（11-08：Wi-Fi 抖一下不能算出門）。 */
    private const val CONFIRM_MS = 120_000L

    /** 12-07 code55：兩條路（走路、離開 Wi-Fi）共用，30 分鐘內只響一次。 */
    @Volatile private var lastAlarmAt = 0L
    @Volatile private var walkWatching = false
    private const val WALK_WATCH_MS = 5 * 60_000L
    private const val WALK_POLL_MS = 15_000L
    private const val WALK_GONE_POLLS = 3          // 連續 3 次（約 30 秒）都沒連上才算斷

    
    fun onWalkingAtHome(ctx: Context) {
        if (walkWatching || System.currentTimeMillis() - lastAlarmAt < 30 * 60_000L) return
        walkWatching = true
        val app = ctx.applicationContext
        thread(isDaemon = true, name = "watch-left-behind-walk") {
            try {
                val end = System.currentTimeMillis() + WALK_WATCH_MS
                var gone = 0
                while (System.currentTimeMillis() < end) {
                    val c = runCatching { Tasks.await(Wearable.getNodeClient(app).connectedNodes, 3, TimeUnit.SECONDS).isNotEmpty() }.getOrDefault(false)
                    gone = if (c) 0 else gone + 1
                    if (gone >= WALK_GONE_POLLS) { decide(app, false, false, "走路"); return@thread }
                    Thread.sleep(WALK_POLL_MS)
                }
                Log.i(TAG, "出門沒帶錶（走路）：5 分鐘內藍牙都還在，安靜結束")
            } catch (e: Exception) {
                Log.w(TAG, "出門沒帶錶（走路）：檢查失敗", e)
            } finally { walkWatching = false }
        }
    }

    fun onLeftKnownPlace(ctx: Context) {
        val app = ctx.applicationContext
        thread(isDaemon = true, name = "watch-left-behind") {
            
            // 同一瞬間藍牙也剛好沒連上 → 鬧鐘響「錶沒帶出門」。所以先等 2 分鐘，還在外面才查。
            Thread.sleep(CONFIRM_MS)
            if (!PhoneContext.awayNow()) { Log.i(TAG, "出門沒帶錶：${CONFIRM_MS / 1000} 秒內回到已知 Wi-Fi，只是斷線，不提醒"); return@thread }
            runCatching { check(app) }.onFailure { Log.w(TAG, "出門沒帶錶：檢查失敗", it) }
        }
    }

    private fun check(ctx: Context) {
        // 藍牙問三次、隔 10 秒，三次都沒連上才算沒連（一次抖動不算）
        var connected = false
        for (i in 0 until 3) {
            connected = runCatching {
                Tasks.await(Wearable.getNodeClient(ctx).connectedNodes, 3, TimeUnit.SECONDS).isNotEmpty()
            }.getOrDefault(false)
            if (connected) break
            if (i < 2) Thread.sleep(10_000)
        }
        if (!PhoneContext.awayNow()) { Log.i(TAG, "出門沒帶錶：查的時候已經回到已知 Wi-Fi，不提醒"); return }
        decide(ctx, connected, true, "離開Wi-Fi")
    }

    private fun decide(ctx: Context, connected: Boolean, leftWifi: Boolean, via: String) {
        if (System.currentTimeMillis() - lastAlarmAt < 30 * 60_000L) { Log.i(TAG, "出門沒帶錶（$via）：30 分鐘內響過了"); return }
        val last = lastWatchRecord(ctx)
        val ageMin = last?.optLong("_age_ms")?.let { it / 60_000 } ?: -1L
        val charging = last?.optBoolean("charging") == true
        val offBody = last?.optString("on_body") == "off"
        Log.i(TAG, "出門沒帶錶檢查（$via）：藍牙連著=$connected 最後一筆 ${ageMin} 分前 charging=$charging off=$offBody")
        // 12-07：改成 LeftBehindPolicy（藍牙斷了還要看錶最後的樣子；戴著＝家人帶走手機，不響）
        val reason = LeftBehindPolicy.reason(connected, if (last == null) -1L else ageMin, charging, offBody, leftWifi)
        if (reason == null) {
            PhoneContext.record(ctx, "watch_left_quiet", JSONObject().put("via", via).put("bt", connected).put("age_min", ageMin))
            return
        }
        lastAlarmAt = System.currentTimeMillis()
        PhoneContext.record(ctx, "watch_left", JSONObject().put("reason", reason).put("bt", connected).put("via", via))
        notify(ctx, "⌚ 錶好像沒帶出門", "$reason。還來得及回去拿嗎？")
    }

    /** 今天（或昨天）手錶資料檔的最後一行，另附 _age_ms。只讀尾端 8 KB，不載整檔。 */
    /** 11-08 code26：DepartureReminder 也用（出門前看錶還在不在充電），所以從 private 改 internal。 */
    internal fun lastWatchRecord(ctx: Context): JSONObject? {
        val dir = File(ctx.filesDir, "手錶資料")
        val fmt = SimpleDateFormat("yyyy-MM-dd", Locale.US)
        val days = listOf(Date(), Date(System.currentTimeMillis() - 86_400_000L)).map { fmt.format(it) }
        for (d in days) {
            val f = File(dir, "$d.jsonl")
            if (!f.exists() || f.length() == 0L) continue
            val tail = runCatching {
                RandomAccessFile(f, "r").use { raf ->
                    val n = minOf(8192L, raf.length()); raf.seek(raf.length() - n)
                    val buf = ByteArray(n.toInt()); raf.readFully(buf); String(buf, Charsets.UTF_8)
                }
            }.getOrNull() ?: continue
            val line = tail.lines().lastOrNull { it.startsWith("{\"t\":\"") } ?: continue
            val o = runCatching { JSONObject(line) }.getOrNull() ?: continue
            val t = runCatching {
                SimpleDateFormat("yyyy-MM-dd'T'HH:mm:ss", Locale.US).parse(o.optString("t").take(19))?.time
            }.getOrNull() ?: continue
            o.put("_age_ms", System.currentTimeMillis() - t)
            return o
        }
        return null
    }

    private fun notify(ctx: Context, title: String, text: String) {
        val nm = ctx.getSystemService(NotificationManager::class.java)
        if (!nm.areNotificationsEnabled()) { Log.w(TAG, "出門沒帶錶：通知被關了，沒辦法提醒"); return }
        
        val alarmAttrs = android.media.AudioAttributes.Builder()
            .setUsage(android.media.AudioAttributes.USAGE_ALARM)
            .setContentType(android.media.AudioAttributes.CONTENT_TYPE_SONIFICATION).build()
        val alarmUri = android.media.RingtoneManager.getDefaultUri(android.media.RingtoneManager.TYPE_ALARM)
            ?: android.media.RingtoneManager.getDefaultUri(android.media.RingtoneManager.TYPE_NOTIFICATION)
        nm.createNotificationChannel(NotificationChannel(CH, "出門沒帶錶", NotificationManager.IMPORTANCE_HIGH)
            .apply {
                description = "離開家／診所時錶不在身邊（走鬧鐘音軌，靜音也會響）"
                setSound(alarmUri, alarmAttrs)
                enableVibration(true); vibrationPattern = longArrayOf(0, 400, 200, 400, 200, 600)
                setBypassDnd(false)
            })
        // 再自己響 6 秒：有些機型頻道聲音在靜音下仍被壓掉，鬧鐘音軌的 Ringtone 不會
        runCatching {
            val r = android.media.RingtoneManager.getRingtone(ctx, alarmUri)
            r.audioAttributes = alarmAttrs
            r.play()
            thread(isDaemon = true) { Thread.sleep(6_000); runCatching { r.stop() } }
        }.onFailure { Log.w(TAG, "出門沒帶錶：鬧鐘聲放不出來", it) }
        runCatching {
            val vm = ctx.getSystemService(android.os.VibratorManager::class.java)
            vm.defaultVibrator.vibrate(android.os.VibrationEffect.createWaveform(longArrayOf(0, 400, 200, 400, 200, 600), -1))
        }
        val n = Notification.Builder(ctx, CH)
            .setSmallIcon(android.R.drawable.ic_dialog_alert)
            .setContentTitle(title).setContentText(text)
            .setStyle(Notification.BigTextStyle().bigText(text))
            .setAutoCancel(true)
            .build()
        nm.notify(NOTIF_ID, n)
    }
}
