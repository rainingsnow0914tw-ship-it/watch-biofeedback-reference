package com.example.watchbridge.phone

import android.app.Notification
import android.content.Context
import android.service.notification.NotificationListenerService
import android.service.notification.StatusBarNotification
import android.util.Log
import org.json.JSONObject
import java.io.File

/**
 * 優惠過濾器：通知太多的時候，真正在意的會被淹沒。這裡只把「跟手錶有關的優惠」轉到錶上震一下，其他一律不理
 *（不刪、不改、不靜音手機的通知，只是不轉）。哪些要轉、來源怎麼認，在 DealPolicy。
 *
 * 去重：同一則（套件＋標題＋內文）24 小時內只轉一次。每次轉送記一行到 filesDir/優惠過濾.jsonl。
 * 權限：「讀取通知」要手動給，或用 adb：
 *   adb shell cmd notification allow_listener com.example.watchbridge/com.example.watchbridge.phone.DealWatcher
 * 停用：同一行把 allow_listener 換成 disallow_listener。
 */
class DealWatcher : NotificationListenerService() {

    override fun onNotificationPosted(sbn: StatusBarNotification) {
        // 這裡跑在主執行緒，而 Relay.sendToWatch 裡的 Tasks.await 在主執行緒會直接丟例外 →
        // 被 runCatching 吞掉，看起來只是「送到 0 台」。一律丟背景。
        Thread { runCatching { handle(sbn) }.onFailure { Log.w(TAG, "優惠過濾出錯", it) } }.start()
    }

    private fun handle(sbn: StatusBarNotification) {
        val ex = sbn.notification?.extras ?: return
        val title = ex.getCharSequence(Notification.EXTRA_TITLE)?.toString().orEmpty()
        val carrier = DealPolicy.Carrier(
            getString(R.string.deal_carrier_package), getString(R.string.deal_carrier_label), getString(R.string.deal_carrier_words))
        // 測試暗號：電腦用 adb 發一則標題開頭「阿寶測試優惠」的通知 → 當成三星商店發的，驗整條路（商店不會配合發測試通知）
        val pkg = if (sbn.packageName == "com.android.shell" && title.startsWith("阿寶測試優惠")) DealPolicy.STORE else (sbn.packageName ?: return)
        if (!DealPolicy.watched(pkg, carrier)) return
        val text = (ex.getCharSequence(Notification.EXTRA_BIG_TEXT) ?: ex.getCharSequence(Notification.EXTRA_TEXT))?.toString().orEmpty()
        val all = "$title $text"
        if (!DealPolicy.matches(pkg, all, carrier)) return
        val key = "$pkg|$title|$text".hashCode().toString()
        if (!firstTime(this, key)) return
        val who = DealPolicy.source(pkg, all, carrier)
        val brief = (if (title.isNotBlank()) title else text).take(40)
        val say = "🛍️ $who 有手錶相關的消息：$brief"
        val n = Relay.sendToWatch(applicationContext, say, speak = false, buzz = "strong")
        log(this, JSONObject().put("t", System.currentTimeMillis()).put("pkg", pkg).put("title", title.take(80))
            .put("text", text.take(160)).put("sent_nodes", n))
        Log.i(TAG, "優惠過濾 → 錶（$n）：$say")
    }

    companion object {
        private const val TAG = "WatchBridgePhone"

        private fun firstTime(ctx: Context, key: String): Boolean {
            val p = ctx.getSharedPreferences("deal_watcher", Context.MODE_PRIVATE)
            val now = System.currentTimeMillis()
            val last = p.getLong(key, 0L)
            if (now - last < 24 * 3600 * 1000L) return false
            p.edit().putLong(key, now).apply()
            return true
        }

        private fun log(ctx: Context, o: JSONObject) = runCatching {
            File(ctx.filesDir, "優惠過濾.jsonl").appendText(o.toString() + "\n", Charsets.UTF_8)
        }
    }
}
