package com.example.watchbridge

import android.content.Context
import android.hardware.Sensor
import android.hardware.SensorEvent
import android.hardware.SensorEventListener
import android.hardware.SensorManager
import android.util.Log
import java.io.BufferedWriter
import java.io.File
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/**
 * 跌倒測試錄影機 —— 把慣性感測器的原始波形整段錄下來。
 *
 * 為什麼是「全錄」而不是「偵測到才錄」：假摔測試很難請人做第二次。先設門檻、超過才錄的話，
 *   門檻一設錯，整場就白做，而且事後補不回來。所以測試階段全部錄下來，門檻等看過真實波形再定。
 *
 * 為什麼用 Android 的 SensorManager，不用三星 SDK：三星那邊的加速度計只給 x/y/z 三個整數，沒有陀螺儀、沒有重力方向；
 *   跌倒偵測要「加速度大小、角速度大小、垂直角度」三個一起看。兩層並存：三星繼續收生理資料，這一層專門做慣性。
 *
 * 用法（從電腦下指令，被測的人只要專心摔）：
 *     adb shell am broadcast -a com.example.watchbridge.REC_START --es tag "站姿假摔"
 *     adb shell am broadcast -a com.example.watchbridge.REC_STOP
 */
class FallRecorder(private val ctx: Context) : SensorEventListener {

    private val sm = ctx.getSystemService(SensorManager::class.java)
    private var writer: BufferedWriter? = null
    private var n = 0
    private var t0Wall = 0L
    private var t0Nanos = 0L

    /**
     * 要錄哪幾種。順序就是重要性順序。
     * 32G 那顆拿不到就退回一般加速度計 —— 退化要明說，不要靜靜地少一軌。
     */
    private fun pick(): List<Pair<String, Sensor>> {
        val out = mutableListOf<Pair<String, Sensor>>()
        val all = sm.getSensorList(Sensor.TYPE_ALL)

        // 有些三星錶另外有一顆量程 32G 的加速度計，捕捉撞擊最理想，但**第三方 App 用不了**：
        // dumpsys 顯示它要 com.samsung.permission.SSENSOR —— 那是三星簽章級權限，
        // 只有系統／三星自簽的 app 拿得到。
        // 症狀很陰險：registerListener **成功**，但一筆資料都不送。
        // 所以「註冊成功」不等於「收得到」。
        //
        // 一般的 android.sensor.accelerometer 是 perm: n/a，免權限。
        // 代價是量程比較小，撞擊夠大時會飽和 —— 所以把量程記進表頭，
        // 之後看到數值頂到天花板就知道是飽和，不是真的只有那麼大。
        sm.getDefaultSensor(Sensor.TYPE_ACCELEROMETER)?.let { out += "acc" to it }

        sm.getDefaultSensor(Sensor.TYPE_GYROSCOPE)?.let { out += "gyro" to it }
        sm.getDefaultSensor(Sensor.TYPE_GRAVITY)?.let { out += "grav" to it }
        sm.getDefaultSensor(Sensor.TYPE_LINEAR_ACCELERATION)?.let { out += "lin" to it }
        sm.getDefaultSensor(Sensor.TYPE_PRESSURE)?.let { out += "baro" to it }
        // 「人摔」跟「錶掉在地上」的差別就在這一軌
        all.firstOrNull { it.stringType == "android.sensor.low_latency_offbody_detect" }
            ?.let { out += "onbody" to it }
        return out
    }

    private val nameOf = mutableMapOf<Sensor, String>()

    /**
     * 「錄動作」模式（MotionLabActivity 用）：教錶認日常動作。
     *   - 只錄 acc／gyro／grav 三軌（grav＝手腕角度），50 Hz 就夠，檔案小十倍
     *   - 存 files/motion_rec/：資料夾用英文，adb 拉檔才不會被中文路徑卡住
     *   - 錄的期間抓 PARTIAL_WAKE_LOCK（最多 30 分鐘自動放）：螢幕暗了也不能斷。服務平常不抓，只有錄的這幾分鐘
     */
    fun startMotion(tag: String): String = start(tag, motion = true)

    private var wake: android.os.PowerManager.WakeLock? = null

    fun start(tag: String, motion: Boolean = false): String {
        stop()
        val dir = File(ctx.filesDir, if (motion) "motion_rec" else "跌倒測試").apply { mkdirs() }
        val stamp = SimpleDateFormat("yyyyMMdd_HHmmss", Locale.US).format(Date())
        val f = File(dir, "${stamp}_$tag.jsonl")

        val sensors = pick().filter { !motion || it.first in MOTION_TRACKS }
        if (sensors.isEmpty()) return "沒有可用的感測器"
        if (motion) {
            wake = ctx.getSystemService(android.os.PowerManager::class.java)
                .newWakeLock(android.os.PowerManager.PARTIAL_WAKE_LOCK, "watchbridge:motionrec")
                .apply { acquire(30 * 60_000L) }
        }
        current = tag
        startedAt = System.currentTimeMillis()

        t0Wall = System.currentTimeMillis()
        t0Nanos = 0L
        n = 0
        writer = f.bufferedWriter()

        // 表頭：真實時間、開機時間、每一軌的量程與解析度。
        // 量程一定要記 —— 之後看到數值頂到量程上限，那是**飽和**，
        // 不是「撞擊只有那麼大」。沒記的話這兩件事分不出來。
        val meta = sensors.joinToString(",") { (n, s) ->
            """{"n":"$n","max":${"%.2f".format(s.maximumRange)},"res":${"%.4f".format(s.resolution)}}"""
        }
        writer?.appendLine(
            """{"header":true,"tag":"$tag","wall_ms":$t0Wall,""" +
            """"boot_ns":${android.os.SystemClock.elapsedRealtimeNanos()},""" +
            """"sensors":[$meta]}"""
        )

        for ((name, s) in sensors) {
            nameOf[s] = name
            // SENSOR_DELAY_FASTEST：測試時要最高解析度。
            // 研究說 20Hz 就夠判斷，但**錄的時候寧可多**，篩掉容易、補不回來。
            sm.registerListener(this, s, if (motion) 20_000 else SensorManager.SENSOR_DELAY_FASTEST)
        }
        Log.i(TAG, "開始錄：${f.name}　軌道 ${sensors.map { it.first }}")
        return f.name
    }

    fun stop(): Int {
        if (writer == null) return 0
        sm.unregisterListener(this)
        runCatching { writer?.flush(); writer?.close() }
        writer = null
        nameOf.clear()
        current = null
        runCatching { wake?.takeIf { it.isHeld }?.release() }
        wake = null
        Log.i(TAG, "停止錄影，共 $n 筆")
        return n
    }

    override fun onSensorChanged(e: SensorEvent) {
        val w = writer ?: return
        val name = nameOf[e.sensor] ?: return
        // 實測：**不同感測器的時間戳基準不一樣**。
        // 佩戴偵測那顆先送了一筆，拿它當起點，陀螺儀的相對時間
        // 就變成好幾個小時 —— 因為兩顆用不同的時鐘。
        //
        // 跌倒偵測要把加速度和角速度**對齊到同一條時間軸**上看，
        // 對錯了整個判斷就毀了。所以這裡**存原始奈秒不做正規化**，
        // 對齊交給電腦端做（那裡看得到全部軌道，才有辦法發現基準不同）。
        val v = e.values.joinToString(",") { "%.4f".format(it) }
        runCatching {
            w.appendLine("""{"ns":${e.timestamp},"s":"$name","v":[$v]}""")
            n++
            count = n
        }
    }

    override fun onAccuracyChanged(sensor: Sensor?, accuracy: Int) = Unit

    companion object {
        const val TAG = "WatchBridge"
        const val ACTION_START = "com.example.watchbridge.REC_START"
        const val ACTION_STOP = "com.example.watchbridge.REC_STOP"
        val MOTION_TRACKS = setOf("acc", "gyro", "grav")
        /** 正在錄哪個標籤（null＝沒在錄）。錄動作畫面重開時靠它顯示狀態。 */
        @Volatile var current: String? = null
        @Volatile var startedAt = 0L
        @Volatile var count = 0
    }
}


/**
 * 🗣 用講的教動作：在錶上說「我在摺衣服」→ 錶自己開 50Hz 錄音；說「好了」或滿 10 分鐘 → 停。
 *
 * 為什麼不用選單：日常動作沒有固定的清單，選單永遠追不上；用講的就不用事先列。
 * 標籤不在錶上決定：錶只負責錄，那句話叫什麼動作由電腦端用時間對回去；
 * 不是在教動作的（例如「我在家」）就算錄了，也不會拿來學。
 */
object VoiceTeach {
    private val h = android.os.Handler(android.os.Looper.getMainLooper())

    /** 判斷全在 VoiceTeachPolicy（純函式＋離線測試），這裡只負責送廣播與計時。 */
    fun onSaid(ctx: Context, text: String) {
        val app = ctx.applicationContext
        when (VoiceTeachPolicy.decide(text, FallRecorder.current)) {
            VoiceTeachPolicy.Act.START -> {
                app.sendBroadcast(android.content.Intent(FallRecorder.ACTION_START).setPackage(app.packageName)
                    .putExtra("tag", VoiceTeachPolicy.TAG_V).putExtra("motion", true))
                h.removeCallbacksAndMessages(null)
                h.postDelayed({ if (FallRecorder.current == VoiceTeachPolicy.TAG_V) stop(app) }, VoiceTeachPolicy.MAX_MS)
                Log.i(FallRecorder.TAG, "🗣 教動作開錄（${text.take(20)}）")
            }
            VoiceTeachPolicy.Act.STOP -> stop(app)
            VoiceTeachPolicy.Act.IGNORE -> Unit
        }
    }

    private fun stop(ctx: Context) {
        h.removeCallbacksAndMessages(null)
        ctx.sendBroadcast(android.content.Intent(FallRecorder.ACTION_STOP).setPackage(ctx.packageName))
        Log.i(FallRecorder.TAG, "🗣 教動作停錄")
    }
}
