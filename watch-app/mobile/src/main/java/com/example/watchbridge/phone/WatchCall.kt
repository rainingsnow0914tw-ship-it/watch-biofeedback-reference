package com.example.watchbridge.phone

import android.content.Context
import android.os.BatteryManager
import android.os.PowerManager
import android.util.Base64
import android.util.Log
import com.google.android.gms.tasks.Tasks
import com.google.android.gms.wearable.ChannelClient
import com.google.android.gms.wearable.Wearable
import com.google.android.gms.wearable.WearableListenerService
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import org.json.JSONArray
import org.json.JSONObject
import java.io.DataInputStream
import java.io.File
import java.io.OutputStream
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.util.concurrent.LinkedBlockingQueue
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean

/**
 * 📞 錶上的即時語音通話，手機這一半（錶那一半是 wear 的 Call.kt）。
 *
 * 路：錶錄音（16kHz、μ-law 壓成一半）→ 藍牙 ChannelClient「/call」→ 這裡 → WebSocket → OpenAI Realtime；
 *     回來的聲音走同一條路回錶的喇叭。有設中轉站就經過它。
 * 記憶的規矩跟手機畫面那版一樣，見 Voice.kt。
 *
 * 一格資料：[1 byte 種類][2 bytes 長度][內容]。種類 1＝聲音（μ-law 16kHz），2＝JSON 小紙條（狀態、掛斷、統計）。
 * 錶上不開「阿寶電話」就完全不會跑。
 */
class CallReceiver : WearableListenerService() {
    override fun onChannelOpened(channel: ChannelClient.Channel) {
        if (channel.path != WatchCall.PATH) return
        WatchCall.start(applicationContext, channel)
    }
}

object WatchCall {
    const val PATH = "/call"
    const val TAG = "WatchCall"
    private const val LOG = "錶上通話紀錄.jsonl"
    private const val FRAME = 640              // 40ms @16k μ-law
    private const val LEAD_MS = 450L           // 聲音最多比「現在該播到哪」早送這麼多：插話時管子裡殘留的舊聲音才不會太長
    private const val NO_PASS = "沒有能用的通行證了，要電腦再送一批過來"   // 送的那一支沒有附（做法在 docs/realtime-voice.md），不要說「等一下就會補」
    private const val IDLE_MS = 180_000L       // 三分鐘沒人講話就掛（省錢、省電、誤觸保險）

    @Volatile private var live: Session? = null

    @Synchronized
    fun start(ctx: Context, ch: ChannelClient.Channel) {
        live?.end("換新的一通", tellWatch = false)
        live = Session(ctx.applicationContext, ch).also { s -> Thread({ s.run() }, "call-main").start() }
    }

    // 實測：通行證（ek_）是一次性的，開過一通就作廢（OpenAI 回：「Ephemeral token already used」）。
    //   電腦每次多做幾張備用（pass.spares），這裡每通用一張、用過的記下來；剩幾張跟著 /home 同步回報，電腦看到快沒了就補。
    //   主要那張（pass.value）留給手機畫面的「聊」，備用的用完才動它。
    private fun tag(k: String) = k.takeLast(16)
    private fun prefs(ctx: Context) = ctx.getSharedPreferences("watch_call", Context.MODE_PRIVATE)
    fun keys(ctx: Context): List<String> {
        val pass = runCatching { JSONObject(Voice.pass(ctx)) }.getOrNull() ?: return emptyList()
        if (pass.optLong("expires_at") * 1000 < System.currentTimeMillis() + 60_000) return emptyList()
        val all = ArrayList<String>()
        pass.optJSONArray("spares")?.let { for (i in 0 until it.length()) all.add(it.optString(i)) }
        all.add(pass.optString("value"))
        val used = prefs(ctx).getStringSet("used", emptySet()) ?: emptySet()
        return all.filter { it.isNotBlank() && tag(it) !in used }
    }
    fun left(ctx: Context): Int = keys(ctx).size
    @Synchronized
    fun markUsed(ctx: Context, k: String) {
        val used = HashSet(prefs(ctx).getStringSet("used", emptySet()) ?: emptySet())
        used.add(tag(k))
        prefs(ctx).edit().putStringSet("used", used.toList().takeLast(40).toSet()).apply()
    }

    fun lastLog(ctx: Context): String = runCatching { File(ctx.filesDir, LOG).readLines().takeLast(5).joinToString("\n") }.getOrDefault("")

    private class Out(val type: Int, val data: ByteArray, val ms: Int = 0)

    private class Session(val ctx: Context, val ch: ChannelClient.Channel) {
        val cc = Wearable.getChannelClient(ctx)
        val closed = AtomicBoolean(false)
        val q = LinkedBlockingQueue<Out>()
        var out: OutputStream? = null
        var ws: WebSocket? = null
        @Volatile var ready = false
        val t0 = System.currentTimeMillis()
        var maxMs = 20 * 60_000L
        var wake: PowerManager.WakeLock? = null
        val pending = ArrayList<String>()   // 還沒用過的通行證
        var curKey = ""
        var model = "gpt-realtime-2.1"

        // 播放進度：插話時要告訴模型「對方實際聽到哪裡」，它才不會以為整句都講完了
        @Volatile var item = ""
        @Volatile var itemSentMs = 0L
        @Volatile var itemFirstAt = 0L
        @Volatile var speaking = false
        @Volatile var audioDone = true
        @Volatile var lastVoiceAt = System.currentTimeMillis()

        // 逐字稿
        var her = ""
        val said = HashMap<String, String>()
        val toolsDone = HashSet<String>()

        // 量測
        @Volatile var tStop = 0L
        val latServer = JSONArray()   // 伺服器說人講完了 → 第一包聲音到手機
        val latWatch = JSONArray()    // 錶：最後有聲音的那一格 → 第一格回覆聲音進喇叭
        var upBytes = 0L; var downBytes = 0L; var barge = 0; var turns = 0
        var inTok = 0L; var outTok = 0L; var inAudio = 0L; var outAudio = 0L; var cached = 0L; var inText = 0L; var outText = 0L
        var watchStat0: JSONObject? = null; var watchStat1: JSONObject? = null
        val phoneBatt0 = batt()

        val up = Resampler(16000, 24000)
        val down = Resampler(24000, 16000)

        fun batt(): Int = runCatching { ctx.getSystemService(BatteryManager::class.java).getIntProperty(BatteryManager.BATTERY_PROPERTY_CAPACITY) }.getOrDefault(-1)

        fun run() {
            try {
                wake = ctx.getSystemService(PowerManager::class.java).newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "abao:call").apply { acquire(25 * 60_000L) }
                out = Tasks.await(cc.getOutputStream(ch), 10, TimeUnit.SECONDS)
                val inp = DataInputStream(Tasks.await(cc.getInputStream(ch), 10, TimeUnit.SECONDS))
                Thread({ writer() }, "call-writer").start()
                val pass = runCatching { JSONObject(Voice.pass(ctx)) }.getOrNull()
                pending.addAll(keys(ctx))
                if (pass == null || pending.isEmpty()) {
                    end(NO_PASS); return
                }
                maxMs = pass.optLong("max_min", 20) * 60_000L
                model = pass.optString("model", "gpt-realtime-2.1")
                pass.optString("pet").takeIf { it.isNotBlank() }?.let { ctl(JSONObject().put("t", "pet").put("id", it)) }   // 家裡的腦這通想帶哪隻寵物（沒給錶就一天輪一隻）
                ctl(JSONObject().put("t", "state").put("s", "connecting"))
                connect(pending.removeAt(0), model)
                Thread({ watchdog() }, "call-watchdog").start()
                val buf = ByteArray(65536)
                while (!closed.get()) {
                    val type = inp.readUnsignedByte()
                    val len = inp.readUnsignedShort()
                    inp.readFully(buf, 0, len)
                    if (type == 1) mic(buf, len) else if (type == 2) note(JSONObject(String(buf, 0, len, Charsets.UTF_8)))
                }
            } catch (e: Throwable) {
                if (!closed.get()) { Log.w(TAG, "錶那頭斷了：$e"); end("藍牙斷了", tellWatch = false) }
            }
        }

        fun connect(key: String, model: String) {
            curKey = key
            val viaRelay = Relay.configured(ctx)
            val url = if (viaRelay) Relay.url(ctx) + "/rt/ws?model=$model" else "https://api.openai.com/v1/realtime?model=$model"
            val rb = Request.Builder().url(url)
            if (viaRelay) rb.header("Authorization", "Bearer ${Relay.token(ctx)}").header("X-RT-Key", key)
            else rb.header("Authorization", "Bearer $key")
            val client = OkHttpClient.Builder().connectTimeout(15, TimeUnit.SECONDS).readTimeout(0, TimeUnit.SECONDS)
                .pingInterval(20, TimeUnit.SECONDS).build()
            ws = client.newWebSocket(rb.build(), object : WebSocketListener() {
                override fun onMessage(webSocket: WebSocket, text: String) { if (webSocket === ws) runCatching { event(JSONObject(text)) }.onFailure { Log.w(TAG, "事件處理出錯", it) } }
                override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
                    if (webSocket !== ws) return    // 換下一張通行證時舊連線的收尾，不算數
                    Log.w(TAG, "WebSocket 失敗：$t ${response?.code}")
                    end(if (ready) "通話斷線了 📵" else "接不通（${response?.code ?: t.javaClass.simpleName}）")
                }
                override fun onClosed(webSocket: WebSocket, code: Int, reason: String) { if (webSocket === ws) end("通話結束了（$code）") }
            })
        }

        fun send(o: JSONObject) { runCatching { ws?.send(o.toString()) } }

        // ── 錶 → OpenAI ──
        fun mic(b: ByteArray, n: Int) {
            if (!ready) return
            upBytes += n
            val pcm = ShortArray(n) { MuLaw.decode(b[it]) }
            val r = up.process(pcm, n)
            val bb = ByteBuffer.allocate(r.size * 2).order(ByteOrder.LITTLE_ENDIAN)
            r.forEach { bb.putShort(it) }
            send(JSONObject().put("type", "input_audio_buffer.append").put("audio", Base64.encodeToString(bb.array(), Base64.NO_WRAP)))
        }

        fun note(j: JSONObject) {
            when (j.optString("t")) {
                "hangup" -> end("聊完了 💜", tellWatch = false)
                "interrupt" -> { bargeIn(); send(JSONObject().put("type", "response.cancel")); ctl(JSONObject().put("t", "state").put("s", "listening")) }   // 在錶上點了阿寶的臉＝請它先停
                "lat" -> latWatch.put(j.optInt("ms"))
                "stat" -> { if (watchStat0 == null) watchStat0 = j; watchStat1 = j }
            }
        }

        // ── OpenAI → 錶 ──
        fun event(e: JSONObject) {
            when (val t = e.optString("type")) {
                "session.created" -> {
                    markUsed(ctx, curKey)
                    send(JSONObject().put("type", "session.update").put("session", JSONObject().put("type", "realtime")
                        .put("audio", JSONObject()
                            .put("input", JSONObject().put("format", JSONObject().put("type", "audio/pcm").put("rate", 24000))
                                .put("noise_reduction", JSONObject().put("type", "far_field"))   // 手腕離嘴巴一段距離，像筆電麥克風
                                .put("turn_detection", JSONObject().put("type", "server_vad").put("threshold", 0.6)
                                    .put("prefix_padding_ms", 300).put("silence_duration_ms", 500)
                                    .put("create_response", true).put("interrupt_response", true)))
                            .put("output", JSONObject().put("format", JSONObject().put("type", "audio/pcm").put("rate", 24000))))))
                }
                "session.updated" -> if (!ready) {
                    ready = true
                    // 讓模型知道這通是從手錶打來的，然後由它先開口 —— 聽到聲音就知道接通了。
                    send(JSONObject().put("type", "conversation.item.create").put("item", JSONObject().put("type", "message").put("role", "system")
                        .put("content", JSONArray().put(JSONObject().put("type", "input_text").put("text",
                            "（系統註：這一通是對方用手錶打來的，聲音從手錶的小喇叭出來，人可能在外面、旁邊有人。每次回答更短一點，一兩句就好。現在先用一句很短的話接起來，像接電話一樣。）")))))
                    send(JSONObject().put("type", "response.create"))
                    ctl(JSONObject().put("t", "state").put("s", "listening"))
                }
                "input_audio_buffer.speech_started" -> {
                    lastVoiceAt = System.currentTimeMillis()
                    if (speaking || q.any { it.type == 1 }) bargeIn()
                    ctl(JSONObject().put("t", "state").put("s", "listening"))
                }
                "input_audio_buffer.speech_stopped" -> { tStop = System.currentTimeMillis(); lastVoiceAt = tStop
                    ctl(JSONObject().put("t", "state").put("s", "thinking")) }   // 人講完、阿寶還沒開口＝在想
                "response.output_audio.delta" -> {
                    val id = e.optString("item_id")
                    if (id != item) { item = id; itemSentMs = 0; itemFirstAt = 0 }
                    if (tStop > 0) { latServer.put(System.currentTimeMillis() - tStop); tStop = 0 }
                    audioDone = false
                    audio(Base64.decode(e.optString("delta"), Base64.DEFAULT))
                }
                "response.output_audio.done" -> audioDone = true
                "conversation.item.input_audio_transcription.completed" -> {
                    val h = e.optString("transcript").trim()
                    // 很短又沒有中文＝多半是雜音（實測背景聲會被聽成韓文、泰文）→ 不記。⚠ 平常不講中文的話要改掉這條，不然短句全都不會留下
                    if (h.isNotEmpty() && (h.any { it in '一'..'鿿' } || h.length >= 12)) her = if (her.isEmpty()) h else "$her $h"
                }
                "response.output_audio_transcript.done" -> {
                    val a = e.optString("transcript").trim()
                    if (a.isNotEmpty()) { said[e.optString("response_id", "x")] = a; ctl(JSONObject().put("t", "cap").put("text", a.take(120))) }
                }
                "response.done" -> {
                    val r = e.optJSONObject("response") ?: return
                    usage(r.optJSONObject("usage"))
                    val a = said.remove(r.optString("id", "x"))
                    if (r.optString("status") == "completed" && a != null) { turns++; logTurn(her, a); her = "" }   // 被打斷的半句不存
                    if (!speaking && q.none { it.type == 1 }) ctl(JSONObject().put("t", "state").put("s", "listening"))   // 這一輪沒有聲音（被打斷／只叫工具）→ 別卡在「在想」
                    val o = r.optJSONArray("output") ?: JSONArray()
                    for (i in 0 until o.length()) o.optJSONObject(i)?.let { if (it.optString("type") == "function_call") tool(it.optString("name"), it.optString("call_id"), it.optString("arguments")) }
                }
                "error" -> {
                    val m = e.optJSONObject("error")?.optString("message").orEmpty()
                    Log.w(TAG, "OpenAI 說：$m")
                    if (!ready) {    // 還沒接通就出錯：多半是這張通行證用過了 → 記下來、換下一張
                        markUsed(ctx, curKey)
                        val old = ws
                        if (pending.isNotEmpty()) { connect(pending.removeAt(0), model); runCatching { old?.cancel() } }
                        else end(NO_PASS)
                    }
                }
                else -> if (t.isEmpty()) Unit
            }
        }

        fun audio(pcm24: ByteArray) {
            val sb = ByteBuffer.wrap(pcm24).order(ByteOrder.LITTLE_ENDIAN).asShortBuffer()
            val x = ShortArray(sb.remaining()); sb.get(x)
            val y = down.process(x, x.size)
            var i = 0
            while (i < y.size) {
                val n = minOf(FRAME, y.size - i)
                val f = ByteArray(n) { MuLaw.encode(y[i + it].toInt()) }
                q.put(Out(1, f, n / 16))
                i += n
            }
        }

        fun bargeIn() {
            barge++
            q.removeIf { it.type == 1 }
            val played = if (itemFirstAt == 0L) 0L else minOf(itemSentMs, System.currentTimeMillis() - itemFirstAt - 150).coerceAtLeast(0)
            speaking = false; audioDone = true
            ctl(JSONObject().put("t", "flush"))
            if (item.isNotEmpty()) send(JSONObject().put("type", "conversation.item.truncate").put("item_id", item).put("content_index", 0).put("audio_end_ms", played))
        }

        fun ctl(j: JSONObject) { q.put(Out(2, j.toString().toByteArray(Charsets.UTF_8))) }

        /** 唯一寫藍牙的人。聲音照播放速度送（最多早 LEAD_MS），小紙條插隊不用等。 */
        fun writer() {
            val o = out ?: return
            val hold = ArrayDeque<Out>()
            try {
                while (!closed.get() || q.isNotEmpty()) {
                    val x = q.poll(40, TimeUnit.MILLISECONDS)
                    if (x == null) {
                        if (speaking && audioDone && itemFirstAt > 0 && System.currentTimeMillis() - itemFirstAt >= itemSentMs) {
                            speaking = false; lastVoiceAt = System.currentTimeMillis()
                            frame(o, 2, JSONObject().put("t", "state").put("s", "listening").toString().toByteArray(Charsets.UTF_8))
                        }
                        continue
                    }
                    if (x.type == 1) {
                        val now = System.currentTimeMillis()
                        if (itemFirstAt == 0L) { itemFirstAt = now
                            if (!speaking) { speaking = true; frame(o, 2, JSONObject().put("t", "state").put("s", "speaking").toString().toByteArray(Charsets.UTF_8)) } }
                        val ahead = itemSentMs - (now - itemFirstAt) - LEAD_MS
                        if (ahead > 0) {     // 太早了：等一下，但小紙條（尤其是「停」）來了要馬上放行
                            val deadline = now + ahead
                            var dropped = false
                            while (System.currentTimeMillis() < deadline && !closed.get()) {
                                val c = q.peek()
                                if (c != null && c.type == 2) { q.poll(); frame(o, 2, c.data)
                                    if (String(c.data).contains("\"flush\"")) { dropped = true; break } }
                                else Thread.sleep(10)
                            }
                            if (dropped) continue
                        }
                        frame(o, 1, x.data); itemSentMs += x.ms; downBytes += x.data.size
                    } else frame(o, 2, x.data)
                }
            } catch (e: Throwable) {
                if (!closed.get()) { Log.w(TAG, "送不到錶：$e"); end("藍牙斷了", tellWatch = false) }
            }
            hold.clear()
        }

        fun frame(o: OutputStream, type: Int, d: ByteArray) {
            val h = byteArrayOf(type.toByte(), (d.size shr 8).toByte(), d.size.toByte())
            o.write(h); o.write(d); o.flush()
        }

        fun watchdog() {
            while (!closed.get()) {
                Thread.sleep(1000)
                val now = System.currentTimeMillis()
                if (now - t0 > maxMs) { end("聊了 ${maxMs / 60_000} 分鐘，先休息一下 💜"); return }
                if (ready && !speaking && now - lastVoiceAt > IDLE_MS) { end("好一陣子沒聲音，我先掛囉 💜"); return }
            }
        }

        fun tool(name: String, id: String, args: String) {
            if (id.isEmpty() || !toolsDone.add(id)) return
            ctl(JSONObject().put("t", "state").put("s", "thinking"))   // 去查東西＝在想
            Thread {
                val a = runCatching { JSONObject(args) }.getOrDefault(JSONObject())
                val outText = when (name) {
                    "hand_to_home" -> JSONObject().put("ok", a.optString("text").isNotBlank() && Chat.her(ctx, a.optString("text"))).toString()
                    "look", "recall", "search_web" -> Voice.tool(ctx, name, args)
                    else -> "沒有這個工具。"
                }
                send(JSONObject().put("type", "conversation.item.create").put("item", JSONObject().put("type", "function_call_output").put("call_id", id).put("output", outText)))
                send(JSONObject().put("type", "response.create"))
            }.start()
        }

        fun usage(u: JSONObject?) {
            u ?: return
            inTok += u.optLong("input_tokens"); outTok += u.optLong("output_tokens")
            u.optJSONObject("input_token_details")?.let { inAudio += it.optLong("audio_tokens"); inText += it.optLong("text_tokens"); cached += it.optLong("cached_tokens") }
            u.optJSONObject("output_token_details")?.let { outAudio += it.optLong("audio_tokens"); outText += it.optLong("text_tokens") }
        }

        fun logTurn(h: String, a: String) {
            val t = java.text.SimpleDateFormat("yyyy-MM-dd'T'HH:mm", java.util.Locale.US).format(java.util.Date())
            Voice.log(ctx, JSONObject().put("t", t).put("her", h).put("abao", a).put("via", "watch").toString())
        }

        fun end(why: String, tellWatch: Boolean = true) {
            if (!closed.compareAndSet(false, true)) return
            Log.i(TAG, "掛斷：$why")
            if (her.isNotEmpty()) logTurn(her, "")
            if (tellWatch) runCatching { out?.let { frame(it, 2, JSONObject().put("t", "end").put("why", why).toString().toByteArray(Charsets.UTF_8)) } }
            runCatching { ws?.close(1000, null) }
            Thread {
                Thread.sleep(600)    // 讓「掛斷」那張小紙條先送到
                runCatching { out?.close() }
                runCatching { cc.close(ch) }
            }.start()
            runCatching { wake?.release() }
            val sec = (System.currentTimeMillis() - t0) / 1000
            val sum = JSONObject().put("t", java.text.SimpleDateFormat("yyyy-MM-dd HH:mm:ss", java.util.Locale.US).format(java.util.Date(t0)))
                .put("sec", sec).put("why", why).put("turns", turns).put("barge_in", barge)
                .put("lat_server_ms", latServer).put("lat_watch_ms", latWatch)
                .put("up_kb", upBytes / 1024).put("down_kb", downBytes / 1024)
                .put("tok", JSONObject().put("in", inTok).put("out", outTok).put("in_audio", inAudio).put("in_text", inText)
                    .put("cached", cached).put("out_audio", outAudio).put("out_text", outText))
                .put("phone_batt", JSONArray().put(phoneBatt0).put(batt()))
                .put("watch0", watchStat0 ?: JSONObject.NULL).put("watch1", watchStat1 ?: JSONObject.NULL)
            Log.i(TAG, "通話小結 $sum")
            runCatching { File(ctx.filesDir, LOG).appendText(sum.toString() + "\n") }
            synchronized(WatchCall) { if (live === this) live = null }
        }
    }
}

/** G.711 μ-law：16 位元壓成 8 位元，聲音幾乎聽不出差別，藍牙流量少一半。錶那邊有一份一樣的（CallCodec）。 */
object MuLaw {
    private val table = ShortArray(256) { i ->
        val u = i.inv() and 0xFF
        val exp = (u shr 4) and 7
        val man = u and 0x0F
        var s = (((man shl 3) + 0x84) shl exp) - 0x84
        if (u and 0x80 != 0) s = -s
        s.toShort()
    }

    fun decode(b: Byte): Short = table[b.toInt() and 0xFF]

    fun encode(sample: Int): Byte {
        var s = sample
        val sign = if (s < 0) { s = -s; 0x80 } else 0
        if (s > 32635) s = 32635
        s += 0x84
        var exp = 7
        var mask = 0x4000
        while (s and mask == 0 && exp > 0) { exp--; mask = mask shr 1 }
        val man = (s shr (exp + 3)) and 0x0F
        return (sign or (exp shl 4) or man).inv().toByte()
    }
}

/** 線性內插換取樣率（16k↔24k）。降頻前先過一個很輕的 [1,2,1]/4 低通，免得高音折回來變雜音。記著上一格的尾巴，接縫不會喀一聲。 */
class Resampler(private val inRate: Int, private val outRate: Int) {
    private var pos = 0.0
    private var prev = 0
    private var lpPrev = 0
    private val step = inRate.toDouble() / outRate

    fun process(input: ShortArray, n: Int): ShortArray {
        val x = IntArray(n)
        if (outRate < inRate) {
            for (i in 0 until n) {
                val nxt = if (i + 1 < n) input[i + 1].toInt() else input[i].toInt()
                x[i] = (lpPrev + 2 * input[i] + nxt) / 4
                lpPrev = input[i].toInt()
            }
        } else for (i in 0 until n) x[i] = input[i].toInt()
        val out = ShortArray(((n - pos) / step).toInt() + 2)
        var k = 0
        while (pos < n) {
            val i = pos.toInt()
            val f = pos - i
            val a = if (i == 0) prev else x[i - 1]
            out[k++] = (a + (x[i] - a) * f).toInt().coerceIn(-32768, 32767).toShort()
            pos += step
        }
        pos -= n
        if (n > 0) prev = x[n - 1]
        return if (k == out.size) out else out.copyOf(k)
    }
}
