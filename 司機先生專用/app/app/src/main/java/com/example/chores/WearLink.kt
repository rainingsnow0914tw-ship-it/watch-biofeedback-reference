package com.example.chores

import android.content.Context
import android.util.Log
import com.google.android.gms.tasks.Tasks
import com.google.android.gms.wearable.MessageEvent
import com.google.android.gms.wearable.Wearable
import com.google.android.gms.wearable.WearableListenerService
import org.json.JSONObject
import java.util.concurrent.TimeUnit

/**
 * ⌚ 手機 ⇄ 錶（Google Wear 資料層的 MessageClient）。
 * 為什麼經過手機：錶 App 不用整天連網（耗電）；手機的信箱本來就整天開著，有東西才「叫醒」錶。
 *   手機 → 錶  /card        {kind: reply|ask|note|chore, text, ask_id?, choices?, task?, n?, speak}
 *   錶 → 手機  /talk/say    {text, t}          他對錶講的一句 → 信箱 /talk/say
 *              /talk/answer {ask_id, answer, t} 他回答 Claude 的問題 → 信箱 /talk/answer
 *              /chore/answer {task, ans, reason, t} 家務 ✅🙅⏰ → 信箱 /chores/answer
 *   手機 → 錶  /ack         {ok, what, err}    送到信箱了沒（錶上顯示「阿寶在查…」或「沒送出去」）
 * 錶跟手機的 App 要同一個 applicationId、同一把簽名，資料層才會通（同一台電腦編的 debug 版就是同一把）。
 */
object WearLink {
    const val TAG = "Chores"
    const val CARD = "/card"
    const val SAY = "/talk/say"
    const val ANSWER = "/talk/answer"
    const val CHORE = "/chore/answer"
    const val ACK = "/ack"

    /** 送一張卡到錶。回 true＝至少一支錶收下了。在背景執行緒呼叫。 */
    fun sendCard(ctx: Context, card: JSONObject): Boolean = runCatching {
        val nodes = Tasks.await(Wearable.getNodeClient(ctx).connectedNodes, 5, TimeUnit.SECONDS)
        var any = false
        for (n in nodes) {
            runCatching {
                Tasks.await(Wearable.getMessageClient(ctx).sendMessage(n.id, CARD, card.toString().toByteArray(Charsets.UTF_8)), 5, TimeUnit.SECONDS)
                any = true
            }.onFailure { Log.w(TAG, "卡片送不到錶 ${n.displayName}", it) }
        }
        any
    }.getOrDefault(false)

    fun ack(ctx: Context, node: String, ok: Boolean, what: String, err: String = "") = runCatching {
        Wearable.getMessageClient(ctx).sendMessage(node, ACK,
            JSONObject().put("ok", ok).put("what", what).put("err", err).toString().toByteArray(Charsets.UTF_8))
    }
}

/** 錶傳來的：先直接送信箱；送不出去就排進 outbox，信箱服務會一直重送。 */
class PhoneListener : WearableListenerService() {
    override fun onMessageReceived(e: MessageEvent) {
        val j = runCatching { JSONObject(String(e.data, Charsets.UTF_8)) }.getOrNull() ?: return
        val t = j.optLong("t", System.currentTimeMillis())
        val (path, body, what) = when (e.path) {
            WearLink.SAY -> Triple("/talk/say", JSONObject().put("text", j.optString("text")).put("t_phone", t), "say")
            WearLink.ANSWER -> Triple("/talk/answer", JSONObject().put("ask_id", j.optString("ask_id"))
                .put("answer", j.optString("answer")).put("t_phone", t), "answer")
            WearLink.CHORE -> {
                val task = j.optString("task")
                Store.removeOpen(this, task); Store.takePendingCant(this, task); Notify.cancel(this, task)
                Triple("/chores/answer", JSONObject().put("task", task).put("ans", j.optString("ans"))
                    .put("reason", j.optString("reason")).put("later_min", if (j.optString("ans") == "later") 30 else 0)
                    .put("t_phone", t), "chore")
            }
            else -> return
        }
        if (!Store.configured(this)) { WearLink.ack(this, e.sourceNodeId, false, what, "手機 App 還沒設定信箱"); return }
        val ok = runCatching { Store.post(this, path, body); true }.getOrElse {
            Store.addOutbox(this, JSONObject(body.toString()).put("path", path))
            Log.w(WearLink.TAG, "送信箱失敗，排著重送：$path", it); false
        }
        WearLink.ack(this, e.sourceNodeId, ok, what, if (ok) "" else "手機連不到信箱，等一下會自己重送")
        if (!ok) runCatching { MailboxService.start(this) }
    }
}
