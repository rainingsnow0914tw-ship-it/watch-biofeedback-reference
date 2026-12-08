package com.example.chores.wear

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Intent
import android.util.Log
import com.google.android.gms.wearable.MessageEvent
import com.google.android.gms.wearable.WearableListenerService
import org.json.JSONObject

/**
 * 手機叫醒錶：/card → 震、跳卡片（CardActivity）、唸出來；/ack → 告訴畫面「送到信箱了沒」。
 * ⚠ Galaxy Watch（Android 14）背景開畫面會被擋（BAL_BLOCK），連全螢幕通知都一樣；
 *   要先用 adb 授 SYSTEM_ALERT_WINDOW（README）。沒授的話卡片跳不出來，但震動和通知還是會到。
 */
class WatchListener : WearableListenerService() {
    override fun onCreate() { super.onCreate(); Voice.warm(this) }

    override fun onMessageReceived(e: MessageEvent) {
        val j = runCatching { JSONObject(String(e.data, Charsets.UTF_8)) }.getOrNull() ?: return
        when (e.path) {
            "/ack" -> Bus.ack(j)
            "/card" -> show(j)
        }
    }

    private fun show(card: JSONObject) {
        val kind = card.optString("kind")
        if (kind == "chore" || kind == "ask") Buzz.strong(this) else Buzz.soft(this)
        notify(card)   // 留一張通知：卡片跳不出來、或滑掉了，還找得到
        runCatching {
            startActivity(Intent(this, CardActivity::class.java).putExtra("card", card.toString())
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP))
        }.onFailure { Log.w(TAG, "卡片跳不出來（SYSTEM_ALERT_WINDOW 授了嗎？），只剩通知", it) }
    }

    private fun notify(card: JSONObject) = runCatching {
        val nm = getSystemService(NotificationManager::class.java)
        nm.createNotificationChannel(NotificationChannel("abao", "阿寶", NotificationManager.IMPORTANCE_HIGH).apply {
            setSound(null, null); enableVibration(false)   // 震動自己震（Buzz），不要系統再響一次
        })
        val open = PendingIntent.getActivity(this, card.toString().hashCode(),
            Intent(this, CardActivity::class.java).putExtra("card", card.toString()).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        val n = Notification.Builder(this, "abao")
            .setSmallIcon(android.R.drawable.ic_btn_speak_now)
            .setContentTitle(CardActivity.title(card.optString("kind")))
            .setContentText(card.optString("text"))
            .setStyle(Notification.BigTextStyle().bigText(card.optString("text")))
            .setContentIntent(open).setAutoCancel(true)
            .build()
        nm.notify(card.optString("ask_id").ifEmpty { card.optString("task") }.ifEmpty { card.optString("text") }.hashCode(), n)
    }
}
