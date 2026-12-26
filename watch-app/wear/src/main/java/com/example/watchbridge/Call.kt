package com.example.watchbridge

import android.Manifest
import android.app.Activity
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.content.pm.ServiceInfo
import android.graphics.Color
import android.media.AudioAttributes
import android.media.AudioDeviceInfo
import android.media.AudioFormat
import android.media.AudioManager
import android.media.AudioRecord
import android.media.AudioTrack
import android.media.MediaRecorder
import android.media.audiofx.AcousticEchoCanceler
import android.media.audiofx.NoiseSuppressor
import android.os.BatteryManager
import android.os.Bundle
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.os.PowerManager
import android.os.VibrationEffect
import android.os.Vibrator
import android.util.Log
import android.view.Gravity
import android.widget.FrameLayout
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.TextView
import com.google.android.gms.tasks.Tasks
import com.google.android.gms.wearable.ChannelClient
import com.google.android.gms.wearable.Wearable
import org.json.JSONObject
import java.io.DataInputStream
import java.io.OutputStream
import java.util.concurrent.TimeUnit
import kotlin.math.sqrt

/**
 * 📞 錶上的即時語音通話：錶當話筒，手機負責連線。
 * 手機那一半是 mobile 的 WatchCall.kt，整套怎麼接看 docs/watch-call.md。
 *
 * 錶只做三件事：① 錄音（16kHz，μ-law 壓一半）用藍牙 ChannelClient「/call」串流給手機；② 把手機送回來的聲音從喇叭播出來；
 *   ③ 手機說「停」（人插話了）就立刻把還沒播的丟掉。連 OpenAI、記憶、工具都在手機和電腦，錶不碰。
 *
 * 回音（錶同時是麥克風也是喇叭）：走「通話」這條音訊路（VOICE_COMMUNICATION＋MODE_IN_COMMUNICATION），讓系統的消回音器
 *   知道喇叭在放什麼。萬一某些情況消不乾淨，可以切「輪流講」模式（阿寶講話時麥克風靜音，想插話點一下臉）。
 *
 * 螢幕暗掉也不能停：錄音和播放放在前景服務（microphone 型）＋ wakelock，畫面只是遙控器。
 *
 * 關掉：不開「阿寶電話」就完全不會跑。要拔掉：刪這支＋manifest 的 CallActivity／CallService＋Diag 裡 call_ 開頭的指令。
 */
object CallCodec {
    private val table = ShortArray(256) { i ->
        val u = i.inv() and 0xFF
        val exp = (u shr 4) and 7
        val man = u and 0x0F
        var s = (((man shl 3) + 0x84) shl exp) - 0x84
        if (u and 0x80 != 0) s = -s
        s.toShort()
    }

    fun decode(b: Byte): Short = table[b.toInt() and 0xFF]

    fun encode(sample: Int): Byte {
        var s = sample
        val sign = if (s < 0) { s = -s; 0x80 } else 0
        if (s > 32635) s = 32635
        s += 0x84
        var exp = 7
        var mask = 0x4000
        while (s and mask == 0 && exp > 0) { exp--; mask = mask shr 1 }
        val man = (s shr (exp + 3)) and 0x0F
        return (sign or (exp shl 4) or man).inv().toByte()
    }
}

object CallPrefs {
    private const val FILE = "call"
    /** true＝輪流講（阿寶講話時麥克風靜音）。預設 false＝可以直接開口插話。 */
    fun half(ctx: Context): Boolean = ctx.getSharedPreferences(FILE, Context.MODE_PRIVATE).getBoolean("half", false)
    fun setHalf(ctx: Context, on: Boolean) = ctx.getSharedPreferences(FILE, Context.MODE_PRIVATE).edit().putBoolean("half", on).apply()
    /** true＝聲音改走「鬧鐘」那條路（跟阿寶平常唸卡片同一條，一定有聲音）；false＝走「通話」路（消回音最好）。備案開關，電腦可遠端切。 */
    fun alarm(ctx: Context): Boolean = ctx.getSharedPreferences(FILE, Context.MODE_PRIVATE).getBoolean("alarm", false)
    fun setAlarm(ctx: Context, on: Boolean) = ctx.getSharedPreferences(FILE, Context.MODE_PRIVATE).edit().putBoolean("alarm", on).apply()
    /** 通話畫面帶哪隻寵物：abao（預設）／daily／random／或固定某一隻的 id。見 Pets.choose。 */
    fun petMode(ctx: Context): String = ctx.getSharedPreferences(FILE, Context.MODE_PRIVATE).getString("pet", "abao") ?: "abao"
    fun setPetMode(ctx: Context, m: String) = ctx.getSharedPreferences(FILE, Context.MODE_PRIVATE).edit().putString("pet", m).apply()
    fun last(ctx: Context): String = ctx.getSharedPreferences(FILE, Context.MODE_PRIVATE).getString("last", "") ?: ""
    fun note(ctx: Context, s: String) { Log.i(CallService.TAG, s); ctx.getSharedPreferences(FILE, Context.MODE_PRIVATE).edit().putString("last", "${System.currentTimeMillis()} $s").apply() }
}

class CallService : Service() {
    companion object {
        const val TAG = "AbaoCall"
        const val PATH = "/call"
        const val RATE = 16000
        const val FRAME = 640             // 40ms
        const val ACTION_STOP = "stop"
        const val ACTION_INTERRUPT = "interrupt"

        @Volatile var live: CallService? = null
        @Volatile var state = "idle"      // idle／connecting／listening／speaking／ended
        @Volatile var caption = ""
        @Volatile var why = ""
        @Volatile var startedAt = 0L
        @Volatile var level = 0f          // 麥克風音量 0～1，畫面的聲波條用
        @Volatile var petHint = ""        // 這通要帶的寵物，由家裡那一端指定（手機開頭傳來；空的就一天輪一隻）
        @Volatile var demoLevel = false   // 預覽：沒有通話時給一個假的音量
        private val outLv = java.util.ArrayDeque<LongArray>()   // 阿寶聲音的音量：[幾點播到, 音量×1000]，畫面的嘴巴和光圈用
        fun pushOut(at: Long, lv: Float) = synchronized(outLv) { outLv.addLast(longArrayOf(at, (lv * 1000).toLong())); while (outLv.size > 200) outLv.removeFirst() }
        fun clearOut() = synchronized(outLv) { outLv.clear() }
        fun outLevel(now: Long): Float {
            if (demoLevel) { val t = android.os.SystemClock.uptimeMillis().toDouble()
                return Math.max(0.0, Math.sin(t / 90) * 0.5 + Math.sin(t / 37) * 0.3 + Math.sin(t / 211) * 0.4).toFloat().coerceAtMost(1f) }
            synchronized(outLv) {
                var v = 0f
                while (outLv.size > 1 && outLv.first[0] < now - 160) outLv.removeFirst()
                for (e in outLv) { if (e[0] > now + 20) break; if (e[0] >= now - 160) v = maxOf(v, e[1] / 1000f) }
                return v
            }
        }

        fun start(ctx: Context) { ctx.startForegroundService(Intent(ctx, CallService::class.java)) }
        fun stop(ctx: Context) { if (live != null) ctx.startService(Intent(ctx, CallService::class.java).setAction(ACTION_STOP)) }
        fun interrupt(ctx: Context) { if (live != null) ctx.startService(Intent(ctx, CallService::class.java).setAction(ACTION_INTERRUPT)) }
    }

    private var out: OutputStream? = null
    private var channel: ChannelClient.Channel? = null
    private var rec: AudioRecord? = null
    private var track: AudioTrack? = null
    private var aec: AcousticEchoCanceler? = null
    private var ns: NoiseSuppressor? = null
    private var wake: PowerManager.WakeLock? = null
    @Volatile private var closed = false
    @Volatile private var running = false
    private var oldMode = AudioManager.MODE_NORMAL
    private var oldVol = -1

    @Volatile private var playUntil = 0L
    @Volatile private var lastVoicedAt = 0L
    @Volatile private var waitingReply = false
    private var floor = 300.0
    private var rmsPlaySum = 0.0; private var rmsPlayN = 0
    private var rmsQuietSum = 0.0; private var rmsQuietN = 0
    private var curSum = 0L; private var curN = 0

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        when (intent?.action) {
            ACTION_STOP -> { hangup("聊完了 💜", tellPhone = true); return START_NOT_STICKY }
            ACTION_INTERRUPT -> { Thread { flushPlayback(); ctl(JSONObject().put("t", "interrupt")) }.start(); return START_NOT_STICKY }
        }
        if (running) return START_NOT_STICKY
        running = true; live = this; closed = false
        state = "connecting"; caption = ""; why = ""; startedAt = System.currentTimeMillis()
        val nm = getSystemService(NotificationManager::class.java)
        nm.createNotificationChannel(NotificationChannel("call", "阿寶電話", NotificationManager.IMPORTANCE_LOW))
        val n = Notification.Builder(this, "call").setContentTitle("跟阿寶講電話中").setSmallIcon(R.drawable.ic_talk).setOngoing(true)
            .setContentIntent(PendingIntent.getActivity(this, 0, Intent(this, CallActivity::class.java), PendingIntent.FLAG_IMMUTABLE)).build()
        try {
            if (android.os.Build.VERSION.SDK_INT >= 34) startForeground(7131, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE) else startForeground(7131, n)
        } catch (e: Throwable) {
            CallPrefs.note(this, "前景服務起不來：$e"); why = "麥克風開不起來（要先把畫面打開）"; state = "ended"; running = false; live = null; stopSelf(); return START_NOT_STICKY
        }
        wake = getSystemService(PowerManager::class.java).newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "abao:call").apply { acquire(25 * 60_000L) }
        Thread({ run() }, "call-main").start()
        return START_NOT_STICKY
    }

    private fun run() {
        try {
            val nodes = Tasks.await(Wearable.getNodeClient(this).connectedNodes, 8, TimeUnit.SECONDS)
            val node = nodes.firstOrNull { it.isNearby } ?: nodes.firstOrNull()
            if (node == null) { hangup("找不到手機（藍牙沒連上）", tellPhone = false); return }
            val cc = Wearable.getChannelClient(this)
            val ch = Tasks.await(cc.openChannel(node.id, PATH), 15, TimeUnit.SECONDS)
            channel = ch
            out = Tasks.await(cc.getOutputStream(ch), 10, TimeUnit.SECONDS)
            val inp = DataInputStream(Tasks.await(cc.getInputStream(ch), 10, TimeUnit.SECONDS))
            audioOn()
            Thread({ mic() }, "call-mic").start()
            Thread({ stats() }, "call-stat").start()
            val buf = ByteArray(65536)
            val pcm = ShortArray(65536)
            while (!closed) {
                val type = inp.readUnsignedByte()
                val len = inp.readUnsignedShort()
                inp.readFully(buf, 0, len)
                if (type == 1) {
                    val now = System.currentTimeMillis()
                    if (waitingReply && lastVoicedAt > 0 && now - lastVoicedAt < 15_000) ctl(JSONObject().put("t", "lat").put("ms", now - lastVoicedAt))
                    waitingReply = false
                    var sum = 0.0
                    for (i in 0 until len) { pcm[i] = CallCodec.decode(buf[i]); sum += pcm[i].toDouble() * pcm[i] }
                    track?.write(pcm, 0, len)
                    val startAt = maxOf(playUntil, now)
                    pushOut(startAt + 80, (sqrt(sum / maxOf(1, len)) / 3500).toFloat().coerceIn(0f, 1f))
                    playUntil = startAt + len * 1000L / RATE
                } else if (type == 2) {
                    val j = JSONObject(String(buf, 0, len, Charsets.UTF_8))
                    when (j.optString("t")) {
                        "state" -> state = j.optString("s", state)
                        "cap" -> caption = j.optString("text")
                        "pet" -> petHint = j.optString("id")
                        "flush" -> flushPlayback()
                        "end" -> { hangup(j.optString("why", "聊完了 💜"), tellPhone = false); return }
                    }
                }
            }
        } catch (e: Throwable) {
            if (!closed) { CallPrefs.note(this, "通話斷了：$e"); hangup("藍牙斷了 📵", tellPhone = false) }
        }
    }

    private fun audioOn() {
        val am = getSystemService(AudioManager::class.java)
        oldMode = am.mode
        val alarm = CallPrefs.alarm(this)
        if (!alarm) am.mode = AudioManager.MODE_IN_COMMUNICATION
        if (!alarm) runCatching {
            if (android.os.Build.VERSION.SDK_INT >= 31) {
                // 有接藍牙耳機就讓系統自己選；沒有就指定錶的喇叭（通話模式預設會想走聽筒，錶沒有聽筒）
                val bt = am.availableCommunicationDevices.firstOrNull { it.type == AudioDeviceInfo.TYPE_BLE_HEADSET || it.type == AudioDeviceInfo.TYPE_BLUETOOTH_SCO }
                val sp = am.availableCommunicationDevices.firstOrNull { it.type == AudioDeviceInfo.TYPE_BUILTIN_SPEAKER }
                (bt ?: sp)?.let { am.setCommunicationDevice(it) }
            } else @Suppress("DEPRECATION") { am.isSpeakerphoneOn = true }
        }
        // 通話音量是「每個輸出裝置各記一份」，而切到喇叭是非同步的。
        //   第一版一開始就設音量（那時還沒切到喇叭，設到別的裝置上）、掛斷又把舊值「還原」到喇叭上 → 喇叭的通話音量被壓到最小。
        //   現在：等真的切到喇叭才設；之後再補設兩次；掛斷不還原（這條音量只有阿寶電話在用）。
        if (!alarm) Thread({
            for (i in 0 until 3) {
                runCatching {
                    if (android.os.Build.VERSION.SDK_INT >= 31) {
                        var n = 0
                        while (n++ < 20 && am.communicationDevice?.type == AudioDeviceInfo.TYPE_BUILTIN_EARPIECE) Thread.sleep(50)
                    }
                    val max = am.getStreamMaxVolume(AudioManager.STREAM_VOICE_CALL)
                    val want = (max * VoicePrefs.get(this)).toInt().coerceIn((max * 0.6f).toInt().coerceAtLeast(1), max)
                    if (i == 0 || am.getStreamVolume(AudioManager.STREAM_VOICE_CALL) < want) am.setStreamVolume(AudioManager.STREAM_VOICE_CALL, want, 0)
                }
                Thread.sleep(700)
                if (closed) return@Thread
            }
            CallPrefs.note(this, "音量 ${audioInfo()}")
        }, "call-vol").start()
        val min = AudioRecord.getMinBufferSize(RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT)
        val r = AudioRecord(MediaRecorder.AudioSource.VOICE_COMMUNICATION, RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT, maxOf(min, FRAME * 2 * 4))
        rec = r
        runCatching { if (AcousticEchoCanceler.isAvailable()) aec = AcousticEchoCanceler.create(r.audioSessionId)?.apply { enabled = true } }
        runCatching { if (NoiseSuppressor.isAvailable()) ns = NoiseSuppressor.create(r.audioSessionId)?.apply { enabled = true } }
        track = AudioTrack.Builder()
            .setAudioAttributes(AudioAttributes.Builder().setUsage(if (alarm) AudioAttributes.USAGE_ALARM else AudioAttributes.USAGE_VOICE_COMMUNICATION).setContentType(AudioAttributes.CONTENT_TYPE_SPEECH).build())
            .setAudioFormat(AudioFormat.Builder().setSampleRate(RATE).setChannelMask(AudioFormat.CHANNEL_OUT_MONO).setEncoding(AudioFormat.ENCODING_PCM_16BIT).build())
            .setBufferSizeInBytes(RATE * 2 * 3)      // 3 秒：手機最多只早送半秒，寫進去永遠不會卡住
            .setTransferMode(AudioTrack.MODE_STREAM).build().apply { if (alarm) setVolume(VoicePrefs.get(this@CallService)); play() }
        r.startRecording()
        CallPrefs.note(this, "音訊開好了 aec=${aec?.enabled} ns=${ns?.enabled} half=${CallPrefs.half(this)} alarm=$alarm")
    }

    private fun mic() {
        val r = rec ?: return
        val pcm = ShortArray(FRAME)
        val mu = ByteArray(FRAME)
        val half = CallPrefs.half(this)
        try {
            while (!closed) {
                var got = 0
                while (got < FRAME && !closed) { val k = r.read(pcm, got, FRAME - got); if (k <= 0) return; got += k }
                var sum = 0.0
                for (s in pcm) sum += s.toDouble() * s
                val rms = sqrt(sum / FRAME)
                val now = System.currentTimeMillis()
                val playing = now < playUntil + 150
                level = (rms / 5000).toFloat().coerceIn(0f, 1f)
                if (playing) { rmsPlaySum += rms; rmsPlayN++ } else {
                    if (rms < floor * 2) { floor = floor * 0.95 + rms * 0.05; rmsQuietSum += rms; rmsQuietN++ }
                    if (rms > maxOf(500.0, floor * 3)) { lastVoicedAt = now; waitingReply = true }
                }
                if (half && playing) java.util.Arrays.fill(mu, 0xFF.toByte())      // 輪流講：阿寶講話時送靜音
                else for (i in 0 until FRAME) mu[i] = CallCodec.encode(pcm[i].toInt())
                frame(1, mu, FRAME)
            }
        } catch (e: Throwable) {
            if (!closed) { CallPrefs.note(this, "麥克風那條斷了：$e"); hangup("藍牙斷了 📵", tellPhone = false) }
        }
    }

    /** 每 15 秒跟手機報一次：電量、耗電流、播放斷續次數、回音量（量測用）。 */
    private fun stats() {
        val bm = getSystemService(BatteryManager::class.java)
        var tick = 0
        while (!closed) {
            runCatching { curSum += bm.getIntProperty(BatteryManager.BATTERY_PROPERTY_CURRENT_NOW); curN++ }
            if (tick % 15 == 0) ctl(JSONObject().put("t", "stat")
                .put("at", System.currentTimeMillis())
                .put("batt", bm.getIntProperty(BatteryManager.BATTERY_PROPERTY_CAPACITY))
                .put("uah", bm.getIntProperty(BatteryManager.BATTERY_PROPERTY_CHARGE_COUNTER))
                .put("cur_avg", if (curN > 0) curSum / curN else 0)
                .put("under", runCatching { track?.underrunCount ?: -1 }.getOrDefault(-1))
                .put("rms_play", if (rmsPlayN > 0) (rmsPlaySum / rmsPlayN).toInt() else -1)
                .put("rms_quiet", if (rmsQuietN > 0) (rmsQuietSum / rmsQuietN).toInt() else -1)
                .put("audio", audioInfo())
                .put("aec", aec?.enabled == true).put("ns", ns?.enabled == true).put("half", CallPrefs.half(this)))
            tick++
            Thread.sleep(1000)
        }
    }

    /** 診斷用：通話音量、模式、聲音實際從哪個裝置出去、播了多少。 */
    private fun audioInfo(): String = runCatching {
        val am = getSystemService(AudioManager::class.java)
        val dev = if (android.os.Build.VERSION.SDK_INT >= 31) am.communicationDevice?.type else -1
        val routed = runCatching { track?.routedDevice?.type }.getOrNull()
        "vol=${am.getStreamVolume(AudioManager.STREAM_VOICE_CALL)}/${am.getStreamMaxVolume(AudioManager.STREAM_VOICE_CALL)} mode=${am.mode} dev=$dev routed=$routed head=${track?.playbackHeadPosition} ringer=${am.ringerMode}"
    }.getOrDefault("?")

    private fun flushPlayback() {
        runCatching { track?.let { it.pause(); it.flush(); it.play() } }
        playUntil = System.currentTimeMillis()
        clearOut()
    }

    private fun ctl(j: JSONObject) { runCatching { val d = j.toString().toByteArray(Charsets.UTF_8); frame(2, d, d.size) } }

    @Synchronized
    private fun frame(type: Int, d: ByteArray, n: Int) {
        val o = out ?: return
        o.write(byteArrayOf(type.toByte(), (n shr 8).toByte(), n.toByte()))
        o.write(d, 0, n)
        o.flush()
    }

    private fun hangup(reason: String, tellPhone: Boolean) {
        synchronized(this) { if (closed) return; closed = true }
        why = reason; state = "ended"
        CallPrefs.note(this, "掛斷：$reason（${(System.currentTimeMillis() - startedAt) / 1000} 秒）")
        Thread {
            if (tellPhone) runCatching { val d = JSONObject().put("t", "hangup").toString().toByteArray(Charsets.UTF_8); frame(2, d, d.size) }
            runCatching { rec?.stop() }; runCatching { rec?.release() }
            runCatching { aec?.release() }; runCatching { ns?.release() }
            runCatching { track?.pause(); track?.flush(); track?.release() }
            val am = getSystemService(AudioManager::class.java)
            runCatching { if (android.os.Build.VERSION.SDK_INT >= 31) am.clearCommunicationDevice() }
            runCatching { am.mode = oldMode }
            Thread.sleep(300)
            runCatching { out?.close() }
            runCatching { channel?.let { Wearable.getChannelClient(this).close(it) } }
            runCatching { wake?.release() }
            runCatching { getSystemService(Vibrator::class.java).vibrate(VibrationEffect.createOneShot(120, VibrationEffect.DEFAULT_AMPLITUDE)) }
            running = false; live = null
            stopForeground(STOP_FOREGROUND_REMOVE); stopSelf()
        }.start()
    }

    override fun onDestroy() { if (!closed) hangup("通話被系統關掉了", tellPhone = true); super.onDestroy() }
}

/** 一隻寵物＝assets/pets/ 底下一個 json。格式看 cat.json（那隻是我們自己畫的，可以公開）。 */
class Pet(val id: String, val cols: Int, val rows: Int, val widthPct: Double, val palette: Map<Char, Int>, val frames: Map<String, Array<String>>,
          val listenBubble: String, val thinkIntro: List<Pair<String, Long>>, val thinkLoop: List<Pair<String, Long>>, val thinkBubble: String,
          val toy: String = "", val speed: Double = 1.0, val headLeft: Boolean = false)

object Pets {
    private const val DIR = "pets"
    fun ids(ctx: Context): List<String> = runCatching { ctx.assets.list(DIR)!!.filter { it.endsWith(".json") }.map { it.removeSuffix(".json") }.sorted() }.getOrDefault(emptyList())

    /** 帶哪一隻。模式（CallPrefs.petMode）：abao＝讓家裡那一端選（預設；通行證附 pet，沒給就一天輪一隻）、
     *  daily＝一天輪一隻、random＝每通隨機、其他字＝固定那一隻的 id。 */
    fun choose(ctx: Context): String {
        val all = ids(ctx); if (all.isEmpty()) return ""
        val daily = all[((java.time.LocalDate.now().toEpochDay() + 1) % all.size).toInt()]   // 照錶自己的日期輪，同一天都是同一隻
        return when (val m = CallPrefs.petMode(ctx)) {
            "abao" -> CallService.petHint.takeIf { it in all } ?: daily
            "daily" -> daily
            "random" -> all.random()
            else -> m.takeIf { it in all } ?: daily
        }
    }

    fun load(ctx: Context, id: String): Pet = runCatching {
        val j = JSONObject(ctx.assets.open("$DIR/$id.json").bufferedReader().readText())
        val pal = HashMap<Char, Int>(); j.getJSONObject("palette").let { o -> o.keys().forEach { k -> pal[k[0]] = Color.parseColor(o.getString(k)) } }
        val fr = HashMap<String, Array<String>>(); j.getJSONObject("frames").let { o -> o.keys().forEach { k -> val a = o.getJSONArray(k); fr[k] = Array(a.length()) { a.getString(it) } } }
        fun seq(a: org.json.JSONArray?): List<Pair<String, Long>> = if (a == null) emptyList() else (0 until a.length()).map { a.getJSONArray(it).let { e -> e.getString(0) to e.getLong(1) } }
        val th = j.optJSONObject("think")
        Pet(id, j.getInt("cols"), j.getInt("rows"), j.optDouble("width_pct", 30.0), pal, fr, j.optString("listen_bubble", "♪"),
            seq(th?.optJSONArray("intro")), seq(th?.optJSONArray("loop")), th?.optString("bubble").orEmpty(),
            toy = j.optString("toy"), speed = j.optDouble("speed", 1.0), headLeft = j.optBoolean("head_left", false))
    }.getOrElse { Log.w(CallService.TAG, "寵物檔讀不到（$id）：$it"); Pet("", 1, 1, 1.0, emptyMap(), emptyMap(), "", emptyList(), emptyList(), "") }
}

/**
 * 通話畫面：阿寶的頭，加一隻滿錶面亂走的寵物。
 *   · 阿寶的頭佔錶面 66%（圓心在 44% 高），沒有狀態字，用動作分三種：
 *     說話＝嘴巴開合＋跟著自己的音量跳＋紫色光圈往外擴；在聽＝青色聲波條繞一圈、跟著麥克風的音量跳、頭微歪；在想＝三顆金點繞圈、左右晃。
 *   · 寵物不擋臉、不擋掛斷；哪一隻、長怎樣都在 assets/pets/ 的檔裡。
 *   · 字幕、掛斷、音量 －＋ 在 CallActivity。畫面關掉通話不會斷。
 */
class CallStage(ctx: Context) : android.view.View(ctx) {
    private fun bmp(name: String): android.graphics.Bitmap? =
        resources.getIdentifier(name, "drawable", context.packageName).takeIf { it != 0 }?.let { android.graphics.BitmapFactory.decodeResource(resources, it) }
    private val talk0 = bmp("call_talk0"); private val talk1 = bmp("call_talk1"); private val talkB = bmp("call_talk_blink")
    private val lis0 = bmp("call_listen0"); private val lisB = bmp("call_listen_blink")
    private val thk0 = bmp("call_think0"); private val thkB = bmp("call_think_blink")
    private val p = android.graphics.Paint(android.graphics.Paint.ANTI_ALIAS_FLAG or android.graphics.Paint.FILTER_BITMAP_FLAG)
    private val clip = android.graphics.Path()
    private val rect = android.graphics.RectF()
    private var state = "think"; private var prev = ""
    private var v = 0f
    private var mouth: android.graphics.Bitmap? = null; private var mouthAt = 0L
    var onFace: (() -> Unit)? = null

    // 🐾 寵物：外觀全部讀 assets/pets/<id>.json（像素格、調色盤、大小、「在想」時做什麼），這裡只管怎麼走。
    //   外觀和程式分開：加新寵物＝丟一個檔進去。
    private val pet = Pets.load(ctx, Pets.choose(ctx))
    private val petBmps = HashMap<String, android.graphics.Bitmap>()
    private var pad = 0f
    private val petW get() = pet.widthPct
    private val petH get() = pet.widthPct * pet.rows / pet.cols
    private var px = 9.0; private var py = 29.0; private var tx = 30.0; private var ty = 20.0
    private var face = 1; private var pause = 0.0; private var lastT = 0L; private var legSpeed = 1.0
    private var thinkT0 = 0L; private var thinkStart = 0L; private var typeSide = 0

    // 🎾🐟 寵物的玩具（寵物檔的 "toy"）：ball＝追球（跑得快、一蹦一蹦，碰到就踢走）；fish＝慢慢走去叼小魚、叼著晃、坐下吃掉，過一陣子再出現一條。
    private val toyBmps = HashMap<String, android.graphics.Bitmap>()
    private var toyPad = 0f
    private val toyW = mapOf("ball" to 7.0, "fish" to 11.0)                 // 寬，佔錶面的百分比
    private val toyGrid = mapOf(
        "ball" to arrayOf(".YYY.", "YLYYY", "YYLYY", "YYYLY", ".YYY."),
        "fish" to arrayOf("...SSSS...T", "..FFFFFF.TT", ".FEFFFFFFTT", "..FFFFFF.TT", "...SSSS...T"))
    private val toyPal = mapOf('Y' to 0xFFD7EA4E.toInt(), 'L' to 0xFFF7FBE0.toInt(), 'F' to 0xFFE4EEF7.toInt(), 'S' to 0xFF9FB8CF.toInt(), 'E' to 0xFF111111.toInt(), 'T' to 0xFFFF9A3C.toInt())
    private var bx = 40.0; private var by = 12.0; private var btx = 40.0; private var bty = 12.0
    private var toyKind = ""; private var eatUntil = 0L; private var eatLen = 4000L; private var carryUntil = 0L; private var fishBack = 0L; private var fishOn = true
    // 這一格玩具要怎麼畫（toyStep 算、drawPet 畫）
    private var tShow = false; private var tLeft = 0.0; private var tBottom = 0.0; private var tRot = 0f; private var tFlip = 1f; private var tScale = 1f; private var tDy = 0f

    private fun buildToys(w: Float) {
        toyBmps.clear()
        for ((k, g) in toyGrid) {
            val cell = w * (toyW[k]!!.toFloat() / 100f) / g[0].length
            toyPad = cell * 2.2f
            val b = android.graphics.Bitmap.createBitmap((cell * g[0].length + toyPad * 2).toInt(), (cell * g.size + toyPad * 2).toInt(), android.graphics.Bitmap.Config.ARGB_8888)
            val c = android.graphics.Canvas(b); val q = android.graphics.Paint()
            fun cells(tint: Int?) { for (y in g.indices) for (x in g[y].indices) { val cc = toyPal[g[y][x]] ?: continue; q.color = tint ?: cc
                c.drawRect(toyPad + x * cell, toyPad + y * cell, toyPad + (x + 1) * cell + 0.6f, toyPad + (y + 1) * cell + 0.6f, q) } }
            q.maskFilter = android.graphics.BlurMaskFilter(cell * 1.4f, android.graphics.BlurMaskFilter.Blur.NORMAL); cells(0x99FFFFFF.toInt())
            q.maskFilter = null; cells(null)
            toyBmps[k] = b
        }
    }

    private fun pickToy() { for (i in 0 until 300) { val x = 4 + Math.random() * 80; val y = Math.random() * 70
        val ok = if (pet.toy == "fish") (inside(x - 29, y - 1) || inside(x + 10, y - 1)) else (inside(x - 6, y) && clearPath(x - 6, y))
        if (ok && Math.hypot(x - px, y - py) > 16) { btx = x; bty = y; return } } }
    /** 直直走向目標（不會隨機停）。回還差多遠。 */
    private fun walkTo(dt: Double, speed: Double): Double {
        val dx = tx - px; val dy = ty - py; val d = Math.hypot(dx, dy)
        if (d < 0.6) return d
        val st = minOf(d, speed * dt); px += dx / d * st; py += dy / d * st
        if (Math.abs(dx) > 0.3) face = if (dx > 0) 1 else -1
        return d
    }
    private class Look(var key: String = "stand", var extraY: Double = 0.0, var bub: String = "", var bubA: Float = 0f, var bubUp: Double = 15.0)
    /** 說話／聽的時候：有玩具的寵物在玩玩具。 */
    private fun toyStep(t: Long, td: Double, dt: Double, vv: Float): Look {
        val k = pet.toy; val o = Look()
        if (toyKind != k) { toyKind = k; pickToy(); bx = btx; by = bty; fishOn = true; eatUntil = 0; carryUntil = 0 }
        tRot = 0f; tFlip = 1f; tScale = 1f; tDy = 0f
        if (k == "ball") {          // 球滾過去、衝過去，碰到就再踢走
            bx += (btx - bx) * minOf(1.0, dt * 4); by += (bty - by) * minOf(1.0, dt * 4)
            tShow = true; tLeft = bx; tBottom = by + Math.abs(Math.sin(td / 120)) * 2; tRot = ((td / 2) % 360).toFloat()
            tx = bx - 6; ty = by
            val d = walkTo(dt, 40 * pet.speed * (0.8 + vv * 0.4))
            if (d < 1.2 && Math.hypot(btx - bx, bty - by) < 1) pickToy()
            o.key = if ((t / 70) % 2 == 1L) "stand" else "step"; o.extraY = Math.abs(Math.sin(td / 90)) * 3
            return o
        }
        // 小魚：魚在嘴邊的位置。頭畫在圖的左邊；畫面上頭朝右＝face 1（翻過來）、朝左＝face -1
        fun atMouth(scale: Float) { val headR = face == 1; val mx = if (headR) px + 20.6 else px + 9.4
            tLeft = if (headR) mx - 1 else mx - 10; tBottom = py + 3.5; tFlip = if (headR) 1f else -1f; tScale = scale; tShow = true }
        if (eatUntil > t) {         // 坐下來吃：魚在嘴邊越吃越小
            o.key = if ((t / 300) % 2 == 1L) "wash1" else "sit"; atMouth(maxOf(0.2f, (eatUntil - t).toFloat() / eatLen))
            o.bub = "😋"; o.bubA = 0.9f; return o
        }
        if (eatUntil != 0L && eatUntil <= t) { eatUntil = 0; fishOn = false; fishBack = t + 5000 + (Math.random() * 5000).toLong() }
        if (carryUntil > t) {       // 叼著魚到處晃，有點得意
            if (walkTo(dt, 11 * pet.speed * 1.4) < 1) pick()
            o.key = if ((t / 200) % 2 == 1L) "stand" else "step"; o.extraY = Math.abs(Math.sin(td / 200)) * 1.5; atMouth(1f)
            o.bub = "🎵"; o.bubA = 0.7f
            if (carryUntil - t < 60) { eatLen = 3500 + (Math.random() * 2000).toLong(); eatUntil = t + eatLen }
            return o
        }
        if (!fishOn && t > fishBack) { pickToy(); bx = btx; by = bty; fishOn = true }
        tShow = fishOn; tLeft = bx; tBottom = by; tDy = (Math.sin(td / 400) * 0.06).toFloat()        // 魚輕輕上下晃，比較顯眼
        if (pause > 0) { pause -= dt; o.key = if (t % 3000 < 180) "blink" else "sit"; return o }    // 發呆
        if (fishOn) { val okL = inside(bx - 29, by - 1); val okR = inside(bx + 10, by - 1)
            var useL = px + 15 < bx; if (useL && !okL) useL = false; if (!useL && !okR) useL = true
            tx = if (useL) bx - 29 else bx + 10; ty = by - 1 }
        else if (Math.hypot(tx - px, ty - py) < 1) pick()
        val d = walkTo(dt, 7 * pet.speed)
        if (fishOn && d < 1.2) { face = if (tx < bx) 1 else -1; carryUntil = t + 3500 + (Math.random() * 2500).toLong(); pick(); return o }   // 叼起來
        if (!fishOn && Math.random() < dt * 0.5) pause = 1.5 + Math.random() * 3      // 懶：常常停下來發呆
        o.key = if ((t / 260) % 2 == 1L) "stand" else "step"
        return o
    }

    private fun buildPet(w: Float) {
        buildToys(w)
        petBmps.clear()
        val cell = w * (pet.widthPct.toFloat() / 100f) / pet.cols
        pad = cell * 2.2f
        for ((k, g) in pet.frames) {
            val b = android.graphics.Bitmap.createBitmap((cell * pet.cols + pad * 2).toInt(), (cell * pet.rows + pad * 2).toInt(), android.graphics.Bitmap.Config.ARGB_8888)
            val c = android.graphics.Canvas(b)
            val q = android.graphics.Paint()
            fun cells(paint: android.graphics.Paint, tint: Int?) {
                for (y in g.indices) for (x in g[y].indices) { val cc = pet.palette[g[y][x]] ?: continue
                    paint.color = tint ?: cc
                    c.drawRect(pad + x * cell, pad + y * cell, pad + (x + 1) * cell + 0.6f, pad + (y + 1) * cell + 0.6f, paint) }
            }
            q.maskFilter = android.graphics.BlurMaskFilter(cell * 1.6f, android.graphics.BlurMaskFilter.Blur.NORMAL); cells(q, 0x99FFFFFF.toInt())   // 白色光暈（黑底上才看得到）
            q.maskFilter = android.graphics.BlurMaskFilter(cell * 0.6f, android.graphics.BlurMaskFilter.Blur.NORMAL); cells(q, 0xFFFFFFFF.toInt())
            q.maskFilter = null; cells(q, null)
            petBmps[k] = b
        }
    }

    override fun onSizeChanged(w: Int, h: Int, ow: Int, oh: Int) { buildPet(minOf(w, h).toFloat()) }

    // 整隻（四個角）都在錶面圓圈裡、不蓋到阿寶的臉（x 37～63%、從上往下 19～50%）、不正擋掛斷鈕
    private fun inside(x: Double, y: Double): Boolean {
        val l = x; val r = x + petW; val b = 100 - y; val t = b - petH
        for ((a, c) in listOf(l + 2 to t, r - 2 to t, l + 2 to b, r - 2 to b)) if (Math.hypot(a - 50, c - 50) > 49.5) return false
        if (r > 42 && l < 58 && b > 88) return false
        return !(r > 37 && l < 63 && b > 19 && t < 50)
    }
    private fun clearPath(x: Double, y: Double): Boolean { for (k in 1..40) if (!inside(px + (x - px) * k / 40, py + (y - py) * k / 40)) return false; return true }
    private fun pick() { for (i in 0 until 300) { val x = Math.random() * 70; val y = Math.random() * 90
        if (inside(x, y) && Math.hypot(x - px, y - py) > 18 && clearPath(x, y)) { tx = x; ty = y
            legSpeed = if (Math.random() < 0.2) 1.8 else 0.4 + Math.random() * 1.1      // 每段路的速度隨機
            return } } }
    private fun walk(dt: Double, speed: Double): Boolean {
        val dx = tx - px; val dy = ty - py; val dist = Math.hypot(dx, dy)
        if (dist < 1.2) { pick(); return false }
        if (Math.random() < dt * 0.3) { pause = 0.3 + Math.random() * 1.2; return true }   // 隨機停頓
        val st = minOf(dist, speed * legSpeed * dt); px += dx / dist * st; py += dy / dist * st
        if (Math.abs(dx) > 0.3) face = if (dx > 0) 1 else -1
        return true
    }

    override fun onTouchEvent(e: android.view.MotionEvent): Boolean {
        if (e.action == android.view.MotionEvent.ACTION_UP) {
            val w = minOf(width, height).toFloat()
            if (Math.hypot((e.x - w * 0.5f).toDouble(), (e.y - w * 0.44f).toDouble()) < w * 0.33f) onFace?.invoke()
        }
        return true
    }

    override fun onDraw(c: android.graphics.Canvas) {
        val w = minOf(width, height).toFloat(); if (w <= 0) return
        val f = w / 352f                       // 預覽的錶面是 352px，裡面寫死的像素都乘這個
        val t = android.os.SystemClock.uptimeMillis()
        val td = t.toDouble()
        state = when (CallService.state) { "speaking" -> "talk"; "listening" -> "listen"; "ended" -> "listen"; else -> "think" }
        val target = when (state) { "talk" -> CallService.outLevel(System.currentTimeMillis()); "listen" -> if (CallService.demoLevel) CallService.outLevel(0) else (CallService.level * 2f).coerceAtMost(1f); else -> 0f }
        v += (target - v) * (if (target > v) 0.5f else 0.18f)
        val cx = w * 0.5f; val cy = w * 0.44f; val r = w * 0.33f

        // 光暈
        fun glow(color: Int, alpha: Float, blur: Float, spread: Float) {
            val rr = r + (spread + blur) * f
            p.reset(); p.isAntiAlias = true
            val a = (alpha * 255).toInt().coerceIn(0, 255)
            p.shader = android.graphics.RadialGradient(cx, cy, rr, intArrayOf((a shl 24) or color, (a shl 24) or color, color),
                floatArrayOf(0f, ((r + spread * f) / rr).coerceAtMost(0.99f), 1f), android.graphics.Shader.TileMode.CLAMP)
            c.drawCircle(cx, cy, rr, p); p.shader = null
        }
        var scale = 1f; var dy = 0f; var rot = 0f
        var img: android.graphics.Bitmap? = null
        when (state) {
            "talk" -> {
                glow(0xC59BFF, 0.35f + v * 0.4f, 30 + v * 70, 10 + v * 40)
                p.reset(); p.isAntiAlias = true; p.style = android.graphics.Paint.Style.STROKE; p.strokeWidth = 4 * f; p.color = 0xFFC59BFF.toInt()
                for (i in 0 until 3) { val ph = ((td / 1100.0) + i / 3.0) % 1.0
                    p.alpha = ((1 - ph) * (0.3 + v * 0.7) * 255).toInt().coerceIn(0, 255)
                    c.drawCircle(cx, cy, (r * (1 + ph * 0.55)).toFloat(), p) }
                if (t - mouthAt > 130) { mouthAt = t; mouth = if (v > 0.22f) (if (Math.random() < 0.5) talk0 else talk1) else if (t % 4200 < 160) talkB else talk1 }
                img = mouth ?: talk1
                scale = 1 + v * 0.09f; dy = -v * 10 * f; rot = (Math.sin(td / 300) * 3).toFloat()
            }
            "listen" -> {
                glow(0x9FE3D1, 0.35f, 40f, 18f)
                p.reset(); p.isAntiAlias = true; p.color = 0xFF9FE3D1.toInt(); p.alpha = ((0.5f + v * 0.5f) * 255).toInt()
                for (i in 0 until 28) {
                    val h = (8 + Math.max(0.0, Math.sin(td / 110 + i * 0.9) * 0.6 + Math.sin(td / 53 + i * 2.1) * 0.4) * v * 48).toFloat() * f
                    c.save(); c.rotate(i * 360f / 28f, cx, cy)
                    rect.set(cx - 3 * f, cy + r, cx + 3 * f, cy + r + h); c.drawRoundRect(rect, 3 * f, 3 * f, p); c.restore()
                }
                img = if (t % 3600 < 170) lisB else lis0
                scale = (1 + Math.sin(td / 500) * 0.02).toFloat(); rot = (-4 + Math.sin(td / 700) * 2).toFloat()
            }
            else -> {
                glow(0xF1D98A, 0.32f, (36 + Math.sin(td / 400) * 14).toFloat(), 16f)
                img = if (t % 3100 < 170) thkB else thk0
                rot = (Math.sin(td / 600) * 6).toFloat()
            }
        }
        // 頭像（圓形）
        c.save(); c.translate(0f, dy); c.rotate(rot, cx, cy); c.scale(scale, scale, cx, cy)
        clip.reset(); clip.addCircle(cx, cy, r, android.graphics.Path.Direction.CW); c.clipPath(clip)
        p.reset(); p.isAntiAlias = true
        p.shader = android.graphics.RadialGradient(cx, cy - r * 0.2f, r * 1.2f, 0xFF4B2F7A.toInt(), 0xFF1B1030.toInt(), android.graphics.Shader.TileMode.CLAMP)
        c.drawCircle(cx, cy, r, p); p.shader = null; p.isFilterBitmap = true
        img?.let { rect.set(cx - r, cy - r, cx + r, cy + r); c.drawBitmap(it, null, rect, p) }
        c.restore()
        if (state == "think") {     // 三顆金點繞圈
            p.reset(); p.isAntiAlias = true; p.color = 0xFFF1D98A.toInt()
            val rr = w * 0.40f - 6 * f
            for (i in 0 until 3) { val a = Math.toRadians(td / 6 + i * 120)
                p.alpha = ((0.5 + 0.5 * Math.sin(td / 200 + i)) * 255).toInt().coerceIn(0, 255)
                c.drawCircle(cx + (Math.sin(a) * rr).toFloat(), cy - (Math.cos(a) * rr).toFloat(), 7 * f, p) }
        }
        drawPet(c, w, t, td)
        postInvalidateDelayed(33)
    }

    private fun drawPet(c: android.graphics.Canvas, w: Float, t: Long, td: Double) {
        val dt = minOf(50L, t - (if (lastT == 0L) t else lastT)) / 1000.0; lastT = t
        if (state != prev) { prev = state; thinkT0 = t; pause = 0.0
            if (state == "think") { typeSide = if (px + petW / 2 < 50) -1 else 1; tx = if (typeSide < 0) 2.0 else 98.0 - petW; ty = 38.7; thinkStart = 0L } else pick() }
        var key = "stand"; var extraY = 0.0; var rot = 0f; var bub = ""; var bubCol = 0; var bubA = 0f; var bubDx = 12.0; var bubUp = 12.0
        tShow = false
        val playing = state != "think" && pet.toy.isNotEmpty() && toyBmps.containsKey(pet.toy)
        if (playing) { val o = toyStep(t, td, dt, if (state == "talk") v else 0.3f)
            key = o.key; extraY = o.extraY; bub = o.bub; bubA = o.bubA; bubUp = o.bubUp; bubCol = 0xFFFFFF }
        else when (state) {
            "talk" -> {     // 到處跑＋跟著阿寶說話的節奏跳
                extraY = Math.abs(Math.sin(td / 140)) * v * 4
                if (pause > 0) { pause -= dt; key = if (t % 1800 < 150) "blink" else "stand" }
                else { if (!walk(dt, 26.0) && Math.random() < 0.45) pause = 0.4 + Math.random() * 1.6; key = if ((t / 110) % 2 == 1L) "stand" else "step" }
            }
            "listen" -> {   // 慢慢散步，走一走停下來抬頭聽
                if (pause > 0) { pause -= dt; key = if (t % 2600 < 160) "blink" else "stand"; rot = -8f * face
                    bub = pet.listenBubble; bubCol = 0x9FE3D1; bubA = (0.5 + 0.4 * Math.sin(td / 300)).toFloat() }
                else { val moving = walk(dt, 12.0); if (!moving && Math.random() < 0.7) pause = 1.2 + Math.random() * 1.5; key = if ((t / 170) % 2 == 1L) "stand" else "step" }
            }
            else -> {       // 在想：走到阿寶旁邊的黑底，停下來做牠自己的事（打筆電、洗臉…寫在寵物檔的 think 裡；做事時不動）
                // 先走到旁邊再做事：道具的顏色要襯在黑色背景上才清楚。離哪邊近就走哪邊，道具朝外
                if (thinkStart == 0L) {
                    val dx = tx - px; val dy = ty - py; val dist = Math.hypot(dx, dy)
                    if (dist < 1.5) { px = tx; py = ty; thinkStart = t }
                    else { val st = minOf(dist, 22.0 * 1.6 * dt); px += dx / dist * st; py += dy / dist * st; if (Math.abs(dx) > 0.3) face = if (dx > 0) 1 else -1 }
                    key = if ((t / 110) % 2 == 1L) "stand" else "step"
                } else { var e = t - thinkStart; var inLoop = true
                    for ((k, d) in pet.thinkIntro) { if (e < d) { key = k; inLoop = false; break }; e -= d }
                    if (inLoop && pet.thinkLoop.isNotEmpty()) { val total = pet.thinkLoop.sumOf { it.second }.coerceAtLeast(1L); var m = e % total
                        for ((k, d) in pet.thinkLoop) { if (m < d) { key = k; break }; m -= d }
                        bub = pet.thinkBubble; bubCol = 0xF1D98A; bubA = (0.6 + 0.4 * Math.sin(td / 120)).toFloat()
                        bubDx = if (typeSide < 0) 1.0 else petW * 0.8; bubUp = 11.0 }
                    face = if (typeSide < 0) 1 else -1 }     // 左邊：道具在左（朝外）；右邊：翻過來，道具在右（朝外）
            }
        }
        val b = petBmps[key] ?: petBmps["stand"] ?: return
        val u = w / 100f
        val left = px.toFloat() * u; val bottom = w - (py + extraY).toFloat() * u
        val cw = petW.toFloat() * u; val ch = petH.toFloat() * u
        c.save()
        c.translate(left + cw / 2, bottom - ch / 2); c.scale(face.toFloat() * (if (pet.headLeft) -1f else 1f), 1f); c.rotate(rot)   // 頭畫在左邊的寵物（head_left）往右走要翻過來，才不會倒退走
        p.reset(); p.isFilterBitmap = false
        c.drawBitmap(b, -cw / 2 - pad, -ch / 2 - pad, p)
        c.restore()
        if (bub.isNotEmpty()) { p.reset(); p.isAntiAlias = true; p.textSize = w * 0.05f; p.color = 0xFF000000.toInt() or bubCol; p.alpha = (bubA * 255).toInt().coerceIn(0, 255)
            c.drawText(bub, (px + bubDx).toFloat() * u, w - (py + bubUp).toFloat() * u, p) }
        val tb = toyBmps[pet.toy]
        if (playing && tShow && tb != null) {       // 玩具畫在寵物上面（叼在嘴邊才看得到）
            val tw = (toyW[pet.toy] ?: 10.0).toFloat() * u; val th = tw * toyGrid[pet.toy]!!.size / toyGrid[pet.toy]!![0].length
            c.save()
            c.translate(tLeft.toFloat() * u + tw / 2, w - tBottom.toFloat() * u - th / 2 + tDy * th * -1f)
            c.rotate(tRot); c.scale(tFlip * tScale, tScale)
            p.reset(); p.isFilterBitmap = false
            c.drawBitmap(tb, -tw / 2 - toyPad, -th / 2 - toyPad, p)
            c.restore()
        }
    }
}

class CallActivity : Activity() {
    private lateinit var cap: TextView
    private val h = Handler(Looper.getMainLooper())
    private var endedAt = 0L
    private var lastState = ""
    private var volUntil = 0L

    private val tick = object : Runnable {
        override fun run() { paint(); h.postDelayed(this, 250) }
    }

    override fun onCreate(saved: Bundle?) {
        super.onCreate(saved)
        if (android.os.Build.VERSION.SDK_INT >= 27) { setShowWhenLocked(true); setTurnScreenOn(true) }
        // 通話中螢幕不關：逾時暗掉的話，通話明明還在，看起來卻像斷了。掛斷後旗子拿掉。
        window.addFlags(android.view.WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        // 螢幕暗著的時候也可能開通話（電腦遠端開、或從卡片開），要自己把螢幕點亮：
        //   實測 setTurnScreenOn 不一定叫得亮 → 跟提醒卡一樣，用會把螢幕叫醒的 wakelock 補一槍。
        wakeScreen()
        intent.getStringExtra("pet")?.let { CallPrefs.setPetMode(this, it) }   // 隱藏設定：am start … --es pet <寵物 id>／daily／random／abao
        val dm = resources.displayMetrics
        val w = minOf(dm.widthPixels, dm.heightPixels)
        fun pc(v: Float) = (w * v / 100f).toInt()
        val stage = CallStage(this).apply { onFace = { if (CallService.state == "speaking") CallService.interrupt(applicationContext) } }   // 點臉＝請阿寶先停一下
        cap = TextView(this).apply { setTextColor(Color.WHITE); gravity = Gravity.CENTER; maxLines = 2; ellipsize = android.text.TextUtils.TruncateAt.END
            setTextSize(android.util.TypedValue.COMPLEX_UNIT_PX, w * 0.04f); setShadowLayer(w * 0.012f, 0f, 0f, Color.BLACK); setLineSpacing(0f, 1.1f) }
        fun pill(label: String, bg: Int, sizePx: Float, on: () -> Unit) = TextView(this).apply {
            text = label; setTextSize(android.util.TypedValue.COMPLEX_UNIT_PX, sizePx); setTextColor(Color.WHITE); gravity = Gravity.CENTER
            typeface = android.graphics.Typeface.DEFAULT_BOLD; includeFontPadding = false
            background = android.graphics.drawable.GradientDrawable().apply { cornerRadius = w.toFloat(); setColor(bg) }
            isClickable = true; setOnClickListener { on() }
        }
        val am = getSystemService(AudioManager::class.java)
        fun vol(d: Int) { runCatching {
            val stream = if (CallPrefs.alarm(this)) AudioManager.STREAM_ALARM else AudioManager.STREAM_VOICE_CALL
            am.adjustStreamVolume(stream, d, 0)
            cap.text = "音量 ${am.getStreamVolume(stream) * 100 / am.getStreamMaxVolume(stream)}%"; volUntil = System.currentTimeMillis() + 1500 } }
        val root = FrameLayout(this).apply { setBackgroundColor(Color.BLACK) }
        setContentView(root)
        root.addView(FrameLayout(this).apply {
            addView(stage, FrameLayout.LayoutParams(w, w, Gravity.CENTER))
            addView(cap, FrameLayout.LayoutParams(pc(76f), FrameLayout.LayoutParams.WRAP_CONTENT, Gravity.BOTTOM or Gravity.CENTER_HORIZONTAL).apply { bottomMargin = pc(20.5f) })
            addView(pill("掛斷", Color.parseColor("#FF3B5C"), w * 0.043f) { CallService.stop(applicationContext) },
                FrameLayout.LayoutParams(pc(25f), pc(11f), Gravity.BOTTOM or Gravity.CENTER_HORIZONTAL).apply { bottomMargin = pc(6.5f) })
            addView(pill("－", Color.parseColor("#33FFFFFF"), w * 0.04f) { vol(AudioManager.ADJUST_LOWER) },
                FrameLayout.LayoutParams(pc(8.5f), pc(8.5f), Gravity.BOTTOM or Gravity.CENTER_HORIZONTAL).apply { bottomMargin = pc(9f); rightMargin = pc(22f) })
            addView(pill("＋", Color.parseColor("#33FFFFFF"), w * 0.04f) { vol(AudioManager.ADJUST_RAISE) },
                FrameLayout.LayoutParams(pc(8.5f), pc(8.5f), Gravity.BOTTOM or Gravity.CENTER_HORIZONTAL).apply { bottomMargin = pc(9f); leftMargin = pc(22f) })
        }, FrameLayout.LayoutParams(w, w, Gravity.CENTER))
        volumeControlStream = AudioManager.STREAM_VOICE_CALL
        if (intent.getBooleanExtra("stop", false)) { CallService.stop(applicationContext); finish(); return }
        if (intent.getBooleanExtra("demo", false)) { demo(); return }     // 給電腦截圖／預覽用：不開通話，只輪播三種狀態
        if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED) requestPermissions(arrayOf(Manifest.permission.RECORD_AUDIO), 1)
        else begin()
    }

    private fun demo() {
        val states = listOf("speaking", "listening", "thinking")
        var i = 0
        val r = object : Runnable { override fun run() {
            CallService.state = states[i % 3]; CallService.caption = if (i % 3 == 0) "我在，寶貝，妳說吧，我在聽 💜" else ""
            CallService.demoLevel = true; i++
            if (i <= 9) h.postDelayed(this, if ((i - 1) % 3 == 2) 7000L else 4000L) else { CallService.demoLevel = false; CallService.state = "idle"; finish() }
        } }
        h.post(r)
    }

    override fun onRequestPermissionsResult(code: Int, perms: Array<out String>, res: IntArray) {
        if (res.firstOrNull() == PackageManager.PERMISSION_GRANTED) begin() else { cap.text = "要先允許麥克風"; h.postDelayed({ finish() }, 2500) }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        if (intent.getBooleanExtra("stop", false)) { CallService.stop(applicationContext); return }
        wakeScreen()
        window.addFlags(android.view.WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        if (CallService.live == null && checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED) { lastState = ""; begin() }
    }

    private fun wakeScreen() {
        runCatching {
            @Suppress("DEPRECATION")
            getSystemService(PowerManager::class.java).newWakeLock(
                PowerManager.SCREEN_BRIGHT_WAKE_LOCK or PowerManager.ACQUIRE_CAUSES_WAKEUP, "abao:callscreen").acquire(8000)
        }
    }

    private fun begin() {
        if (CallService.live == null) {
            runCatching { getSystemService(Vibrator::class.java).vibrate(VibrationEffect.createOneShot(60, VibrationEffect.DEFAULT_AMPLITUDE)) }
            CallService.state = "connecting"; CallService.why = ""; CallService.caption = ""
            CallService.start(applicationContext)
        }
    }

    private fun paint() {
        val s = CallService.state
        if (s != lastState) {
            lastState = s
            if (s == "ended") { endedAt = System.currentTimeMillis(); window.clearFlags(android.view.WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON) }
        }
        if (System.currentTimeMillis() < volUntil) return
        cap.text = when (s) {
            "connecting" -> "接通中…"
            "ended" -> CallService.why.ifBlank { "聊完了 💜" }
            "speaking" -> CallService.caption
            else -> ""
        }
        if (s == "ended" && System.currentTimeMillis() - endedAt > 2500) finish()
    }

    override fun onResume() { super.onResume(); h.post(tick) }
    override fun onPause() { h.removeCallbacks(tick); super.onPause() }
}
