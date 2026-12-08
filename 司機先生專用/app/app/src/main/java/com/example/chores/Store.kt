package com.example.chores

import android.content.Context
import org.json.JSONArray
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL

/**
 * 設定、還沒做完的任務、還沒送出去的回答，全放 SharedPreferences（一支 App 一個檔，別的 App 讀不到）。
 * 網址和鑰匙：打開 App 貼上（MainActivity 的設定欄），或用 adb 帶進來。
 */
object Store {
    private const val PREF = "chores"
    private fun p(ctx: Context) = ctx.getSharedPreferences(PREF, Context.MODE_PRIVATE)

    fun url(ctx: Context) = p(ctx).getString("url", "")!!.trimEnd('/')
    fun token(ctx: Context) = p(ctx).getString("token", "")!!
    fun configured(ctx: Context) = (url(ctx).startsWith("https://") || url(ctx).startsWith("http://")) && token(ctx).isNotEmpty()
    fun setConfig(ctx: Context, url: String, token: String) =
        p(ctx).edit().putString("url", url.trim()).putString("token", token.trim()).apply()

    fun since(ctx: Context) = p(ctx).getLong("since", 0L)
    fun setSince(ctx: Context, v: Long) = p(ctx).edit().putLong("since", v).apply()

    fun status(ctx: Context) = p(ctx).getString("status", "還沒連過")!!
    fun setStatus(ctx: Context, s: String) = p(ctx).edit().putString("status", s).apply()

    /** 還沒做完的任務：task → {text, n} */
    @Synchronized fun open(ctx: Context): JSONObject = JSONObject(p(ctx).getString("open", "{}")!!)
    @Synchronized fun putOpen(ctx: Context, task: String, text: String, n: Int, choices: JSONArray) {
        val o = open(ctx); o.put(task, JSONObject().put("text", text).put("n", n).put("choices", choices))
        p(ctx).edit().putString("open", o.toString()).apply()
    }
    @Synchronized fun removeOpen(ctx: Context, task: String) {
        val o = open(ctx); o.remove(task); p(ctx).edit().putString("open", o.toString()).apply()
    }

    /** 他按了、還沒送到雲端的回答（沒網路時排著，一直重送；雲端用 t_phone 去重）。 */
    @Synchronized fun outbox(ctx: Context): JSONArray = JSONArray(p(ctx).getString("outbox", "[]")!!)
    @Synchronized fun addOutbox(ctx: Context, a: JSONObject) {
        val o = outbox(ctx); o.put(a); p(ctx).edit().putString("outbox", o.toString()).apply()
    }
    @Synchronized fun dropOutbox(ctx: Context, n: Int) {
        val o = outbox(ctx); val keep = JSONArray()
        for (i in n until o.length()) keep.put(o.get(i))
        p(ctx).edit().putString("outbox", keep.toString()).apply()
    }

    /** 按了 🙅、還在等他選理由的：task → {t, what}。2 分鐘沒選就當「沒說理由」送出（MailboxService）。 */
    @Synchronized fun pendingCant(ctx: Context): JSONObject = JSONObject(p(ctx).getString("pcant", "{}")!!)
    @Synchronized fun putPendingCant(ctx: Context, task: String, what: String) {
        val o = pendingCant(ctx); o.put(task, JSONObject().put("t", System.currentTimeMillis()).put("what", what))
        p(ctx).edit().putString("pcant", o.toString()).apply()
    }
    @Synchronized fun takePendingCant(ctx: Context, task: String): JSONObject? {
        val o = pendingCant(ctx); val v = o.optJSONObject(task) ?: return null
        o.remove(task); p(ctx).edit().putString("pcant", o.toString()).apply(); return v
    }

    fun textOf(ctx: Context, task: String): String = open(ctx).optJSONObject(task)?.optString("text") ?: ""

    // ── 跟信箱講話 ──
    private fun open(ctx: Context, path: String, method: String, readMs: Int = 15_000): HttpURLConnection =
        (URL(url(ctx) + path).openConnection() as HttpURLConnection).apply {
            requestMethod = method
            connectTimeout = 10_000; readTimeout = readMs
            setRequestProperty("Authorization", "Bearer ${token(ctx)}")
            setRequestProperty("Content-Type", "application/json; charset=utf-8")
        }

    /** readMs：長輪詢（?wait=25）要給比 25 秒長的讀取逾時。 */
    fun get(ctx: Context, path: String, readMs: Int = 15_000): JSONObject {
        val c = open(ctx, path, "GET", readMs)
        try {
            if (c.responseCode != 200) throw RuntimeException("信箱回 ${c.responseCode}")
            return JSONObject(c.inputStream.bufferedReader(Charsets.UTF_8).readText())
        } finally { c.disconnect() }
    }

    fun post(ctx: Context, path: String, body: JSONObject): JSONObject {
        val c = open(ctx, path, "POST"); c.doOutput = true
        try {
            c.outputStream.use { it.write(body.toString().toByteArray(Charsets.UTF_8)) }
            if (c.responseCode != 200) throw RuntimeException("信箱回 ${c.responseCode}")
            return JSONObject(c.inputStream.bufferedReader(Charsets.UTF_8).readText())
        } finally { c.disconnect() }
    }
}
