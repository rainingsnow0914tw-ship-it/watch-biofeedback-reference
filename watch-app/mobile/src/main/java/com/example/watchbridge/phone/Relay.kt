package com.example.watchbridge.phone

import android.content.Context
import android.util.Log
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL
import kotlin.concurrent.thread

/**
 * 雲端中轉站：人在外面時，手機跟家裡電腦之間的那座橋。
 *
 * 在家：電腦走 Wi-Fi 直接問這支 App（/said、/say），快。
 * 在外面：電腦找不到手機了，兩邊都改成「往外打」同一個網址：
 *   錶說一句 → 這裡 POST /said 到中轉站 → 電腦拿去想 → 電腦 POST /say 到中轉站 → 這裡 GET /say 拿回來 → 轉給錶。
 *
 * 為什麼不用 VPN 把手機接回家裡網路：Android 一次只能開一個 VPN，已經在用別的 VPN 的手機就接不了；中轉站不佔那個位子。
 *
 * 省電：剛講過話的 10 分鐘內每 2 秒去拿一次，剛送出一句話的 30 秒內每 1 秒一次；平常每 60 秒一次
 *   （電腦主動傳來的卡最多晚一分鐘）。
 * 設定：電腦在家時 POST /relay_config {url, token} 寫進來，不寫死在程式裡。沒設定就完全不連。
 *
 * ⚠ 設定了中轉站之後，手機會每 5 分鐘把身體現況送上去：心率、皮膚溫度、動作量、
 *   正在用的 App（有給使用情況權限才有）、手機的位置（有給定位權限才有，小數四位，大約十公尺）。
 *   目的是電腦關機時雲端的腦也看得到。這些會離開你的手機；不想要就不要設定中轉站。
 */
object Relay {
    private const val TAG = "WatchBridgePhone"
    private const val PREF = "relay"
    private const val ACTIVE_MS = 10 * 60_000L
    private const val FAST_MS = 2_000L   // 對話中每 2 秒問一次；再慢，一來一回會覺得在等
    private const val SLOW_MS = 60_000L

    @Volatile private var lastSaidAt = 0L
    @Volatile private var burstUntil = 0L   // 剛送出一句話 → 30 秒內每 1 秒問（回話多半在幾秒後就到）
    @Volatile private var running = false
    private const val BURST_MS = 1_000L
    private const val BURST_WINDOW_MS = 30_000L

    fun configured(ctx: Context): Boolean = url(ctx).isNotBlank() && token(ctx).isNotBlank()
    fun url(ctx: Context): String = ctx.getSharedPreferences(PREF, Context.MODE_PRIVATE).getString("url", "").orEmpty().trimEnd('/')
    fun token(ctx: Context): String = ctx.getSharedPreferences(PREF, Context.MODE_PRIVATE).getString("token", "").orEmpty()
    private fun sinceId(ctx: Context): Long = ctx.getSharedPreferences(PREF, Context.MODE_PRIVATE).getLong("since", 0L)
    private fun setSince(ctx: Context, v: Long) = ctx.getSharedPreferences(PREF, Context.MODE_PRIVATE).edit().putLong("since", v).apply()

    fun configure(ctx: Context, url: String, token: String) {
        ctx.getSharedPreferences(PREF, Context.MODE_PRIVATE).edit()
            .putString("url", url.trim().trimEnd('/')).putString("token", token.trim()).apply()
        Log.i(TAG, "中轉站設定好了：${url.trim()}")
        start(ctx)
    }

    // 送不出去的話先留著排隊：剛出門時行動網路斷斷續續，POST 一次失敗就丟的話，雲端根本不會知道有這句。
    private val outbox = java.util.concurrent.ConcurrentLinkedQueue<JSONObject>()
    private const val OUTBOX_MAX = 50
    @Volatile private var lastOfflineCardAt = 0L

    /** 剛在錶上說了話：送一份到中轉站（電腦在家時用不到，但送很便宜），並進入 10 分鐘的快輪詢。 */
    fun onSaid(ctx: Context, text: String, tWatch: Long, node: String?) {
        lastSaidAt = System.currentTimeMillis()
        burstUntil = lastSaidAt + BURST_WINDOW_MS
        if (!configured(ctx)) return
        outbox.add(JSONObject().put("text", text).put("t_watch", tWatch).put("node", node).put("queued_at", lastSaidAt))
        while (outbox.size > OUTBOX_MAX) outbox.poll()
        thread(isDaemon = true) { flushOutbox(ctx) }
        thread(isDaemon = true) {
            pushBody(ctx, force = true)   // 一開口就補一份身體現況（另一條線，不拖慢那句話）
            freshenBody(ctx)              // 再叫錶立刻送一輪，拿到新的再補送一份
        }
    }

    // ── 身體現況送雲端：電腦關機時，雲端的備用腦才看得到心率／皮膚溫 ──
    @Volatile private var lastBodyAt = 0L
    @Volatile private var lastKickAt = 0L

    /**
     * 錶每 10 分鐘才送一輪資料給手機，所以雲端看到的永遠是 0～10 分鐘前的。
     * 使用者一開口就叫錶「現在送」（send_now，走藍牙、不靠網路），等手機上的檔案真的變新了再補送一份。
     * 一分鐘內只叫一次：對話時常常連講好幾句。
     */
    private fun freshenBody(ctx: Context) {
        val now = System.currentTimeMillis()
        if (now - lastKickAt < 60_000L) return
        lastKickAt = now
        // 人不在家裡 Wi-Fi 才主動要一次新的定位（另一條線，跟下面叫錶送資料同時進行，不多等）。
        //   平常不開 GPS：系統現成的「最近一次位置」夠用；只有在車上、而且沒有別的 App 在定位時，它會一直是舊的。
        val locThread = Thread {
            runCatching {
                if (!PhoneContext.snapshot(ctx).optBoolean("home")) {
                    val t0 = System.currentTimeMillis()
                    val ok = BodyNow.freshLocation(ctx)
                    Log.i(TAG, "開口抓定位：拿到新的=$ok（${System.currentTimeMillis() - t0} ms）")
                }
            }
        }.also { it.isDaemon = true; it.start() }
        val dir = java.io.File(ctx.filesDir, "手錶資料")
        fun newest(): Long = dir.listFiles().orEmpty().filter { it.name.endsWith(".jsonl") }.maxOfOrNull { it.lastModified() } ?: 0L
        val before = newest()
        val r = runCatching { WatchDiag.ask(ctx, "send_now") }.getOrNull()
        var landed = false
        for (i in 0 until 20) {                       // 最多再等 10 秒
            if (newest() > before) { landed = true; break }
            try { Thread.sleep(500) } catch (_: InterruptedException) { return }
        }
        if (landed) try { Thread.sleep(600) } catch (_: InterruptedException) { return }   // 讓這一輪寫完
        Log.i(TAG, "開口叫錶立刻送：回覆=${r?.optBoolean("ok")} 新資料落地=$landed（${System.currentTimeMillis() - now} ms）")
        runCatching { locThread.join(maxOf(0L, 9000L - (System.currentTimeMillis() - now))) }   // 定位最多再等到開口後第 9 秒
        pushBody(ctx, force = true)
    }
    private const val BODY_EVERY_MS = 5 * 60_000L

    fun pushBody(ctx: Context, force: Boolean = false) {
        if (!configured(ctx)) return
        val now = System.currentTimeMillis()
        if (!force && now - lastBodyAt < BODY_EVERY_MS) return
        lastBodyAt = now
        runCatching { post(ctx, "/body", BodyNow.snapshot(ctx)) }
            .onFailure {
                lastBodyAt = now - BODY_EVERY_MS + 60_000L   // 送不到：一分鐘後再試
                Log.w(TAG, "中轉站 /body 送不到：${it.message}")
            }
    }

    /** 把留著的話依序送上中轉站；送失敗就停（下一個輪詢 tick 再試，爆衝模式每 1 秒一次）。 */
    @Synchronized
    private fun flushOutbox(ctx: Context) {
        while (true) {
            val item = outbox.peek() ?: return
            if (System.currentTimeMillis() - item.optLong("queued_at") > 30 * 60_000L) { outbox.poll(); continue }   // 半小時前的話不送了
            try {
                post(ctx, "/said", item)
                outbox.poll()
                Log.i(TAG, "中轉站 /said 送出（剩 ${outbox.size}）：${item.optString("text").take(30)}")
            } catch (e: Exception) {
                Log.w(TAG, "中轉站 /said 送不到（留著重試，剩 ${outbox.size}）：${e.message}")
                burstUntil = System.currentTimeMillis() + BURST_WINDOW_MS   // 有話沒送出去就保持每秒重試
                // 網路還沒接上的時候，錶上什麼都沒有，人只能猜是不是壞了，然後一直重講。
                //   出門在外（不在家裡 Wi-Fi）、這句已經卡 8 秒以上 → 錶上先跳一張卡（只震不唸），3 分鐘內不重複。
                //   在家不跳：在家是電腦走 Wi-Fi 直接來拿，雲端這條送不到不影響回話。
                val nowMs = System.currentTimeMillis()
                if (nowMs - item.optLong("queued_at") > 8_000L && nowMs - lastOfflineCardAt > 3 * 60_000L
                    && runCatching { !PhoneContext.isHome(ctx) }.getOrDefault(false)) {
                    lastOfflineCardAt = nowMs
                    thread(isDaemon = true) {
                        runCatching { sendToWatch(ctx, "📵 網路還沒接上，妳剛說的我留著，一接上就回妳", false) }
                        Log.i(TAG, "斷網卡已送到錶")
                    }
                }
                return
            }
        }
    }

    /** 常駐輪詢：去中轉站拿阿寶的話，轉給錶。BridgeServer.onCreate 叫一次即可（重複叫不會開第二條）。 */
    @Synchronized
    fun start(ctx: Context) {
        if (running) return
        running = true
        val app = ctx.applicationContext
        thread(isDaemon = true, name = "relay-poll") {
            while (true) {
                if (configured(app)) {
                    if (outbox.isNotEmpty()) flushOutbox(app)   // 先把沒送出去的話補送
                    runCatching { pollOnce(app) }.onFailure { Log.w(TAG, "中轉站 /say 拿不到：${it.message}") }
                    pushBody(app)   // 每 5 分鐘一份（裡面自己擋）
                }
                // 「問之前」就決定睡多久的話，剛拿到話那一輪也會照慢的睡（實測對話中會空等 60 秒），所以問完再決定。
                val now = System.currentTimeMillis()
                val wait = when {
                    now < burstUntil -> BURST_MS
                    now - lastSaidAt < ACTIVE_MS -> FAST_MS
                    undelivered -> DeliverPolicy.RETRY_MS   // 有一則錶還沒收到，快一點再試
                    else -> SLOW_MS
                }
                try { Thread.sleep(wait) } catch (_: InterruptedException) { return@thread }
            }
        }
    }

    private fun pollOnce(ctx: Context) {
        val since = sinceId(ctx)
        val res = get(ctx, "/say?since=$since")
        val lines = res.optJSONArray("lines") ?: return
        val serverNow = res.optLong("now", System.currentTimeMillis())
        // 規則在 DeliverPolicy：每一則各自判斷送到了沒，不是第一則卡住、後面全部等。
        val ids = ArrayList<Long>()
        val todo = ArrayList<JSONObject>()
        for (i in 0 until lines.length()) {
            val it = lines.getJSONObject(i)
            val id = it.optLong("id")
            if (id <= since) continue
            ids.add(id)
            if (id in doneIds) continue
            if (it.optString("text").trim().isBlank()) { doneIds.add(id); continue }
            todo.add(it)
        }
        // 同一則提醒的追叫（第 1、2、3 次）一起等到現在才送 → 只送最新那一則，不要連回來一秒內灌三則
        val skip = DeliverPolicy.dropOlderChases(todo.map { Triple(it.optLong("id"), it.optString("kind", ""), it.optString("text").trim()) })
        var watchGone = false   // 這一輪已經知道沒有錶連著 → 後面的不用再一則一則問（每問一次要等好幾秒）
        var held = false
        for (it in todo) {
            val id = it.optLong("id")
            val text = it.optString("text").trim()
            if (id in skip) {
                doneIds.add(id)
                Log.i(TAG, "中轉站 → 錶 略過較舊的追叫（後面有更新的同一則）：$text")
                continue
            }
            val speak = it.optBoolean("speak", true)
            val buzz = it.optString("buzz", ""); val ask = it.optBoolean("ask", false); val wake = it.optBoolean("wake", false)
            val kind = it.optString("kind", "")
            val r = if (watchGone) Sent(0, false) else sendToWatchDetailed(ctx, text, speak, buzz, ask, wake, it.optString("scene", ""), it.optString("card", ""))
            if (r.n == 0) watchGone = true
            val ageMs = serverNow - it.optLong("t_relay", serverNow)
            if (DeliverPolicy.phoneFallback(r.n, kind, id in shownOnPhone, wake, r.main)) {
                shownOnPhone.add(id)
                runCatching { notifyPhone(ctx, id, text) }.onFailure { e -> Log.w(TAG, "改叫手機失敗", e) }
            }
            when (DeliverPolicy.next(r.n, kind, ageMs, wake)) {
                DeliverPolicy.Next.ADVANCE -> {
                    doneIds.add(id)
                    lastSaidAt = System.currentTimeMillis()   // 剛收到阿寶的話＝對話中，接下來也快問（多半會接著回）
                    Log.i(TAG, "中轉站 → 錶（speak=$speak，nodes=${r.n}${if (r.main) "" else "，主錶沒收到"}）：$text")
                }
                DeliverPolicy.Next.GIVE_UP -> {
                    doneIds.add(id)
                    Log.w(TAG, "中轉站 → 錶 放棄（放了 ${ageMs / 60000} 分鐘錶都沒收到，kind=$kind）：$text")
                }
                DeliverPolicy.Next.HOLD -> {
                    held = true
                    Log.w(TAG, "中轉站 → 錶 沒送到（nodes=0，留著 ${DeliverPolicy.RETRY_MS / 1000} 秒後再試，kind=$kind）：$text")
                }
            }
        }
        undelivered = held
        val newest = DeliverPolicy.cursor(since, ids, doneIds)
        if (newest != since) setSince(ctx, newest)
        doneIds.removeAll { it <= newest }
        shownOnPhone.removeAll { it <= newest }
    }

    @Volatile private var undelivered = false   // 有一則錶還沒收到 → 輪詢改成每 10 秒
    // 游標後面已經完成的、已經改叫過手機的。只放記憶體：App 重開最多把游標後面那幾則再送一次，不會漏。
    private val doneIds: MutableSet<Long> = java.util.Collections.synchronizedSet(HashSet<Long>())
    private val shownOnPhone: MutableSet<Long> = java.util.Collections.synchronizedSet(HashSet<Long>())

    /** 要緊的話送不到主錶 → 手機自己跳一則通知。每則一個通知編號，不互相蓋掉。鎖定畫面顯不顯示內容，跟手機自己的設定走。 */
    private fun notifyPhone(ctx: Context, id: Long, text: String) {
        val nm = ctx.getSystemService(android.app.NotificationManager::class.java)
        if (!nm.areNotificationsEnabled()) { Log.w(TAG, "改叫手機：通知被關了"); return }
        val ch = "relay_reminder_fallback"
        nm.createNotificationChannel(android.app.NotificationChannel(ch, "阿寶提醒（錶沒收到時）", android.app.NotificationManager.IMPORTANCE_HIGH)
            .apply { description = "提醒、叫醒、警報到了但手錶沒連上手機時，改由手機通知；錶連回來還會再送一次" })
        nm.notify(7119 + (id % 5000).toInt(), android.app.Notification.Builder(ctx, ch)
            .setSmallIcon(android.R.drawable.ic_dialog_info)
            .setContentTitle("阿寶提醒（錶沒收到）").setContentText(text)
            .setStyle(android.app.Notification.BigTextStyle().bigText(text))
            .setVisibility(android.app.Notification.VISIBILITY_PRIVATE)
            .setAutoCancel(true).build())
        Log.i(TAG, "改叫手機：$text")
    }

    /**
     * 送給錶的那一包，跟 BridgeServer 的 POST /say 同一種格式。
     *   speak=true 而且沒有附加欄位 → 送純文字（舊版錶相容）；其他一律送 JSON。
     *   buzz／ask／wake：見 BridgeServer 的 /say。wake 一定要帶過去，錶才會略過勿擾把人叫醒。
     *   scene：情境圖的名字，錶會在卡片上放對應的圖。
     *   card：這張卡的身分（電腦給的）。按卡上的「做了」時，錶會把它接在那句話尾巴送回來，
     *         電腦才知道按的是哪一張 —— 兩則提醒同時在等的時候，光看「做了」兩個字分不出來。
     */
    fun wireFor(text: String, speak: Boolean, buzz: String = "", ask: Boolean = false, wake: Boolean = false, scene: String = "", card: String = ""): String =
        if (!RemoteCommandPolicy.sayNeedsJson(speak, buzz, ask, wake) && scene.isBlank() && card.isBlank()) text
        else JSONObject().put("text", text).put("speak", speak).apply {
            if (buzz.isNotBlank()) put("buzz", buzz); if (ask) put("ask", true); if (wake) put("wake", true); if (scene.isNotBlank()) put("scene", scene)
            if (card.isNotBlank()) put("card", card.take(24))
        }.toString()

    /** n＝送到幾支錶；main＝主錶（規矩見 WearReceiver.isMainWatch）有沒有收到。 */
    data class Sent(val n: Int, val main: Boolean)

    fun sendToWatch(ctx: Context, text: String, speak: Boolean, buzz: String = "", ask: Boolean = false, wake: Boolean = false): Int =
        sendToWatchDetailed(ctx, text, speak, buzz, ask, wake).n

    fun sendToWatchDetailed(ctx: Context, text: String, speak: Boolean, buzz: String = "", ask: Boolean = false, wake: Boolean = false, scene: String = "", card: String = ""): Sent {
        val wire = wireFor(text, speak, buzz, ask, wake, scene, card)
        // 每一個 await 都要有時限：底層卡住一次，整條輪詢（連同送身體資料）就會一起停住，而且沒有錯誤訊息。
        val nodes = runCatching {
            com.google.android.gms.tasks.Tasks.await(
                com.google.android.gms.wearable.Wearable.getNodeClient(ctx).connectedNodes, 6, java.util.concurrent.TimeUnit.SECONDS)
        }.getOrDefault(emptyList())
        var sent = 0
        var main = false
        for (node in nodes) {
            runCatching {
                com.google.android.gms.tasks.Tasks.await(
                    com.google.android.gms.wearable.Wearable.getMessageClient(ctx)
                        .sendMessage(node.id, "/say", wire.toByteArray(Charsets.UTF_8)), 8, java.util.concurrent.TimeUnit.SECONDS)
                sent++
                if (WearReceiver.isMainWatch(ctx, node.displayName, node.id, remember = false)) main = true
            }.onFailure { Log.w(TAG, "say 送不到 ${node.displayName}", it) }
        }
        return Sent(sent, main)
    }

    private fun open(ctx: Context, path: String, method: String): HttpURLConnection =
        (URL(url(ctx) + path).openConnection() as HttpURLConnection).apply {
            requestMethod = method
            connectTimeout = 8_000; readTimeout = 12_000
            setRequestProperty("Authorization", "Bearer ${token(ctx)}")
            setRequestProperty("Content-Type", "application/json; charset=utf-8")
        }

    private fun get(ctx: Context, path: String): JSONObject {
        val c = open(ctx, path, "GET")
        try {
            if (c.responseCode != 200) throw IllegalStateException("HTTP ${c.responseCode}")
            return JSONObject(c.inputStream.bufferedReader(Charsets.UTF_8).readText())
        } finally { c.disconnect() }
    }

    private fun post(ctx: Context, path: String, body: JSONObject): JSONObject {
        val c = open(ctx, path, "POST")
        try {
            c.doOutput = true
            c.outputStream.use { it.write(body.toString().toByteArray(Charsets.UTF_8)) }
            if (c.responseCode != 200) throw IllegalStateException("HTTP ${c.responseCode}")
            return JSONObject(c.inputStream.bufferedReader(Charsets.UTF_8).readText())
        } finally { c.disconnect() }
    }
}
