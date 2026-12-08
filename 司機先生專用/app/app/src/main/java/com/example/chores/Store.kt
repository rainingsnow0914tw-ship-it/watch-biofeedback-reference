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

    // ── 跟信箱講話 ──
    private fun open(ctx: Context, path: String, method: String): HttpURLConnection =
        (URL(url(ctx) + path).openConnection() as HttpURLConnection).apply {
            requestMethod = method
            connectTimeout = 10_000; readTimeout = 15_000
            setRequestProperty("Authorization", "Bearer ${token(ctx)}")
            setRequestProperty("Content-Type", "application/json; charset=utf-8")
        }

    fun get(ctx: Context, path: String): JSONObject {
        val c = open(ctx, path, "GET")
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
