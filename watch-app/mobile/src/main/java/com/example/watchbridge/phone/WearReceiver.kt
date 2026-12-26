package com.example.watchbridge.phone

import android.content.Context
import android.util.Log
import com.google.android.gms.wearable.DataItem
import com.google.android.gms.wearable.DataEvent
import com.google.android.gms.wearable.DataEventBuffer
import com.google.android.gms.wearable.DataMapItem
import com.google.android.gms.wearable.Wearable
import com.google.android.gms.wearable.WearableListenerService
import com.google.android.gms.tasks.Tasks
import java.io.File
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/**
 * 手機端：收手錶送過來的東西（生理資料、錄音、說的話、開關燈）。
 *
 * 為什麼走藍牙到手機、再從手機出去：手錶一連上手機藍牙，就會自己把 Wi-Fi 關掉省電，
 *   「手錶 → 電腦（Wi-Fi）」只有刻意關掉手機藍牙時才通，不可能長期用。藍牙則是一直開著的。
 *
 * 為什麼生理資料用 DataClient + Asset，不用 MessageClient：
 *   MessageClient 射後不理，斷線就丟；DataClient 會自己排隊、自己重送 —— 手機不在身邊時資料留在手錶上，
 *   等下次靠近再補送。對「整夜的資料」來說，可靠比即時重要。大塊資料放 Asset，那是設計來裝二進位的地方。
 *
 * ⚠️ 手機端和手錶端**必須是同一個 applicationId、同一把簽章金鑰**。
 *    不一樣的話兩邊看不到對方，而且**完全不會報錯**，只是永遠收不到。
 */
class WearReceiver : WearableListenerService() {

    /** 服務一被叫起來就回頭掃一次沒收走的（見 companion 的 sweep）。 */
    override fun onCreate() {
        super.onCreate()
        Thread { runCatching { sweep(applicationContext) }.onFailure { Log.w(TAG, "啟動時回頭掃失敗", it) } }.start()
    }

    override fun onDataChanged(events: DataEventBuffer) {
        for (event in events) {
            if (event.type != DataEvent.TYPE_CHANGED) continue
            val item = event.dataItem
            val p = item.uri.path.orEmpty()

            // 錄音也走同一條藍牙通道進來，但它不是生理資料，另外處理。
            //   放在生理資料那段**之前**只是因為要提早 continue，
            //   不代表優先權 —— 兩者互不影響。
            if (p.startsWith(AUDIO_PATH)) {
                receiveAudio(item)
                continue
            }
            if (!p.startsWith(PATH)) continue

            handleBio(applicationContext, item)
        }
    }

    /**
     * 收手錶送來的錄音檔。
     *
     * ⚠ **同名先比大小再決定要不要寫。** 三星的錄音檔名帶了日期時間，幾乎不會撞名 ——
     *   但「幾乎」不是「不會」，而重送是常態（DataClient 本來就會重送）。
     *   大小一樣就當同一個檔，跳過；不一樣才寫，而且加後綴，兩份都保住。
     */
    private fun receiveAudio(item: com.google.android.gms.wearable.DataItem) {
        val map = DataMapItem.fromDataItem(item).dataMap
        val asset = map.getAsset("audio") ?: return
        val name = map.getString("name") ?: return
        val size = map.getLong("size", -1L)
        val mtime = map.getLong("mtime", 0L)

        val dir = File(filesDir, AUDIO_DIR).apply { mkdirs() }
        var out = File(dir, name)
        if (out.exists()) {
            if (size >= 0 && out.length() == size) {
                Log.i(TAG, "錄音「$name」已經有了（$size bytes），跳過")
                // 已經有了也要把資料層那筆清掉，否則會一直佔空間。
                runCatching {
                    Tasks.await(Wearable.getDataClient(applicationContext).deleteDataItems(item.uri), 20, java.util.concurrent.TimeUnit.SECONDS)
                }
                return
            }
            out = File(dir, name.replace(Regex("(\\.[^.]+)$"), "_$size$1"))
        }

        val bytes = runCatching {
            Tasks.await(Wearable.getDataClient(applicationContext).getFdForAsset(asset), 30, java.util.concurrent.TimeUnit.SECONDS)
                .inputStream.use { it.readBytes() }
        }.onFailure { Log.e(TAG, "讀不到錄音 asset", it) }.getOrNull() ?: return

        val ok = runCatching {
            out.writeBytes(bytes)
            if (mtime > 0) out.setLastModified(mtime)
        }.onFailure { Log.e(TAG, "寫錄音檔失敗", it) }.isSuccess
        if (!ok) return
        Log.i(TAG, "收到錄音「${out.name}」${bytes.size} bytes → ${out.absolutePath}")

        // 寫成功才刪 —— 跟生理資料同一條規矩。
        runCatching {
            Tasks.await(Wearable.getDataClient(applicationContext).deleteDataItems(item.uri), 20, java.util.concurrent.TimeUnit.SECONDS)
        }.onFailure { Log.w(TAG, "刪不掉已處理的錄音項目 ${item.uri}", it) }
    }

    /**
     * 錶上按「跟阿寶說」，錶把話變成文字送到這裡；存成一行 JSON，等電腦來 GET /said 拿。
     * 用 MessageClient 是因為要快；真的丟了，錶上會顯示「沒送出去」。
     */
    override fun onMessageReceived(event: com.google.android.gms.wearable.MessageEvent) {
        if (event.path == LAMP_PATH) {   // 錶的「燈」入口 → 手機自己切換家裡的燈，把結果回給錶
            val node = event.sourceNodeId
            kotlin.concurrent.thread(isDaemon = true) {
                val r = runCatching { Lamp.toggle(applicationContext) }
                    .getOrElse { org.json.JSONObject().put("ok", false).put("error", "手機出錯：${it.javaClass.simpleName}") }
                runCatching {
                    com.google.android.gms.tasks.Tasks.await(
                        com.google.android.gms.wearable.Wearable.getMessageClient(applicationContext)
                            .sendMessage(node, LAMP_REPLY_PATH, r.toString().toByteArray(Charsets.UTF_8)), 8, java.util.concurrent.TimeUnit.SECONDS)
                }
            }
            return
        }
        if (event.path != SAID_PATH) return
        val raw = String(event.data, Charsets.UTF_8)
        val text = runCatching { org.json.JSONObject(raw).optString("text") }.getOrDefault("").trim()
        if (text.isBlank()) return
        val line = org.json.JSONObject()
            .put("t_recv", System.currentTimeMillis())
            .put("t_watch", runCatching { org.json.JSONObject(raw).optLong("t") }.getOrDefault(0L))
            .put("text", text)
            .put("node", event.sourceNodeId)
        runCatching { File(filesDir, SAID_FILE).appendText(line.toString() + "\n") }
            .onFailure { Log.e(TAG, "錶上說的話寫不進檔", it) }
        Log.i(TAG, "錶上說：$text")
        // 同一句也送一份到雲端中轉站（電腦連不到手機時用這份；兩邊都收到的話，電腦用 t_watch 去重）
        Relay.onSaid(applicationContext, text, line.optLong("t_watch"), event.sourceNodeId)
    }

    private fun today() = SimpleDateFormat("yyyy-MM-dd", Locale.US).format(Date())

    companion object {
        const val TAG = "WatchBridgePhone"
        const val PATH = "/bio"
        const val AUDIO_PATH = "/audio"
        const val SAID_PATH = "/said"
        const val LAMP_PATH = "/lamp"
        const val LAMP_REPLY_PATH = "/lamp_reply"
        const val SAID_FILE = "她說的.jsonl"
        const val AUDIO_DIR = "錄音"   // filesDir 底下放手錶錄音的資料夾；BridgeServer /recordings 也讀這裡

        private val nodeNames = mutableMapOf<String, String>()

        fun fileNameFor(ctx: Context, day: String, node: String): String {
            // 以前查不到錶的名字時用節點編號頂替，**而且把頂替值也記進快取**（行程一活好幾天）→
            //   之後主錶的資料全寫進「日期_編號.jsonl」這個旁邊的檔，電腦只拉主檔以為資料停了，手機看門狗看到旁邊的檔在長又不報警。
            //   只有真的查到名字才記；查不到這一次先用編號（下一塊會再查）。
            val cached = synchronized(nodeNames) { nodeNames[node] }
            val looked = if (cached != null) null else runCatching {
                Tasks.await(Wearable.getNodeClient(ctx).connectedNodes, 10, java.util.concurrent.TimeUnit.SECONDS)
                    .firstOrNull { it.id == node }?.displayName
            }.getOrNull()
            if (!looked.isNullOrBlank()) synchronized(nodeNames) { nodeNames[node] = looked }
            val name = cached ?: looked ?: node
            if (isMainWatch(ctx, name, node)) return "$day.jsonl"
            return "${day}_" + name.replace(Regex("[^\\p{L}\\p{N}]+"), "") + ".jsonl"
        }

        /** 這支錶是不是「主錶」（資料寫進 日期.jsonl，電腦預設拉的那個檔）。
         *  在別款錶的真機上出過的事：以前寫死「名字有 Ultra 才是主錶」→ 別人用別款錶，資料全進 日期_型號.jsonl，
         *  電腦只拉 日期.jsonl，判讀層整天沒資料、而且沒有任何錯誤。
         *  現在：名字有 Ultra 照舊是主錶（原本的行為一點不變）；否則看記住的主錶；都沒有、而且這支手機從來沒收過主檔、
         *  現在也沒有 Ultra 連著 → 這支就是主錶，記下來（之後再接第二支錶，第二支才會進旁邊的檔）。
         *  remember＝要不要真的記下來。收資料時要；只是想知道「這支是不是主錶」（Relay 送話時）就給 false，不要順手認領。 */
        fun isMainWatch(ctx: Context, name: String, node: String, remember: Boolean = true): Boolean {
            if (node.isEmpty()) return true
            val pref = ctx.getSharedPreferences("main_watch", Context.MODE_PRIVATE)
            val remembered = pref.getString("node", null)
            val hasPlainFiles = { File(ctx.filesDir, "手錶資料").list().orEmpty().any { MainWatchPolicy.isPlainDayFile(it) } }
            val ultraConnected = {
                runCatching {
                    Tasks.await(Wearable.getNodeClient(ctx).connectedNodes, 10, java.util.concurrent.TimeUnit.SECONDS)
                        .any { it.displayName.contains("Ultra", ignoreCase = true) }
                }.getOrDefault(true)     // 問不到就當作有：寧可這一塊先進旁邊的檔，也不要搶走主錶的位置
            }
            val d = MainWatchPolicy.decide(name, node, remembered, hasPlainFiles, ultraConnected)
            if (d.remember && remember) { pref.edit().putString("node", node).putString("name", name).apply(); Log.i(TAG, "主錶記為 $name（$node）") }
            return d.main
        }

        /** 收一塊生理資料：讀 asset → 照位移寫檔 → 寫成功才刪。回傳有沒有收成功。onDataChanged 與 sweep 共用。 */
        @Synchronized
        fun handleBio(ctx: Context, item: DataItem): Boolean {
            val map = DataMapItem.fromDataItem(item).dataMap
            val asset = map.getAsset("chunk") ?: return false
            val day = map.getString("day") ?: SimpleDateFormat("yyyy-MM-dd", Locale.US).format(Date())
            val lines = map.getInt("lines", -1)
            // -1 代表這是舊格式的項目（沒帶位移）。舊項目還可能留在佇列裡，
            // 所以不能假設一定有。
            val offset = map.getLong("offset", -1L)

            // 這支裡的每一個等待都要有時限：handleBio 抓著鎖，藍牙卡一次，
            //   整條收資料的路就永遠停住，連看門狗叫來救的 sweep 也卡在鎖外。逾時當成失敗，下次再來。
            // 這裡刻意用 Tasks.await 而不是 coroutine：
            // WearableListenerService 的 onDataChanged 本來就跑在背景執行緒上，
            // 阻塞是安全的，而且省掉一整包 coroutine 相依。
            val bytes = runCatching {
                Tasks.await(
                    Wearable.getDataClient(ctx).getFdForAsset(asset), 30, java.util.concurrent.TimeUnit.SECONDS
                ).inputStream.use { it.readBytes() }
            }.onFailure { Log.e(TAG, "讀不到 asset", it) }.getOrNull()
            if (bytes == null) return false

            val dir = File(ctx.filesDir, "手錶資料").apply { mkdirs() }
            // 換錶的時候，兩支錶可能都還裝著這支 App，各自照「自己檔案的位移」寫進同一份 $day.jsonl
            // → 會互相蓋掉。主錶（見 isMainWatch）寫主檔；其他錶寫 $day_<錶名>.jsonl，電腦照舊只拉主檔。
            val f = File(dir, fileNameFor(ctx, day, item.uri.host.orEmpty()))

            // ⚠ 為什麼不是直接 `appendBytes`：
            //
            //     append 有兩個問題，而且都不會報錯：
            //       · 同一塊重送 → 內容被寫**兩次**（實測抓到過 2 行重複）
            //       · 藍牙資料層**不保證送達順序** → 檔案裡的行會亂序
            //
            //     現在手錶把位移寫在項目裡，這裡就照著位移寫到**那個位置**。
            //     於是這條路變成冪等的：
            //       · 重送 = 用一模一樣的內容覆蓋同一段，無害
            //       · 亂序 = 各自寫各自的位置，最後結果一樣
            //     手機的檔案因此是手錶檔案的**逐位元組鏡像**，而不是「大致上一樣」。
            //
            //     副作用：如果後面的塊先到，中間會暫時是一段 0x00。
            //     那幾行 JSON 解析不了會被跳過，等前面的塊補上就自己好了。
            val ok = runCatching {
                if (offset >= 0) {
                    java.io.RandomAccessFile(f, "rw").use { raf ->
                        raf.seek(offset)
                        raf.write(bytes)
                    }
                } else {
                    f.appendBytes(bytes)      // 舊格式的殘留項目
                }
            }.onFailure { Log.e(TAG, "寫檔失敗", it) }.isSuccess

            if (!ok) return false
            Log.i(TAG, "收到 $day @$offset：${bytes.size} bytes / $lines 行 → ${f.length()}")

            // 寫成功才刪。**刪掉之前一定要確定資料已經落地** ——
            // 反過來的話，寫檔失敗又刪了項目，那塊就真的沒了。
            //
            // 非刪不可：資料層是有容量上限的共享空間，不清會一直堆到滿，
            // 之後手錶那邊 putDataItem 就會開始失敗。
            runCatching {
                Tasks.await(Wearable.getDataClient(ctx).deleteDataItems(item.uri), 20, java.util.concurrent.TimeUnit.SECONDS)
            }.onFailure { Log.w(TAG, "刪不掉已處理的項目 ${item.uri}", it) }
            return true
        }

        /**
         * 回頭掃一遍資料層裡還沒收走的 /bio 項目。
         *
         * 為什麼需要：手機原本只在 onDataChanged（項目剛到的那一刻）收件。那一刻錯過了，項目就永遠躺在資料層；
         * 而錶那邊有背壓（40 塊沒收走就不再送新的）→ 兩邊互等，資料停住好幾個小時，重開錶、重開 App 都沒用。
         * 所以要有人主動掃。寫檔是照位移寫的，重複收無害。
         */
        fun sweep(ctx: Context): Int {
            val buf = Tasks.await(Wearable.getDataClient(ctx).dataItems, 30, java.util.concurrent.TimeUnit.SECONDS)
            var n = 0
            var seen = 0
            try {
                for (item in buf) {
                    if (!item.uri.path.orEmpty().startsWith(PATH)) continue
                    seen++
                    if (runCatching { handleBio(ctx, item) }.getOrDefault(false)) n++
                }
            } finally {
                buf.release()
            }
            Log.i(TAG, "回頭掃：資料層有 $seen 塊沒收走，收回 $n 塊")
            return n
        }
    }
}
