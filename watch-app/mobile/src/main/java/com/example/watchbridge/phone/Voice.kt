package com.example.watchbridge.phone

import android.content.Context
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.net.HttpURLConnection
import java.net.URL

/**
 * 💬 即時語音。最要顧的是記憶只有一份，所以有四條規矩：
 *   ① 一個大腦說了算：通行證（ephemeral key）由家裡電腦用同一份記憶包做，手機只拿來用；
 *   ② 即時語音不自己寫記憶：聊完的逐字稿存這裡，由電腦帶回去，存進同一本紀錄；
 *   ③ 要查東西就問中轉站（見 tool）；
 *   ④ 要動手就交回去：收到「交給家裡做」的工具呼叫 → 走原本打字那條路，該問的允許一樣會問。
 * OpenAI 的金鑰從不放進手機：手機只有很快就失效的通行證。
 */
object Voice {
    private const val PASS = "即時語音.json"
    private const val LOG = "即時語音紀錄.jsonl"

    fun savePass(ctx: Context, o: JSONObject) { runCatching { File(ctx.filesDir, PASS).writeText(o.toString()) } }

    fun pass(ctx: Context): String = runCatching { File(ctx.filesDir, PASS).readText() }.getOrDefault("")

    /** 聊完一輪就記一筆，當下就送到中轉站 /rt/turn：講電話講的事，文字那邊要馬上知道，才是「同一份記憶」。
     *  送不出去（沒設中轉站、沒網路）才存在手機，等電腦同步首頁那班車帶回去 —— 兩條路只走一條，不會記兩次。 */
    fun log(ctx: Context, line: String): Boolean = runCatching {
        val o = JSONObject(line)   // 確定是一筆 JSON 才收
        Thread { if (!postTurn(ctx, o)) keep(ctx, o) }.start()
    }.isSuccess

    @Synchronized
    private fun keep(ctx: Context, o: JSONObject) { runCatching { File(ctx.filesDir, LOG).appendText(o.toString() + "\n") } }

    private fun postTurn(ctx: Context, o: JSONObject): Boolean = runCatching {
        if (!Relay.configured(ctx)) return false
        val c = (URL(Relay.url(ctx) + "/rt/turn").openConnection() as HttpURLConnection).apply {
            requestMethod = "POST"; doOutput = true; connectTimeout = 8_000; readTimeout = 10_000
            setRequestProperty("Authorization", "Bearer ${Relay.token(ctx)}")
            setRequestProperty("Content-Type", "application/json")
        }
        val body = JSONObject().put("her", o.optString("her")).put("abao", o.optString("abao")).put("src", o.optString("via", "phone"))
        c.outputStream.use { it.write(body.toString().toByteArray()) }
        c.responseCode in 200..299
    }.getOrDefault(false)

    /** 電腦同步時拿走全部逐字稿（拿走就清掉，避免重複記）。 */
    @Synchronized
    fun drain(ctx: Context): JSONArray {
        val f = File(ctx.filesDir, LOG)
        val out = JSONArray()
        if (!f.exists()) return out
        f.readLines().forEach { l -> runCatching { out.put(JSONObject(l)) } }
        f.delete()
        return out
    }

    /** WebRTC 握手。有設中轉站就請它代轉握手（聲音本身不經過中轉站）；沒設定中轉站才直接打。
     *  直接打回 403 的話，先確認這支手機的網路連得到 OpenAI。 */
    fun sdp(ctx: Context, offer: String, key: String, model: String): String =
        if (Relay.configured(ctx)) viaRelay(ctx, offer, key) else direct(offer, key, model)

    /** 查東西（看天氣／身體／在哪、翻記憶、上網查）：都由中轉站做，這裡只轉送。慢（上網查要十幾秒），所以呼叫的人放背景執行緒。 */
    fun tool(ctx: Context, name: String, args: String): String = runCatching {
        if (!Relay.configured(ctx)) return "中轉站沒設定，查不到。"
        val c = (URL(Relay.url(ctx) + "/rt/tool").openConnection() as HttpURLConnection).apply {
            requestMethod = "POST"; doOutput = true; connectTimeout = 15_000; readTimeout = 60_000
            setRequestProperty("Authorization", "Bearer ${Relay.token(ctx)}")
            setRequestProperty("Content-Type", "application/json")
        }
        val a = runCatching { JSONObject(args) }.getOrDefault(JSONObject())
        c.outputStream.use { it.write(JSONObject().put("name", name).put("args", a).toString().toByteArray()) }
        val body = (if (c.responseCode in 200..299) c.inputStream else c.errorStream)?.bufferedReader()?.readText().orEmpty()
        runCatching { JSONObject(body).optString("text") }.getOrNull()?.takeIf { it.isNotBlank() } ?: "這次查不到（${c.responseCode}）。"
    }.getOrElse { "這次查不到（${it.message}）。" }

    private fun viaRelay(ctx: Context, offer: String, key: String): String = runCatching {
        val c = (URL(Relay.url(ctx) + "/rt/sdp").openConnection() as HttpURLConnection).apply {
            requestMethod = "POST"; doOutput = true; connectTimeout = 15_000; readTimeout = 30_000
            setRequestProperty("Authorization", "Bearer ${Relay.token(ctx)}")
            setRequestProperty("Content-Type", "application/json")
        }
        c.outputStream.use { it.write(JSONObject().put("sdp", offer).put("key", key).toString().toByteArray()) }
        val ok = c.responseCode in 200..299
        val body = (if (ok) c.inputStream else c.errorStream)?.bufferedReader()?.readText().orEmpty()
        val j = runCatching { JSONObject(body) }.getOrNull()
        if (ok && j?.optString("sdp").orEmpty().startsWith("v=")) j!!.optString("sdp") else "ERR relay ${c.responseCode} ${body.take(300)}"
    }.getOrElse { "ERR relay ${it.message}" }

    private fun direct(offer: String, key: String, model: String): String = runCatching {
        val u = URL("https://api.openai.com/v1/realtime/calls" + if (model.isNotBlank()) "?model=$model" else "")
        val c = (u.openConnection() as HttpURLConnection).apply {
            requestMethod = "POST"; doOutput = true; connectTimeout = 15_000; readTimeout = 20_000
            setRequestProperty("Authorization", "Bearer $key")
            setRequestProperty("Content-Type", "application/sdp")
        }
        c.outputStream.use { it.write(offer.toByteArray()) }
        val ok = c.responseCode in 200..299
        val body = (if (ok) c.inputStream else c.errorStream)?.bufferedReader()?.readText().orEmpty()
        if (ok) body else "ERR ${c.responseCode} ${body.take(300)}"
    }.getOrElse { "ERR ${it.message}" }
}
