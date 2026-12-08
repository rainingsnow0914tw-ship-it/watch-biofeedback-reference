package com.example.chores

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.RemoteInput
import android.content.Context
import android.content.Intent

/**
 * 家務通知：✅ 好了／🙅 做不到／⏰ 晚點。三星錶會把手機通知鏡像過去，按鈕一起帶，錶上不用裝東西。
 * 按鈕接 Service（getForegroundService），不接 BroadcastReceiver——鏡像到錶上的按鈕不能用 receiver。
 *
 * 2026-12-09 第一位路人實測後改的（卡住紀錄表）：
 *  · 三星只進通知欄、不跳出來（log：no Heads up : edgelighting enabled app）→ 加全螢幕卡片（TaskActivity）、
 *    換一個震比較久的頻道（Android 的頻道建好後就改不了震動，只能開新的）。另外要請他把「通知彈出樣式」設成「詳細」（README）。
 *  · 錶上按 🙅 跳出系統的建議回覆，他點了「好的」→ 電腦收到「做不到——『好的』」，意思顛倒。
 *    → 全部通知關掉系統建議（setAllowSystemGeneratedContextualActions(false)）；🙅 改兩步：先按 🙅，再選理由或自己講。
 *  · 按 ✅ 之後錶上什麼都沒有 → 回答真的送到信箱之後，跳一張會震一下的「✅ 已送出」。
 */
object Notify {
    const val CH_TASK = "task2"          // 舊的 "task" 頻道震動太弱，刪掉換這個
    const val CH_RECEIPT = "receipt"
    const val CH_SVC = "svc"
    const val KEY_REASON = "reason"
    val REASONS = listOf("在忙，晚點做", "東西沒了")   // 錶上一張通知最多好按三顆，第三顆是「🎤 自己講」
    private val BUZZ = longArrayOf(0, 700, 250, 700, 250, 700)

    fun channels(ctx: Context) {
        val nm = ctx.getSystemService(NotificationManager::class.java)
        nm.deleteNotificationChannel("task")
        nm.createNotificationChannel(NotificationChannel(CH_TASK, "派給你的家務", NotificationManager.IMPORTANCE_HIGH).apply {
            description = "派給你的事：洗好了、該出門買東西、叫起床…（會跳出來、震三下）"
            enableVibration(true); vibrationPattern = BUZZ
            lockscreenVisibility = Notification.VISIBILITY_PUBLIC
        })
        nm.createNotificationChannel(NotificationChannel(CH_RECEIPT, "已送出的回條", NotificationManager.IMPORTANCE_DEFAULT).apply {
            description = "你按了之後，確定送到了會震一下"
            enableVibration(true); vibrationPattern = longArrayOf(0, 150)
        })
        nm.createNotificationChannel(NotificationChannel(CH_SVC, "信箱開著（可以關掉這個類別）", NotificationManager.IMPORTANCE_MIN))
    }

    fun id(task: String) = 1000 + (task.hashCode() and 0x7ffffff)

    fun serviceIntent(ctx: Context, task: String, ans: String, reason: String? = null): Intent =
        Intent(ctx, MailboxService::class.java).setAction(MailboxService.ACT_ANSWER)
            .putExtra("task", task).putExtra("ans", ans).apply { if (reason != null) putExtra("reason", reason) }

    private fun pi(ctx: Context, i: Intent, req: Int, mutable: Boolean = false): PendingIntent =
        PendingIntent.getForegroundService(ctx, req, i,
            (if (mutable) PendingIntent.FLAG_MUTABLE else PendingIntent.FLAG_IMMUTABLE) or PendingIntent.FLAG_UPDATE_CURRENT)

    private fun base(ctx: Context, ch: String) = Notification.Builder(ctx, ch)
        .setSmallIcon(android.R.drawable.ic_menu_agenda)
        .setAllowSystemGeneratedContextualActions(false)     // 不要系統自己加「好的」「謝謝」這種建議

    /** 新家務：會跳出來（全螢幕卡片／彈出）、震三下，三顆鈕。 */
    fun show(ctx: Context, task: String, text: String, n: Int, localOnly: Boolean = false) {
        val k = id(task) * 8
        val done = Notification.Action.Builder(null, "✅ 好了", pi(ctx, serviceIntent(ctx, task, "done"), k + 1)).build()
        val cant = Notification.Action.Builder(null, "🙅 做不到", pi(ctx, serviceIntent(ctx, task, "cant_ask"), k + 2)).build()
        val later = Notification.Action.Builder(null, "⏰ 晚點", pi(ctx, serviceIntent(ctx, task, "later"), k + 3)).build()
        val card = PendingIntent.getActivity(ctx, k + 4,
            Intent(ctx, TaskActivity::class.java).putExtra("task", task).putExtra("text", text).putExtra("n", n)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        val nb = base(ctx, CH_TASK)
            .setContentTitle(if (n > 1) "🧺 第 $n 次提醒" else "🧺 派了一件事給你")
            .setContentText(text)
            .setStyle(Notification.BigTextStyle().bigText(text))
            .setCategory(Notification.CATEGORY_REMINDER)
            .setVisibility(Notification.VISIBILITY_PUBLIC)
            .setContentIntent(card)
            .setFullScreenIntent(card, true)    // 螢幕關著／鎖著 → 直接亮起來顯示大卡片；用著手機 → 跳出來
            .setOnlyAlertOnce(false)            // 每次再叫都要震
            .setAutoCancel(false)
            .setLocalOnly(localOnly)            // 錶上已經有我們自己的大卡片 → 這張不要再鏡像過去
            .addAction(done).addAction(cant).addAction(later)
        ctx.getSystemService(NotificationManager::class.java).notify(id(task), nb.build())
    }

    /** 按了 🙅 之後的第二張：選理由，或自己講（語音／打字）。不給系統建議回覆，免得「好的」變成理由。 */
    fun askReason(ctx: Context, task: String, what: String) {
        val k = id(task) * 8
        val acts = REASONS.mapIndexed { i, r ->
            Notification.Action.Builder(null, r, pi(ctx, serviceIntent(ctx, task, "cant", r), k + 5 + i)).build()
        }
        val speak = Notification.Action.Builder(null, "🎤 自己講",
            pi(ctx, serviceIntent(ctx, task, "cant"), k + 7, mutable = true))
            .addRemoteInput(RemoteInput.Builder(KEY_REASON).setLabel("為什麼做不到？").setAllowFreeFormInput(true).build())
            .setAllowGeneratedReplies(false)
            .build()
        val nb = base(ctx, CH_TASK)
            .setContentTitle("🙅 為什麼做不到？")
            .setContentText("$what（2 分鐘沒選就當沒說理由）")
            .setOnlyAlertOnce(true)
            .setTimeoutAfter(MailboxService.CANT_WAIT_MS + 30_000)
            .addAction(acts[0]).addAction(acts[1]).addAction(speak)
        ctx.getSystemService(NotificationManager::class.java).notify(id(task), nb.build())
    }

    /** 按下去當下：先換成「送出中…」（不換的話回覆那格會一直轉圈）。 */
    fun sending(ctx: Context, task: String, line: String) {
        val nb = base(ctx, CH_RECEIPT).setContentTitle("送出中…").setContentText(line)
            .setOnlyAlertOnce(true).setTimeoutAfter(60_000).setAutoCancel(true)
        ctx.getSystemService(NotificationManager::class.java).notify(id(task), nb.build())
    }

    /** 確定送到信箱了：震一下、留 20 秒。錶上也看得到。 */
    fun receipt(ctx: Context, task: String, line: String) {
        val nb = base(ctx, CH_RECEIPT).setContentTitle("已送出 💜").setContentText(line)
            .setOnlyAlertOnce(false).setTimeoutAfter(20_000).setAutoCancel(true)
        ctx.getSystemService(NotificationManager::class.java).notify(id(task), nb.build())
    }

    /** ⌚ 沒有錶（或錶沒接上）時，電腦阿寶的回答／Claude 的問題就放手機通知。問題的選項變成按鈕，也可以打字。 */
    fun talk(ctx: Context, card: org.json.JSONObject) {
        val askId = card.optString("ask_id")
        val tag = if (askId.isNotEmpty()) "talk-$askId" else "talk-${System.currentTimeMillis()}"
        val nb = base(ctx, CH_TASK)
            .setContentTitle(when (card.optString("kind")) { "ask" -> "⌚ Claude 問你"; "note" -> "⌚ 阿寶"; else -> "⌚ 阿寶回你" })
            .setContentText(card.optString("text"))
            .setStyle(Notification.BigTextStyle().bigText(card.optString("text")))
            .setAutoCancel(true)
        if (card.optString("kind") == "ask" && askId.isNotEmpty()) {
            val ch = card.optJSONArray("choices") ?: org.json.JSONArray()
            for (i in 0 until minOf(ch.length(), 2)) {
                val label = ch.getString(i)
                nb.addAction(Notification.Action.Builder(null, label, pi(ctx,
                    Intent(ctx, MailboxService::class.java).setAction(MailboxService.ACT_ANSWER).putExtra("ask_id", askId).putExtra("answer", label),
                    id(tag) * 8 + 1 + i)).build())
            }
            nb.addAction(Notification.Action.Builder(null, "🎤 講",
                pi(ctx, Intent(ctx, MailboxService::class.java).setAction(MailboxService.ACT_ANSWER).putExtra("ask_id", askId), id(tag) * 8 + 5, mutable = true))
                .addRemoteInput(RemoteInput.Builder(KEY_REASON).setLabel("回答 Claude").setAllowFreeFormInput(true).build())
                .setAllowGeneratedReplies(false).build())
        }
        ctx.getSystemService(NotificationManager::class.java).notify(id(tag), nb.build())
    }

    fun cancel(ctx: Context, task: String) = ctx.getSystemService(NotificationManager::class.java).cancel(id(task))

    fun service(ctx: Context, line: String): Notification =
        Notification.Builder(ctx, CH_SVC)
            .setSmallIcon(android.R.drawable.ic_menu_agenda)
            .setContentTitle("家務信箱開著").setContentText(line)
            .setContentIntent(PendingIntent.getActivity(ctx, 2, Intent(ctx, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE))
            .build()
}
