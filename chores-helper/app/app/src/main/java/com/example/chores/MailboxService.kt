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
 * 信箱：長輪詢 /chores/inbox?wait=25——信箱一有新家務馬上回，沒有就最多等 25 秒再問一次。
 *   （2026-12-09 路人實測：以前每 30 秒問一次，手機平均晚 44 秒才跳。）
 * 他按了鈕 → 回答先排進 Store.outbox，**另開一條線馬上送**（不用等長輪詢回來）；送到了跳「✅ 已送出」。
 * 沒網路時回答一直重送，信箱用 (task, ans, t_phone) 去重；派工電腦沒收到回答會照排程再叫，所以不怕掉。
 * 手機要把這支 App 的電池設成「不受限制」，手機睡著才問得到（README）。
 */
class MailboxService : Service() {
    companion object {
        const val ACT_ANSWER = "answer"
        const val ACT_POKE = "poke"
        const val WAIT_S = 25
        const val RETRY_MS = 30_000L
        const val CANT_WAIT_MS = 120_000L                  // 按了 🙅 沒選理由，2 分鐘後當「沒說理由」送
        const val FIRST_RUN_MAX_AGE_MS = 15 * 60_000L     // 第一次設定好：信箱裡的舊件（測試、早就做完的）不要全部跳出來

        fun start(ctx: Context, action: String = ACT_POKE) =
            ctx.startForegroundService(Intent(ctx, MailboxService::class.java).setAction(action))
    }

    private val wake = Object()
    private val sendLock = Object()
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
        // ⌚ 手機通知上回答 Claude 的問題（沒有錶、或錶沒接上時才會走到這裡）
        i.getStringExtra("ask_id")?.let { askId ->
            val ans = (i.getStringExtra("answer")
                ?: RemoteInput.getResultsFromIntent(i)?.getCharSequence(Notify.KEY_REASON)?.toString() ?: "").trim()
            if (ans.isEmpty()) return
            Store.addOutbox(this, JSONObject().put("path", "/talk/answer").put("ask_id", askId).put("answer", ans)
                .put("t_phone", System.currentTimeMillis()))
            Notify.sending(this, "talk-$askId", ans)
            thread(name = "chores-send") { try { flush() } catch (_: Exception) { } }
            return
        }
        val task = i.getStringExtra("task") ?: return
        val ans = i.getStringExtra("ans") ?: return
        val what = Store.textOf(this, task).removePrefix("🧺 ").ifEmpty { Store.pendingCant(this).optJSONObject(task)?.optString("what") ?: "" }
        if (ans == "cant_ask") {                      // 第一步：只按了 🙅，先問理由
            Store.putPendingCant(this, task, what)
            Notify.askReason(this, task, what)
            return
        }
        val reason = (i.getStringExtra("reason")
            ?: RemoteInput.getResultsFromIntent(i)?.getCharSequence(Notify.KEY_REASON)?.toString() ?: "").trim()
        if (ans == "cant") Store.takePendingCant(this, task)
        queue(task, ans, reason, what)
    }

    private fun queue(task: String, ans: String, reason: String, what: String) {
        Store.addOutbox(this, JSONObject().put("task", task).put("ans", ans).put("reason", reason)
            .put("later_min", if (ans == "later") 30 else 0).put("t_phone", System.currentTimeMillis()).put("what", what))
        Store.removeOpen(this, task)   // 晚點的那件，電腦到時間會再派一次
        Notify.sending(this, task, what)
        thread(name = "chores-send") { try { flush() } catch (_: Exception) { } }
    }

    /** 把排著的回答送出去；送到一個就跳一張「✅ 已送出」。長輪詢和按鈕兩邊都會叫，用鎖排隊。 */
    private fun flush(): Int = synchronized(sendLock) {
        val out = Store.outbox(this)
        var sent = 0
        try {
            for (k in 0 until out.length()) {
                val a = out.getJSONObject(k)
                val path = a.optString("path", "/chores/answer")
                Store.post(this, path, a)
                sent++
                if (path != "/chores/answer") { if (path == "/talk/answer") Notify.receipt(this, "talk-${a.optString("ask_id")}", "已回答：${a.optString("answer")}"); continue }
                val what = a.optString("what")
                Notify.receipt(this, a.getString("task"), when (a.getString("ans")) {
                    "done" -> "✅ 好了：$what"
                    "cant" -> "🙅 做不到：$what" + (a.optString("reason").takeIf { it.isNotEmpty() }?.let { "——「$it」" } ?: "（沒說理由）")
                    else -> "⏰ 30 分鐘後再叫你：$what"
                })
            }
        } finally {
            if (sent > 0) Store.dropOutbox(this, sent)
        }
        sent
    }

    private fun run() {
        while (true) {
            var ok = false
            try { ok = once() } catch (e: Exception) { Store.setStatus(this, "${now()} 連不上：${e.message?.take(40)}") }
            try {
                getSystemService(android.app.NotificationManager::class.java)
                    .notify(1, Notify.service(this, Store.status(this)))
            } catch (_: Exception) { }
            // 長輪詢本身就會等；正常就馬上再問。連不上才歇 30 秒（按鈕會叫醒它）。
            synchronized(wake) { try { wake.wait(if (ok) 500L else RETRY_MS) } catch (_: InterruptedException) { return } }
        }
    }

    /** 回 false＝還沒設定（歇 30 秒再看）。 */
    private fun once(): Boolean {
        if (!Store.configured(this)) { Store.setStatus(this, "還沒設定網址和鑰匙（打開 App 貼上）"); return false }
        // ⓪ 按了 🙅 卻沒選理由超過 2 分鐘 → 當「沒說理由」送
        val pc = Store.pendingCant(this)
        for (task in pc.keys().asSequence().toList()) {
            val v = pc.getJSONObject(task)
            if (System.currentTimeMillis() - v.optLong("t") > CANT_WAIT_MS) {
                Store.takePendingCant(this, task)
                queue(task, "cant", "", v.optString("what"))
            }
        }
        // ① 先送回答
        val sent = flush()
        // ② 再收新家務（長輪詢）
        val since = Store.since(this)
        val r = Store.get(this, "/chores/inbox?since=$since&wait=$WAIT_S", readMs = (WAIT_S + 15) * 1000)
        val items = r.getJSONArray("items")
        val serverNow = r.optLong("now", System.currentTimeMillis())
        var newest = since
        for (k in 0 until items.length()) {
            val it = items.getJSONObject(k)
            val id = it.getLong("id"); if (id <= since) continue
            newest = maxOf(newest, id)
            val task = it.getString("task")
            if (it.optString("type") == "talk") { talk(it); continue }
            if (it.optBoolean("cancel")) { Store.removeOpen(this, task); Store.takePendingCant(this, task); Notify.cancel(this, task); continue }
            if (since == 0L && serverNow - it.optLong("t_relay", id) > FIRST_RUN_MAX_AGE_MS) continue
            Store.putOpen(this, task, it.getString("text"), it.optInt("n", 1), it.optJSONArray("choices") ?: org.json.JSONArray())
            // ⌚ 有錶就叫醒錶（震、跳卡片、唸）；手機上的通知只留在手機，免得錶震兩次
            val onWatch = WearLink.sendCard(this, JSONObject().put("kind", "chore").put("task", task)
                .put("text", it.getString("text").removePrefix("🧺 ")).put("n", it.optInt("n", 1)).put("speak", true))
            Notify.show(this, task, it.getString("text"), it.optInt("n", 1), localOnly = onWatch)
        }
        if (newest == 0L) newest = serverNow   // 第一次、信箱是空的 → 從現在開始算
        if (newest != since) Store.setSince(this, newest)
        Store.setStatus(this, "${now()} 看過信箱" + (if (sent > 0) "，送出 $sent 個回答" else ""))
        return true
    }

    /** ⌚ 電腦上的阿寶／Claude 傳來的：回答、問題、通知。先給錶；沒有錶就給手機通知。 */
    private fun talk(it: JSONObject) {
        val card = JSONObject().put("kind", it.optString("kind")).put("text", it.optString("text"))
            .put("ask_id", it.optString("ask_id")).put("choices", it.optJSONArray("choices") ?: org.json.JSONArray())
            .put("speak", it.optBoolean("speak", true))
        if (!WearLink.sendCard(this, card)) Notify.talk(this, card)
    }

    private fun now() = SimpleDateFormat("HH:mm", Locale.getDefault()).format(Date())
}
