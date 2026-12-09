package com.example.watchbridge.phone

import android.content.Context
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.net.HttpURLConnection
import java.net.URL


object Voice {
    private const val PASS = "即時語音.json"
    private const val LOG = "即時語音紀錄.jsonl"

    fun savePass(ctx: Context, o: JSONObject) { runCatching { File(ctx.filesDir, PASS).writeText(o.toString()) } }

    fun pass(ctx: Context): String = runCatching { File(ctx.filesDir, PASS).readText() }.getOrDefault("")

    @Synchronized
    fun log(ctx: Context, line: String): Boolean = runCatching {
        val o = JSONObject(line)   // 確定是一筆 JSON 才收
        File(ctx.filesDir, LOG).appendText(o.toString() + "\n")
    }.isSuccess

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

    /** WebRTC 握手。12-06 實測：手機 App 如果不走 VPN（例如為了控區網裡的燈被排除），所在地區 OpenAI 不服務時會 403 unsupported_country。
     *  所以有中轉站（Cloud Run，台灣）就請它代轉握手；聲音本身不經過中轉站。沒設定中轉站才直接打。 */
    fun sdp(ctx: Context, offer: String, key: String, model: String): String =
        if (Relay.configured(ctx)) viaRelay(ctx, offer, key) else direct(offer, key, model)

    /** 12-06 查東西（看天氣／身體／在哪、翻記憶、上網查）：都由中轉站做，這裡只轉送。慢（上網查要十幾秒），所以呼叫的人放背景執行緒。 */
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
