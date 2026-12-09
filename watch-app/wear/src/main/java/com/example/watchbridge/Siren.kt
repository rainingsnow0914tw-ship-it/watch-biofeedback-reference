package com.example.watchbridge

import android.content.Context
import android.media.AudioAttributes
import android.media.AudioFormat
import android.media.AudioManager
import android.media.AudioTrack
import android.util.Log
import kotlin.math.PI
import kotlin.math.sin


object Siren {

    const val ACTION = "com.example.watchbridge.SIREN"
    const val TAG = "WatchBridge"

    /** NFPA 72 §18.4.5.3 規定的基頻。±10% 內都合規。 */
    private const val FREQ_HZ = 520.0

    private const val SAMPLE_RATE = 44100

    /** T-3：響 0.5 秒、停 0.5 秒，三輪，然後停 1.5 秒。 */
    private const val ON_MS = 500
    private const val GAP_MS = 500
    private const val CYCLE_GAP_MS = 1500
    private const val PULSES = 3

    @Volatile private var track: AudioTrack? = null
    @Volatile private var playing = false

    
    fun start(ctx: Context, maxSeconds: Int = 60): Boolean {
        stop()   // 不要疊兩層

        maxVolume(ctx)   // 警報期間開到最大，結束時還原
        val am = ctx.getSystemService(AudioManager::class.java)
        val vol = am.getStreamVolume(AudioManager.STREAM_ALARM)
        val max = am.getStreamMaxVolume(AudioManager.STREAM_ALARM)
        // isStreamMute 在 API 23+ 可用。這是判斷「會不會安靜地失敗」的唯一方法。
        val muted = runCatching { am.isStreamMute(AudioManager.STREAM_ALARM) }.getOrDefault(false)
        Log.i(TAG, "警報聲：音量 $vol/$max，靜音=$muted，${FREQ_HZ.toInt()}Hz 方波 T-3")
        if (muted || vol == 0) {
            
            // 但一定要讓上層知道「這次是啞的」，好走震動或別的通道。
            Log.e(TAG, "⚠ 鬧鐘音軌是靜音的 —— 這次警報聽不到，只能靠震動")
        }

        val attrs = AudioAttributes.Builder()
            // USAGE_ALARM：讓系統把它當警報處理（勿擾模式的例外、不被音樂壓過）
            .setUsage(AudioAttributes.USAGE_ALARM)
            .setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION)
            .build()

        val fmt = AudioFormat.Builder()
            .setEncoding(AudioFormat.ENCODING_PCM_16BIT)
            .setSampleRate(SAMPLE_RATE)
            .setChannelMask(AudioFormat.CHANNEL_OUT_MONO)
            .build()

        
        //     應該是三聲。
        //
        //     原因：`AudioTrack.write()` 在 MODE_STREAM 下是**把資料丟進緩衝區就回傳**，
        //     不是等它播完才回傳。原本的寫法是
        //         for (3) { write(0.5秒的音); sleep(0.5秒) }
        //     緩衝區夠大 → 三次 write 幾乎瞬間全部塞完 → 三個脈衝**首尾相連**
        //     變成一聲 1.5 秒的長音，中間根本沒有停頓。
        //     8 秒剛好放兩輪半 —— 所以聽起來是兩聲。
        //
        //     機器那邊完全看不出來：dumpsys 顯示 state:started、mutedState:none，
        //     程式自己也回報「有聲」。**全綠，而節奏是錯的。**
        //     這是那條老規矩的又一個實例：綠燈不等於能用，
        //     而且**只有真的用耳朵聽才驗得到**。
        //
        // 正解：把一整個 T-3 循環（含中間的靜音）一次算成 PCM，
        //     交給音效卡按取樣點播。節奏變成取樣級精確，
        //     **不再依賴執行緒的 sleep** —— 順便免疫 Doze 底下的排程延遲。
        val cycle = t3Cycle()
        val minBuf = AudioTrack.getMinBufferSize(
            SAMPLE_RATE, AudioFormat.CHANNEL_OUT_MONO, AudioFormat.ENCODING_PCM_16BIT
        )

        val t = AudioTrack.Builder()
            .setAudioAttributes(attrs)
            .setAudioFormat(fmt)
            .setTransferMode(AudioTrack.MODE_STREAM)
            // 緩衝區刻意**只放半個循環**：write() 因此會阻塞，
            // 迴圈自然被音效卡的消耗速度節流，不會一次塞進好幾個循環。
            // 這也讓 stop() 的反應快 —— 緩衝區裡積著的音是停不掉的，
            // 積越多、按了停之後還會響越久。
            .setBufferSizeInBytes(maxOf(minBuf, cycle.size))
            .build()

        track = t
        playing = true
        t.play()

        // 節奏用背景執行緒跑。**不要用 Handler/Timer** ——
        // 這支之後會在警報情境下被呼叫，那時候系統可能正要進休眠，
        // 而 java.util.Timer 在 Doze 底下會被凍住（08-16 已經被這個咬過一次）。
        Thread {
            val deadline = System.currentTimeMillis() + maxSeconds * 1000L
            try {
                // write() 會阻塞到緩衝區收得下為止，所以這個迴圈自然就是
                // 一循環接一循環，不需要自己算時間。
                while (playing && System.currentTimeMillis() < deadline) {
                    t.write(cycle, 0, cycle.size)
                }
            } catch (e: Exception) {
                Log.w(TAG, "警報聲中斷：${e.javaClass.simpleName}")
            } finally {
                Log.i(TAG, "警報聲結束")
                stop()
                restoreVolume(ctx)
            }
        }.apply { isDaemon = true; name = "siren" }.start()

        return !muted && vol > 0
    }

    // ── 音量 ────────────────────────────────────────────────────
    
    //
    
    // 一個因為手錶昨天調小聲而沒被聽到的求救，等於沒有這個功能。
    
    @Volatile private var savedVolume: Int? = null

    private fun maxVolume(ctx: Context) {
        val am = ctx.getSystemService(AudioManager::class.java)
        runCatching {
            if (savedVolume == null) savedVolume = am.getStreamVolume(AudioManager.STREAM_ALARM)
            am.setStreamVolume(
                AudioManager.STREAM_ALARM,
                am.getStreamMaxVolume(AudioManager.STREAM_ALARM),
                0,
            )
        }.onFailure { Log.w(TAG, "調不動音量：${it.javaClass.simpleName}") }
    }

    private fun restoreVolume(ctx: Context) {
        val v = savedVolume ?: return
        savedVolume = null
        runCatching {
            ctx.getSystemService(AudioManager::class.java)
                .setStreamVolume(AudioManager.STREAM_ALARM, v, 0)
            Log.i(TAG, "音量還原成 $v")
        }
    }

    fun stop() {
        playing = false
        val t = track ?: return
        track = null
        runCatching { t.pause(); t.flush(); t.stop(); t.release() }
    }

    fun isPlaying(): Boolean = playing

    /**
     * 一整個 T-3 循環：（響 0.5s ＋ 停 0.5s）× 3 ＋ 停 1.5s ＝ 4.5 秒。
     *
     * **整段一次算好**，靜音的部分就是一堆 0。這樣節奏由音效卡的取樣時脈決定，
     * 是取樣級精確的，不會因為執行緒被排程延遲而走鐘。
     */
    private fun t3Cycle(): ShortArray {
        val on = SAMPLE_RATE * ON_MS / 1000
        val gap = SAMPLE_RATE * GAP_MS / 1000
        val tail = SAMPLE_RATE * CYCLE_GAP_MS / 1000
        val out = ShortArray(PULSES * (on + gap) + tail)   // 尾巴之外全部預設 0 ＝ 靜音
        val pulse = square(ON_MS)
        for (p in 0 until PULSES) pulse.copyInto(out, p * (on + gap))
        return out
    }

    
    private fun square(ms: Int): ShortArray {
        val n = SAMPLE_RATE * ms / 1000
        val out = ShortArray(n)
        val fade = SAMPLE_RATE * 3 / 1000
        // 先算出峰值好做正規化 —— 諧波多了之後峰值會超過 1，
        // 直接乘會削波失真（那種失真是「破音」，不是「尖銳」）。
        var peak = 0.0
        val raw = DoubleArray(n)
        for (i in 0 until n) {
            val t = i.toDouble() / SAMPLE_RATE
            var v = 0.0
            var h = 1
            while (h <= 15) {          // 奇次諧波 1,3,…,15 → 520Hz 基頻 + 亮度
                v += sin(2 * PI * FREQ_HZ * h * t) / h
                h += 2
            }
            raw[i] = v
            if (kotlin.math.abs(v) > peak) peak = kotlin.math.abs(v)
        }
        val norm = if (peak > 0) 0.95 / peak else 1.0
        for (i in 0 until n) {
            val env = when {
                i < fade -> i.toDouble() / fade
                i > n - fade -> (n - i).toDouble() / fade
                else -> 1.0
            }
            out[i] = (raw[i] * norm * env * Short.MAX_VALUE).toInt()
                .coerceIn(Short.MIN_VALUE.toInt(), Short.MAX_VALUE.toInt()).toShort()
        }
        return out
    }
}
