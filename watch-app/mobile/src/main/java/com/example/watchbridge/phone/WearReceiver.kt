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


class WearReceiver : WearableListenerService() {

    /** 2026-11-12：服務一被叫起來就回頭掃一次沒收走的（見 companion 的 sweep）。 */
    override fun onCreate() {
        super.onCreate()
        Thread { runCatching { sweep(applicationContext) }.onFailure { Log.w(TAG, "啟動時回頭掃失敗", it) } }.start()
    }

    override fun onDataChanged(events: DataEventBuffer) {
        for (event in events) {
            if (event.type != DataEvent.TYPE_CHANGED) continue
            val item = event.dataItem
            val p = item.uri.path.orEmpty()

            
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

    
    override fun onMessageReceived(event: com.google.android.gms.wearable.MessageEvent) {
        if (event.path == LAMP_PATH) {   // 11-13 code33：錶的「燈」入口 → 手機自己切換臥室的燈，把結果回給錶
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
            .onFailure { Log.e(TAG, "她說的話寫不進檔", it) }
        Log.i(TAG, "她在錶上說：$text")
        // 2026-10-19 出門版：同一句也送一份到雲端中轉站（電腦不在家時用這份；在家兩邊都收到，電腦用 t_watch 去重）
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
            // 12-08（Fable 全面抓錯 App 3）：以前查不到錶的名字時用節點編號頂替，**而且把頂替值也記進快取**（行程一活好幾天）→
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
         *  12-10 第一位試裝的人真機回報：以前寫死「名字有 Ultra 才是主錶」→ 別人用別款錶，資料全進 日期_型號.jsonl，
         *  電腦只拉 日期.jsonl，判讀層整天沒資料、而且沒有任何錯誤。
         *  現在：名字有 Ultra 照舊是主錶（原本的行為一點不變）；否則看記住的主錶；都沒有、而且這支手機從來沒收過主檔、
         *  現在也沒有 Ultra 連著 → 這支就是主錶，記下來（之後再接第二支錶，第二支才會進旁邊的檔）。 */
        fun isMainWatch(ctx: Context, name: String, node: String): Boolean {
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
            if (d.remember) { pref.edit().putString("node", node).putString("name", name).apply(); Log.i(TAG, "主錶記為 $name（$node）") }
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

            // 11-20 code36（Neon 22）：這支裡的等待以前都沒有時限，而且 handleBio 抓著鎖 → 藍牙卡一次，
            //   整條收資料的路就永遠停住，連看門狗叫來救的 sweep 也卡在鎖外。全部加了時限（逾時當成失敗，下次再來）。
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
            // 11-03 換錶（Watch5 Pro → Ultra 2）：兩支錶都裝著手錶阿寶，各自照「自己檔案的位移」寫進同一份 $day.jsonl
            // → 會互相蓋掉。主錶（名字含 Ultra）寫主檔；其他錶寫 $day_<錶名>.jsonl，電腦照舊只拉主檔。
            val f = File(dir, fileNameFor(ctx, day, item.uri.host.orEmpty()))

            // ⚠ 2026-08-16 改：本來是無條件 `appendBytes`。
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
