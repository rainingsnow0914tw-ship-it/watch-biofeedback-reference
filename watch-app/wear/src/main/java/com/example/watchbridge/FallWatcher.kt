package com.example.watchbridge

import android.service.notification.NotificationListenerService
import android.service.notification.StatusBarNotification
import android.util.Log

/**
 * 監聽手錶上的通知，目標是拿到三星原生的跌倒偵測。
 *
 * 為什麼走通知這條路：跌倒偵測／SOS 是 `com.samsung.android.watch.safety_assistance` 做的，它有自己的通知頻道，
 *   而手錶允許第三方監聽通知。通知是**推播不是輪詢**，系統直接回呼，延遲是毫秒級 —— 只要它發，這裡就是即時拿到。
 *
 * ⚠️ **但「跌倒時它到底會不會發那則通知」，只有真的摔一次才知道，而那個測試還沒做。**
 *    所以這一支目前的價值是「收集證據」，不是「已經能偵測跌倒」。不要因為程式碼存在就以為功能成立。
 *
 * 授權：手錶上那個設定頁很難找，用 adb。恢復原廠或重新配對之後要重下一次：
 *     adb shell cmd notification allow_listener com.example.watchbridge/com.example.watchbridge.FallWatcher
 */
class FallWatcher : NotificationListenerService() {

    override fun onListenerConnected() {
        Log.i(TAG, "通知監聽已連上")
        SamsungSensors.onRecord?.invoke("fall_watcher") { put("state", "connected") }
    }

    override fun onListenerDisconnected() {
        // ⚠ 這一筆很重要。監聽器被系統斷開之後**不會自己回來**，
        //   而斷開的時候畫面上什麼都看不到 —— 又是一個靜默失敗。
        Log.w(TAG, "通知監聽斷開了")
        SamsungSensors.onRecord?.invoke("fall_watcher") { put("state", "disconnected") }
    }

    override fun onNotificationPosted(sbn: StatusBarNotification) {
        val pkg = sbn.packageName ?: return

        // 只記「可能跟緊急有關」的，不然一天幾百則通知會把資料檔灌爆。
        // ⚠ 寧可寬一點 —— 現階段的目的是**搞清楚跌倒到底會發什麼**，
        //   而不是精準過濾。等實測看到真正的那則長什麼樣再收窄。
        // ⚠ **測試階段全部記**，不照白名單丟，理由是一次真實的失敗：
        //
        //   戴的人按「震了」（錶莫名震了一下）按過好幾次，事後去對通知，大部分都對不上。
        //   但那不代表沒有通知，**是代表發通知的那個 App 不在白名單裡，程式根本沒看。**
        //   這一段的目的就是搞清楚「人感覺到的」跟「系統做的」對不對得上，
        //   結果用一份猜出來的白名單，先把大部分證據丟掉了。
        //
        //   成本算過：通知一天大約幾十到幾百則，每則記幾十 bytes，
        //   跟一天好幾萬筆的心跳間隔比，是零頭。
        //
        //   ⚠ 隱私：訊息類 App 的標題和內文**都不記**（見下）。
        val interesting = INTERESTING.any { pkg.contains(it, ignoreCase = true) }
        // 全收；等找出「是誰在震」之後，再改成 false、收窄回 INTERESTING。
        val shadowMode = true

        val ex = sbn.notification?.extras
        val title = ex?.getCharSequence("android.title")?.toString().orEmpty()
        // ⚠ 內文只在「緊急類」才記。別人傳來的訊息內容不該進我們的資料檔 ——
        //   這裡要的是「有沒有東西在震」，不是「誰說了什麼」。
        //   非緊急類只留套件名、標題長度與時間，那已經足夠做時間對照。
        val text = if (interesting)
            ex?.getCharSequence("android.text")?.toString().orEmpty() else ""

        // 系統日誌只印緊急類的。以前這一行在判斷之前，每一則通知的標題都會被印進日誌，
        //   跟上面「非緊急類不記標題」說的相反：資料檔沒記，日誌卻記了。
        if (interesting) Log.w(TAG, "緊急類通知：$pkg / $title / $text")

        if (!interesting && !shadowMode) return

        SamsungSensors.onRecord?.invoke("notif") {
            put("pkg", pkg)
            // 非緊急類不記標題原文，只記長度 —— 時間對照用不到內容
            put("title", if (interesting) title else "(${title.length}字)")
            put("watched", interesting)
            put("text", text)
            put("channel", sbn.notification?.channelId ?: "")
            // ⚠ 用系統給的 postTime，不要用「我收到的當下」。
            //   要量「跌倒到我收到隔了多久」，兩個時間都必須是真的。
            put("post_t", sbn.postTime)
        }

        // ⚠⚠ **這裡本來會直接放 T-3 火警震動，已經關掉。**
        //
        //   原本的邏輯是「看到 safety_assistance 的通知就震」。**那太天真了。**
        //   實測後果：戴著的人被無緣無故震了好多次，還分不出來是提醒、還是錶壞了。
        //
        //   真相：`safety_assistance` **會例行發標題 "SOS"、內文空白的通知**
        //   （importance 只有 LOW）。那八成是「SOS 功能已啟用」
        //   的常駐指示，跟有沒有人跌倒完全無關。
        //
        //   **而「真的跌倒」的那則通知長什麼樣，到現在還沒有人看過** ——
        //   要做完假摔測試、看到真的那一則，才有辦法分辨。
        //
        //   在那之前，正確的行為是：**只記錄，不動作。**
        //   一個會為了常駐指示放火警的警報器，比沒有警報器更糟 ——
        //   它會在真的出事之前，先把人訓練成忽略它。
        //
        //   要恢復動作的條件（三個都要）：
        //     ① 做過假摔測試，看到真的跌倒通知
        //     ② 能用 title / text / channel 把它跟這些常駐 SOS 分開
        //     ③ 那個判別式先只記錄不動作地跑過一段時間，確認不會誤觸
        if (pkg.contains("safety_assistance", ignoreCase = true)) {
            Log.w(TAG, "三星 SOS 通知（title=$title）—— **只記錄，不震**，" +
                "因為還分不出這是常駐指示還是真的跌倒")
        }
    }

    companion object {
        const val TAG = "WatchBridge"

        /**
         * 會被記錄下來的套件關鍵字。
         *
         * safety_assistance 是主角；其他幾個放進來是因為**還不確定
         * 跌倒的通知是從哪一個套件出來的** —— 有可能是 shealth、
         * 也有可能是系統的 emergency 元件。實測之後再收窄。
         */
        private val INTERESTING = listOf(
            "safety_assistance",
            "emergency",
            "shealth",
            "safetyhub",
            "sos",
        )
    }
}
