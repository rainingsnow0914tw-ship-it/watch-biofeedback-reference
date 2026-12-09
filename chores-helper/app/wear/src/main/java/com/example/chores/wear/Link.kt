package com.example.chores.wear

import android.content.Context
import android.content.Intent
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.os.VibrationEffect
import android.os.Vibrator
import android.speech.RecognitionListener
import android.speech.RecognizerIntent
import android.speech.SpeechRecognizer
import android.speech.tts.TextToSpeech
import android.util.Log
import com.google.android.gms.tasks.Tasks
import com.google.android.gms.wearable.Wearable
import org.json.JSONObject
import java.util.Locale
import java.util.concurrent.TimeUnit
import kotlin.concurrent.thread

const val TAG = "WatchAbao"

/** 錶 → 手機。路徑要跟手機那支 WearLink 對上。 */
object Link {
    const val SAY = "/talk/say"
    const val ANSWER = "/talk/answer"
    const val CHORE = "/chore/answer"

    /** 在背景送；結果（找不到手機）用 onFail 告訴畫面。送到手機之後，手機送信箱的結果走 /ack 回來（Bus）。 */
    fun send(ctx: Context, path: String, body: JSONObject, onFail: (String) -> Unit) {
        val app = ctx.applicationContext
        thread(name = "abao-send") {
            val err = runCatching {
                val nodes = Tasks.await(Wearable.getNodeClient(app).connectedNodes, 5, TimeUnit.SECONDS)
                if (nodes.isEmpty()) return@runCatching "找不到手機：藍牙有開、手機在旁邊嗎？"
                var ok = false
                for (n in nodes) runCatching {
                    Tasks.await(Wearable.getMessageClient(app).sendMessage(n.id, path,
                        body.put("t", System.currentTimeMillis()).toString().toByteArray(Charsets.UTF_8)), 5, TimeUnit.SECONDS)
                    ok = true
                }
                if (ok) null else "送不到手機，等一下再試"
            }.getOrElse { "送不到手機：${it.message?.take(30)}" }
            if (err != null) Handler(Looper.getMainLooper()).post { onFail(err) }
        }
    }
}

/** 手機回「送到信箱了沒」。畫面開著的那個掛上來聽。 */
object Bus {
    @Volatile var onAck: ((JSONObject) -> Unit)? = null
    fun ack(j: JSONObject) = Handler(Looper.getMainLooper()).post { onAck?.invoke(j) }
}

/** 震動：strong＝家務、Claude 問你（要你動手）；soft＝回答、通知；tick＝已送出。 */
object Buzz {
    fun strong(ctx: Context) = go(ctx, longArrayOf(0, 500, 200, 500, 200, 500))
    fun soft(ctx: Context) = go(ctx, longArrayOf(0, 250, 150, 250))
    fun tick(ctx: Context) = go(ctx, longArrayOf(0, 80))
    private fun go(ctx: Context, p: LongArray) = runCatching {
        val v = ctx.getSystemService(Vibrator::class.java)
        val amp = IntArray(p.size) { i -> if (i % 2 == 1) 255 else 0 }
        v.vibrate(if (v.hasAmplitudeControl()) VibrationEffect.createWaveform(p, amp, -1) else VibrationEffect.createWaveform(p, -1))
    }
}

/** 唸出來：錶自己的語音引擎。第一次要暖機，沒暖好就等一下再唸（最多 6 秒）。 */
object Voice {
    private var tts: TextToSpeech? = null
    @Volatile private var ready = false
    private val main = Handler(Looper.getMainLooper())

    fun warm(ctx: Context) {
        if (tts != null) return
        tts = TextToSpeech(ctx.applicationContext) { st ->
            ready = st == TextToSpeech.SUCCESS
            if (ready) tts?.language = Locale.TAIWAN
            Log.i(TAG, "語音引擎 ${if (ready) "好了" else "起不來（$st）"}")
        }
    }

    fun say(ctx: Context, text: String) {
        warm(ctx)
        val clean = text.replace(Regex("[\\p{So}\\p{Cn}\\x{FE0F}\\x{200D}]"), "").trim()
        if (clean.isEmpty()) return
        val start = System.currentTimeMillis()
        lateinit var r: Runnable
        r = Runnable {
            val t = tts
            if (ready && t != null) {
                t.speak(clean, TextToSpeech.QUEUE_FLUSH, Bundle(), "abao-${System.currentTimeMillis()}")
            } else if (System.currentTimeMillis() - start < 6000) main.postDelayed(r, 300)
            else Log.w(TAG, "語音引擎 6 秒沒好，這句不唸了（字在卡片上）")
        }
        r.run()
    }

    fun stop() = runCatching { tts?.stop() }
}

/**
 * 耳朵：錶自己的語音辨識（台灣中文），邊聽邊出字，講完自動結束。
 * 錶要有網路才聽得懂（藍牙借手機的網路就可以）；沒網路會回 ERROR_NETWORK。
 */
class Ears(private val ctx: Context, private val onPartial: (String) -> Unit,
           private val onFinal: (String) -> Unit, private val onError: (String) -> Unit) {
    private var sr: SpeechRecognizer? = null
    private var last = ""

    fun start() {
        if (!SpeechRecognizer.isRecognitionAvailable(ctx)) { onError("這支錶沒有語音辨識服務"); return }
        last = ""
        sr?.destroy()
        sr = SpeechRecognizer.createSpeechRecognizer(ctx).apply {
            setRecognitionListener(object : RecognitionListener {
                override fun onReadyForSpeech(p: Bundle?) {}
                override fun onBeginningOfSpeech() {}
                override fun onRmsChanged(rms: Float) {}
                override fun onBufferReceived(b: ByteArray?) {}
                override fun onEndOfSpeech() {}
                override fun onEvent(t: Int, p: Bundle?) {}
                override fun onPartialResults(p: Bundle?) {
                    p?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)?.firstOrNull()?.let { last = it; onPartial(it) }
                }
                override fun onResults(r: Bundle?) {
                    val s = r?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)?.firstOrNull()?.trim().orEmpty().ifEmpty { last.trim() }
                    if (s.isEmpty()) onError("沒聽到，再按一下講") else onFinal(s)
                }
                override fun onError(code: Int) {
                    if (last.isNotBlank() && code != SpeechRecognizer.ERROR_NETWORK) { onFinal(last.trim()); return }
                    onError(when (code) {
                        SpeechRecognizer.ERROR_NETWORK, SpeechRecognizer.ERROR_NETWORK_TIMEOUT -> "聽不懂：錶沒有網路（手機在旁邊、有網路嗎？）"
                        SpeechRecognizer.ERROR_NO_MATCH, SpeechRecognizer.ERROR_SPEECH_TIMEOUT -> "沒聽到，再按一下講"
                        SpeechRecognizer.ERROR_INSUFFICIENT_PERMISSIONS -> "沒有麥克風權限"
                        else -> "聽的時候出錯了（$code），再試一次"
                    })
                }
            })
        }
        sr?.startListening(Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).apply {
            putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
            putExtra(RecognizerIntent.EXTRA_LANGUAGE, "zh-TW")
            putExtra(RecognizerIntent.EXTRA_PARTIAL_RESULTS, true)
            putExtra(RecognizerIntent.EXTRA_MAX_RESULTS, 1)
            putExtra(RecognizerIntent.EXTRA_SPEECH_INPUT_COMPLETE_SILENCE_LENGTH_MILLIS, 2500L)
        })
    }

    /** 他點螢幕＝講完了：叫辨識器結束，會走 onResults。 */
    fun finish() = runCatching { sr?.stopListening() }
    fun close() { runCatching { sr?.destroy() }; sr = null }
}
