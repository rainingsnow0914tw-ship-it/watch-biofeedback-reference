package com.example.watchbridge

import android.app.Activity
import android.graphics.Color
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.os.VibrationEffect
import android.os.Vibrator
import android.view.Gravity
import android.widget.TextView
import com.google.android.gms.tasks.Tasks
import com.google.android.gms.wearable.MessageClient
import com.google.android.gms.wearable.Wearable
import org.json.JSONObject
import kotlin.concurrent.thread

/**
 * 「燈」：一開就切換家裡的燈。沒有按鈕、不用確認：打開這個畫面＝切換 —— 出門前手上都是東西，多一步都嫌多。
 * 錶 → 藍牙 /lamp → 手機自己對燈下指令 → /lamp_reply 回來顯示結果。不靠家裡電腦（手機要在家裡 Wi-Fi 上）。
 *
 * exported=true ＋ LAUNCHER：三星的自訂按鍵／快速啟動手勢，只列得出能被外部啟動的入口。
 * singleTask ＋ finishAndRemoveTask：每次打開都重做一次，不疊畫面、不留在最近工作列。
 */
class LampActivity : Activity() {
    private val ui = Handler(Looper.getMainLooper())
    private lateinit var label: TextView
    private var listener: MessageClient.OnMessageReceivedListener? = null
    @Volatile private var answered = false

    override fun onCreate(saved: Bundle?) {
        super.onCreate(saved)
        label = TextView(this).apply {
            text = "💡 …"
            textSize = 22f
            setTextColor(Color.WHITE)
            gravity = Gravity.CENTER
            setBackgroundColor(Color.BLACK)
        }
        setContentView(label)
        go()
    }

    override fun onNewIntent(intent: android.content.Intent?) {   // singleTask：畫面還在時又被叫一次 → 再切一次
        super.onNewIntent(intent)
        go()
    }

    private fun go() {
        answered = false
        label.text = "💡 …"
        ui.removeCallbacksAndMessages(null)
        val mc = Wearable.getMessageClient(applicationContext)
        listener?.let { runCatching { mc.removeListener(it) } }
        val l = MessageClient.OnMessageReceivedListener { ev ->
            if (ev.path != REPLY_PATH) return@OnMessageReceivedListener
            val j = runCatching { JSONObject(String(ev.data, Charsets.UTF_8)) }.getOrNull() ?: return@OnMessageReceivedListener
            answered = true
            ui.post { show(j) }
        }
        listener = l
        mc.addListener(l)
        thread(isDaemon = true) {
            val nodes = runCatching { Tasks.await(Wearable.getNodeClient(applicationContext).connectedNodes) }.getOrDefault(emptyList())
            if (nodes.isEmpty()) { ui.post { done("📵 手機沒連上", false) }; return@thread }
            var sent = 0
            for (n in nodes) runCatching { Tasks.await(mc.sendMessage(n.id, PATH, "toggle".toByteArray(Charsets.UTF_8))); sent++ }
            if (sent == 0) ui.post { done("📵 送不到手機", false) }
        }
        ui.postDelayed({ if (!answered) done("⌛ 手機沒回應", false) }, 7000)
    }

    private fun show(j: JSONObject) {
        if (!j.optBoolean("ok") && j.has("error")) { done("⚠ " + j.optString("error"), false); return }
        val off = j.optString("action") == "off"
        val total = j.optInt("total"); val n = j.optInt("done")
        val head = if (off) "🌙 關燈" else "💡 開燈"
        done(if (n == total) head else "$head\n$n/$total 顆", n == total)
    }

    private fun done(text: String, good: Boolean) {
        label.text = text
        runCatching {
            getSystemService(Vibrator::class.java).vibrate(
                if (good) VibrationEffect.createOneShot(60, VibrationEffect.DEFAULT_AMPLITUDE)
                else VibrationEffect.createWaveform(longArrayOf(0, 80, 80, 80), -1))
        }
        ui.postDelayed({ finishAndRemoveTask() }, if (good) 1300 else 3000)
    }

    override fun onDestroy() {
        ui.removeCallbacksAndMessages(null)
        listener?.let { runCatching { Wearable.getMessageClient(applicationContext).removeListener(it) } }
        super.onDestroy()
    }

    companion object {
        const val PATH = "/lamp"
        const val REPLY_PATH = "/lamp_reply"
    }
}
