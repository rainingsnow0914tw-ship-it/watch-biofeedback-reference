package com.example.watchbridge.phone

import android.app.Notification
import android.content.Context
import android.service.notification.NotificationListenerService
import android.service.notification.StatusBarNotification
import android.util.Log
import org.json.JSONObject
import java.io.File


class DealWatcher : NotificationListenerService() {

    override fun onNotificationPosted(sbn: StatusBarNotification) {
        // 10-30 實測：這裡跑在主執行緒，Relay.sendToWatch 裡的 Tasks.await 在主執行緒會直接丟例外 → 被吞成「送到 0 台」。一律丟背景。
        Thread { runCatching { handle(sbn) }.onFailure { Log.w(TAG, "優惠過濾出錯", it) } }.start()
    }

    private fun handle(sbn: StatusBarNotification) {
        val ex = sbn.notification?.extras ?: return
        val title = ex.getCharSequence(Notification.EXTRA_TITLE)?.toString().orEmpty()
        // 測試暗號：電腦用 adb 發一則標題開頭「小橘測試優惠」的通知 → 當成 CTM 驗整條路（CTM 不會配合發測試通知）
        val pkg = if (sbn.packageName == "com.android.shell" && title.startsWith("小橘測試優惠")) "com.ctm" else (sbn.packageName ?: return)
        if (pkg !in WATCHED) return
        val text = (ex.getCharSequence(Notification.EXTRA_BIG_TEXT) ?: ex.getCharSequence(Notification.EXTRA_TEXT))?.toString().orEmpty()
        val all = "$title $text"
        if (!matches(pkg, all)) return
        val key = "$pkg|$title|$text".hashCode().toString()
        if (!firstTime(this, key)) return
        val who = when (pkg) {
            "com.ctm" -> "CTM"
            "com.facebook.katana" -> if (all.contains("CTM", true) || all.contains("本地電訊")) "CTM 臉書" else "三星臉書"
            else -> "三星"
        }
        val brief = (if (title.isNotBlank()) title else text).take(40)
        val say = "🛍️ 妳，$who 有手錶相關的消息：$brief"
        val n = Relay.sendToWatch(applicationContext, say, speak = false, buzz = "strong")
        log(this, JSONObject().put("t", System.currentTimeMillis()).put("pkg", pkg).put("title", title.take(80))
            .put("text", text.take(160)).put("sent_nodes", n))
        Log.i(TAG, "優惠過濾 → 錶（$n）：$say")
    }

    companion object {
        private const val TAG = "WatchBridgePhone"
        val WATCHED = setOf(
            "com.ctm",                              // CTM Buddy
            "com.facebook.katana",                  // Facebook（只收提到 CTM／三星的）
            "com.sec.android.app.samsungapps",      // Galaxy Store
            "com.samsung.android.voc",              // Samsung Members
            "com.samsung.ecomm.global",             // Shop Samsung
        )
        private val WATCH_WORDS = listOf("手錶", "手表", "智能錶", "智能手錶", "智慧手錶", "穿戴", "Watch", "watch", "WATCH", "Ultra", "ULTRA", "ultra")
        private val FB_SOURCE = listOf("CTM", "ctm", "本地電訊", "Samsung", "三星")

        fun matches(pkg: String, all: String): Boolean {
            if (WATCH_WORDS.none { all.contains(it) }) return false
            if (pkg == "com.facebook.katana" && FB_SOURCE.none { all.contains(it) }) return false
            return true
        }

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
