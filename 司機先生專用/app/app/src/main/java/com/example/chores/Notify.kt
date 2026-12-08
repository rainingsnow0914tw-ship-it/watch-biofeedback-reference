package com.example.chores

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.RemoteInput
import android.content.Context
import android.content.Intent
import org.json.JSONArray

/**
 * 家務通知：✅ 好了／🙅 做不到（講理由）／⏰ 晚點。
 * 三星錶（Galaxy Watch）會把手機通知「鏡像」過去，按鈕跟回覆理由一起帶（Google〈Notifications on Wear OS〉）。
 * 所以錶上不用裝任何東西。按鈕接 Service（getForegroundService），不接 BroadcastReceiver——Google 文件說橋接的按鈕不能用 receiver。
 * ⚠ 錶上真的長這樣要親手試過才算；作者只在 Galaxy Watch 上試，別的錶沒試。
 */
object Notify {
    const val CH_TASK = "task"
    const val CH_SVC = "svc"
    const val KEY_REASON = "reason"

    fun channels(ctx: Context) {
        val nm = ctx.getSystemService(NotificationManager::class.java)
        nm.createNotificationChannel(NotificationChannel(CH_TASK, "家裡派的家務", NotificationManager.IMPORTANCE_HIGH).apply {
            description = "派給你的事：洗好了、該出門買東西、叫起床…"
            enableVibration(true); vibrationPattern = longArrayOf(0, 400, 200, 400)
        })
        nm.createNotificationChannel(NotificationChannel(CH_SVC, "信箱開著（可以關掉這個類別）", NotificationManager.IMPORTANCE_MIN))
    }

    fun id(task: String) = 1000 + (task.hashCode() and 0x7ffffff)

    private fun answerIntent(ctx: Context, task: String, ans: String, req: Int): PendingIntent {
        val i = Intent(ctx, MailboxService::class.java).setAction(MailboxService.ACT_ANSWER)
            .putExtra("task", task).putExtra("ans", ans)
        // 做不到那顆要收回覆文字 → MUTABLE；其他兩顆 IMMUTABLE
        val flag = if (ans == "cant") PendingIntent.FLAG_MUTABLE else PendingIntent.FLAG_IMMUTABLE
        return PendingIntent.getForegroundService(ctx, id(task) * 4 + req, i, flag or PendingIntent.FLAG_UPDATE_CURRENT)
    }

    fun show(ctx: Context, task: String, text: String, n: Int, choices: JSONArray) {
        val cs = (0 until choices.length()).map { choices.getString(it) }.toTypedArray<CharSequence>()
        val reason = RemoteInput.Builder(KEY_REASON).setLabel("為什麼做不到？（講或點一個）")
            .setChoices(cs).setAllowFreeFormInput(true).build()
        val done = Notification.Action.Builder(null, "✅ 好了", answerIntent(ctx, task, "done", 1)).build()
        val cant = Notification.Action.Builder(null, "🙅 做不到", answerIntent(ctx, task, "cant", 2))
            .addRemoteInput(reason).setAllowGeneratedReplies(false).build()
        val later = Notification.Action.Builder(null, "⏰ 晚點", answerIntent(ctx, task, "later", 3)).build()
        val open = PendingIntent.getActivity(ctx, 1, Intent(ctx, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE)
        val nb = Notification.Builder(ctx, CH_TASK)
            .setSmallIcon(android.R.drawable.ic_menu_agenda)
            .setContentTitle(if (n > 1) "第 $n 次提醒" else "派了一件事給你")
            .setContentText(text)
            .setStyle(Notification.BigTextStyle().bigText(text))
            .setCategory(Notification.CATEGORY_REMINDER)
            .setContentIntent(open)
            .setOnlyAlertOnce(false)          // 每次再叫都要震
            .setAutoCancel(false).setOngoing(false)
            .addAction(done).addAction(cant).addAction(later)
        ctx.getSystemService(NotificationManager::class.java).notify(id(task), nb.build())
    }

    /** 按完先換成「收到」，幾秒後自己消失（不換的話回覆理由那格會一直轉圈）。 */
    fun ack(ctx: Context, task: String, line: String) {
        val nb = Notification.Builder(ctx, CH_TASK)
            .setSmallIcon(android.R.drawable.ic_menu_agenda)
            .setContentTitle("收到了 💜").setContentText(line)
            .setOnlyAlertOnce(true).setTimeoutAfter(8_000).setAutoCancel(true)
        ctx.getSystemService(NotificationManager::class.java).notify(id(task), nb.build())
    }

    fun cancel(ctx: Context, task: String) = ctx.getSystemService(NotificationManager::class.java).cancel(id(task))

    fun service(ctx: Context, line: String): Notification =
        Notification.Builder(ctx, CH_SVC)
            .setSmallIcon(android.R.drawable.ic_menu_agenda)
            .setContentTitle("家務信箱開著").setContentText(line)
            .setContentIntent(PendingIntent.getActivity(ctx, 2, Intent(ctx, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE))
            .build()
}
