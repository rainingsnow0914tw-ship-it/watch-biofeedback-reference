package com.example.chores

import android.app.RemoteInput
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.IBinder
import org.json.JSONObject
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import kotlin.concurrent.thread

/**
 * 信箱：每 30 秒問一次信箱 /chores/inbox，有新家務就跳通知；他按了鈕就送 /chores/answer。
 * 沒網路時回答排在 Store.outbox，一直重送。電腦那邊沒收到回答會照排程再叫一次，所以不怕掉。
 * 手機要把這支 App 的電池設成「不受限制」，手機睡著才問得到（README 第 4 步）。
 */
class MailboxService : Service() {
    companion object {
        const val ACT_ANSWER = "answer"
        const val ACT_POKE = "poke"
        const val POLL_MS = 30_000L
        const val FIRST_RUN_MAX_AGE_MS = 15 * 60_000L   // 第一次裝好：24 小時內的舊件（測試、早就做完的）不要全部跳出來

        fun start(ctx: Context, action: String = ACT_POKE) =
            ctx.startForegroundService(Intent(ctx, MailboxService::class.java).setAction(action))
    }

    private val wake = Object()
    @Volatile private var loop: Thread? = null

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        Notify.channels(this)
        startForeground(1, Notify.service(this, Store.status(this)), ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE)
        if (intent?.action == ACT_ANSWER) answer(intent)
        if (loop?.isAlive != true) loop = thread(name = "chores-mailbox") { run() }
        synchronized(wake) { wake.notifyAll() }
        return START_STICKY
    }

    private fun answer(i: Intent) {
        val task = i.getStringExtra("task") ?: return
        val ans = i.getStringExtra("ans") ?: return
        val reason = RemoteInput.getResultsFromIntent(i)?.getCharSequence(Notify.KEY_REASON)?.toString()?.trim() ?: ""
        Store.addOutbox(this, JSONObject().put("task", task).put("ans", ans).put("reason", reason)
            .put("later_min", if (ans == "later") 30 else 0).put("t_phone", System.currentTimeMillis()))
        Store.removeOpen(this, task)   // 晚點的那件，電腦到時間會再派一次
        Notify.ack(this, task, when (ans) {
            "done" -> "打勾了，我會轉告 ✅"
            "cant" -> if (reason.isNotEmpty()) "我把「$reason」原話轉告" else "收到，我會轉告你做不到"
            else -> "好，30 分鐘後再叫你 ⏰"
        })
    }

    private fun run() {
        while (true) {
            try { once() } catch (e: Exception) { Store.setStatus(this, "${now()} 連不上：${e.message?.take(40)}") }
            try {
                getSystemService(android.app.NotificationManager::class.java)
                    .notify(1, Notify.service(this, Store.status(this)))
            } catch (_: Exception) { }
            synchronized(wake) { try { wake.wait(POLL_MS) } catch (_: InterruptedException) { return } }
        }
    }

    private fun once() {
        if (!Store.configured(this)) { Store.setStatus(this, "還沒設定網址和鑰匙（打開 App 貼上）"); return }
        // ① 先送回答
        val out = Store.outbox(this)
        var sent = 0
        for (k in 0 until out.length()) { Store.post(this, "/chores/answer", out.getJSONObject(k)); sent++ }
        if (sent > 0) Store.dropOutbox(this, sent)
        // ② 再收新家務
        val since = Store.since(this)
        val r = Store.get(this, "/chores/inbox?since=$since")
        val items = r.getJSONArray("items")
        val serverNow = r.optLong("now", System.currentTimeMillis())
        var newest = since
        for (k in 0 until items.length()) {
            val it = items.getJSONObject(k)
            val id = it.getLong("id"); if (id <= since) continue
            newest = maxOf(newest, id)
            val task = it.getString("task")
            if (it.optBoolean("cancel")) { Store.removeOpen(this, task); Notify.cancel(this, task); continue }
            if (since == 0L && serverNow - it.optLong("t_relay", id) > FIRST_RUN_MAX_AGE_MS) continue
            Store.putOpen(this, task, it.getString("text"), it.optInt("n", 1), it.optJSONArray("choices") ?: org.json.JSONArray())
            Notify.show(this, task, it.getString("text"), it.optInt("n", 1), it.optJSONArray("choices") ?: org.json.JSONArray())
        }
        if (newest == 0L) newest = serverNow   // 第一次、信箱是空的 → 從現在開始算
        if (newest != since) Store.setSince(this, newest)
        Store.setStatus(this, "${now()} 看過信箱" + (if (sent > 0) "，送出 $sent 個回答" else ""))
    }

    private fun now() = SimpleDateFormat("HH:mm", Locale.getDefault()).format(Date())
}
