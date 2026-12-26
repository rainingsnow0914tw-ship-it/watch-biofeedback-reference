package com.example.watchbridge.phone

import android.Manifest
import android.annotation.SuppressLint
import android.app.Activity
import android.content.Context
import android.content.Intent
import android.os.Bundle
import android.os.VibrationEffect
import android.os.Vibrator
import android.speech.RecognizerIntent
import android.view.View
import android.view.WindowInsets
import android.view.WindowManager
import android.content.pm.PackageManager
import android.webkit.JavascriptInterface
import android.webkit.PermissionRequest
import android.webkit.WebChromeClient
import android.webkit.WebView
import org.json.JSONArray
import org.json.JSONObject
import java.io.File

/**
 * 「阿寶」手機畫面：聊天、今天、控制、問題單。畫面在 assets/home/index.html，這裡只做橋。
 *
 * 在手機上打的字，走跟手錶同一條路（記進 WearReceiver.SAID_FILE → 電腦來拿），阿寶的回話由 /say 另外記一份過來。
 * 這樣電腦那邊只要認一個入口，不用管話是從錶還是從手機來的。
 */
class HomeActivity : Activity() {
    private lateinit var web: WebView
    private var pendingMic: PermissionRequest? = null   // 即時語音：網頁正在等麥克風權限的那個請求

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(b: Bundle?) {
        super.onCreate(b)
        window.setDecorFitsSystemWindows(false)
        web = WebView(this)
        web.settings.javaScriptEnabled = true
        web.settings.domStorageEnabled = true
        web.overScrollMode = View.OVER_SCROLL_NEVER
        web.addJavascriptInterface(Bridge(), "Abao")
        web.settings.mediaPlaybackRequiresUserGesture = false
        web.webChromeClient = object : WebChromeClient() {   // 即時語音：網頁要麥克風 → 有權限就給，沒有就問一次
            override fun onPermissionRequest(r: PermissionRequest) = runOnUiThread {
                if (!r.resources.contains(PermissionRequest.RESOURCE_AUDIO_CAPTURE)) r.deny()
                else if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED) r.grant(arrayOf(PermissionRequest.RESOURCE_AUDIO_CAPTURE))
                else { pendingMic = r; requestPermissions(arrayOf(Manifest.permission.RECORD_AUDIO), 8) }
            }
        }
        setContentView(web)
        bars()
        web.setOnApplyWindowInsetsListener { _, i ->
            val bars = i.getInsets(WindowInsets.Type.systemBars() or WindowInsets.Type.displayCutout())
            val ime = i.getInsets(WindowInsets.Type.ime())
            val d = resources.displayMetrics.density
            js("window.insets&&insets(${bars.top / d},${maxOf(bars.bottom, ime.bottom) / d},${ime.bottom > 0})")
            i
        }
        web.loadUrl("file:///android_asset/home/index.html")
    }

    /** 系統列透明、深色圖示（有的手機在深色模式下會把主題設定蓋回去，所以在畫面出來後再設一次） */
    private fun bars() = window.decorView.post {
        window.isNavigationBarContrastEnforced = false
        @Suppress("DEPRECATION")
        window.navigationBarColor = 0
        window.decorView.windowInsetsController?.setSystemBarsAppearance(24, 24)
    }

    override fun onResume() { super.onResume(); bars(); web.onResume(); web.requestApplyInsets() }
    override fun onPause() { web.onPause(); super.onPause() }
    private fun js(s: String) = runOnUiThread { web.evaluateJavascript(s, null) }

    override fun onRequestPermissionsResult(req: Int, perms: Array<out String>, res: IntArray) {
        super.onRequestPermissionsResult(req, perms, res)
        if (req == 8) pendingMic?.let { if (res.firstOrNull() == PackageManager.PERMISSION_GRANTED) it.grant(arrayOf(PermissionRequest.RESOURCE_AUDIO_CAPTURE)) else it.deny() }
        if (req == 8) pendingMic = null
    }

    @Deprecated("Deprecated in Java")
    override fun onActivityResult(req: Int, res: Int, data: Intent?) {
        super.onActivityResult(req, res, data)
        val t = data?.getStringArrayListExtra(RecognizerIntent.EXTRA_RESULTS)?.firstOrNull().orEmpty()
        if (req == 7 && t.isNotBlank()) js("window.heard&&heard(${JSONObject.quote(t)})")
    }

    inner class Bridge {
        @JavascriptInterface fun ready() = runOnUiThread { web.requestApplyInsets() }
        /** 觸感互動：摸、搔、按住時震一下。pattern＝「震,停,震…」毫秒，最多 2 秒。 */
        @JavascriptInterface fun buzz(pattern: String): Boolean = runCatching {
            val ms = pattern.split(",").mapNotNull { it.trim().toLongOrNull()?.coerceIn(0, 800) }.take(12)
            if (ms.isEmpty() || ms.sum() > 2000) return false
            @Suppress("DEPRECATION") val v = applicationContext.getSystemService(Context.VIBRATOR_SERVICE) as Vibrator
            v.vibrate(VibrationEffect.createWaveform((listOf(0L) + ms).toLongArray(), -1)); true
        }.getOrDefault(false)
        @JavascriptInterface fun send(text: String): Boolean = Chat.her(applicationContext, text)
        @JavascriptInterface fun history(): String = Chat.history(applicationContext).toString()
        @JavascriptInterface fun body(): String = runCatching { BodyNow.snapshot(applicationContext).toString() }.getOrDefault("{}")
        @JavascriptInterface fun lamp(): String = runCatching { Lamp.toggle(applicationContext).toString() }.getOrDefault("{\"ok\":false}")
        @JavascriptInterface fun mic(): Boolean = runCatching {
            @Suppress("DEPRECATION")
            startActivityForResult(Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH)
                .putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
                .putExtra(RecognizerIntent.EXTRA_LANGUAGE, "zh-TW"), 7)
        }.isSuccess
        @JavascriptInterface fun pic(): String = runCatching { File(applicationContext.filesDir, "新圖.txt").readText() }.getOrDefault("")
        @JavascriptInterface fun home(): String = HomeData.read(applicationContext).toString()
        /** 即時語音：電腦送來的通行證（很快就失效，裡面帶著阿寶的記憶）、聊完的逐字稿、跟 OpenAI 交換連線資料。 */
        @JavascriptInterface fun rt(): String = Voice.pass(applicationContext)
        // 螢幕逾時一關，Activity 就暫停、WebView 跟著停，麥克風和通話一起斷 ——
        //   所以通話中讓螢幕保持亮著、亮度調暗省電；掛斷就恢復。
        @JavascriptInterface fun awake(on: Boolean) = runOnUiThread {
            val lp = window.attributes
            if (on) { window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON); lp.screenBrightness = 0.08f }
            else { window.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON); lp.screenBrightness = WindowManager.LayoutParams.BRIGHTNESS_OVERRIDE_NONE }
            window.attributes = lp
        }
        @JavascriptInterface fun rtLog(line: String): Boolean = Voice.log(applicationContext, line)
        @JavascriptInterface fun rtSdp(offer: String, key: String, model: String): String = Voice.sdp(applicationContext, offer, key, model)
        /** 查東西：背景做完再叫網頁的 rtToolDone(id, 結果)，聊天不會卡住。 */
        @JavascriptInterface fun rtTool(id: String, name: String, args: String): Boolean {
            Thread { val r = Voice.tool(applicationContext, name, args); js("window.rtToolDone&&rtToolDone(${JSONObject.quote(id)},${JSONObject.quote(r)})") }.start()
            return true
        }
        @JavascriptInterface fun answer(t: String, label: String, ok: Boolean, text: String): Boolean = HomeData.answer(applicationContext, t, label, ok, text)
    }
}

/** 問題單、這週解讀、今天的單子：電腦定時送最新的來，順便把答案帶回去。只留在手機和家裡電腦。 */
object HomeData {
    private const val DATA = "首頁.json"
    private const val ANS = "答案.json"
    private fun load(ctx: Context, n: String) = runCatching { JSONObject(File(ctx.filesDir, n).readText()) }.getOrDefault(JSONObject())
    private fun save(ctx: Context, n: String, o: JSONObject) = runCatching { File(ctx.filesDir, n).writeText(o.toString()) }.isSuccess

    @Synchronized
    fun sync(ctx: Context, p: JSONObject): JSONArray {
        val ans = load(ctx, ANS); val keep = JSONObject(); val out = JSONArray()
        p.optString("pic").takeIf { it.isNotEmpty() }?.let { File(ctx.filesDir, "新圖.txt").writeText(it) }; p.remove("pic")
        p.optJSONObject("rt")?.let { Voice.savePass(ctx, it) }; p.remove("rt")   // 即時語音通行證另外存，不跟首頁資料混
        val quiz = p.optJSONArray("quiz") ?: JSONArray()
        for (i in 0 until quiz.length()) {
            val t = quiz.optJSONObject(i)?.optString("t").orEmpty()
            ans.optJSONObject(t)?.let { keep.put(t, it); if (System.currentTimeMillis() - it.optLong("at") > 120_000) out.put(it) }   // 按完兩分鐘才收：人可能還在打「其實是…」
        }
        save(ctx, DATA, p); save(ctx, ANS, keep)
        return out
    }

    @Synchronized
    fun read(ctx: Context): JSONObject = load(ctx, DATA).put("answers", load(ctx, ANS))

    @Synchronized
    fun answer(ctx: Context, t: String, label: String, ok: Boolean, text: String): Boolean {
        val a = load(ctx, ANS)
        a.put(t, JSONObject().put("t", t).put("at", System.currentTimeMillis()).put("label", label).put("ans", JSONObject().put("ok", ok).put("text", text.trim().take(40))))
        return save(ctx, ANS, a)
    }
}

/** 對話：使用者說的沿用 WearReceiver 的檔，阿寶說的另記一份。只留在手機裡。 */
object Chat {
    private const val REPLY = "阿寶說的.jsonl"

    fun her(ctx: Context, raw: String): Boolean {
        val text = raw.trim().take(500)
        if (text.isEmpty()) return false
        val now = System.currentTimeMillis()
        val line = JSONObject().put("t_recv", now).put("t_watch", now).put("text", text).put("node", "phone-ui")
        val ok = runCatching { File(ctx.filesDir, WearReceiver.SAID_FILE).appendText(line.toString() + "\n") }.isSuccess
        runCatching { Relay.onSaid(ctx, text, now, "phone-ui") }
        return ok
    }

    @Synchronized
    fun abao(ctx: Context, text: String) {
        runCatching {
            val f = File(ctx.filesDir, REPLY)
            if (f.length() > 400_000) f.writeText(f.readLines().takeLast(300).joinToString("\n") + "\n")
            f.appendText(JSONObject().put("t", System.currentTimeMillis()).put("text", text).toString() + "\n")
        }
    }

    fun history(ctx: Context): JSONArray {
        fun tail(name: String) = runCatching { File(ctx.filesDir, name).useLines { it.toList().takeLast(40) } }.getOrDefault(emptyList())
            .mapNotNull { runCatching { JSONObject(it) }.getOrNull() }
        val all = tail(WearReceiver.SAID_FILE).map { Triple(it.optLong("t_recv"), "her", it.optString("text")) } +
            tail(REPLY).map { Triple(it.optLong("t"), "abao", it.optString("text")) }
        val out = JSONArray()
        all.sortedBy { it.first }.takeLast(50).forEach { out.put(JSONObject().put("t", it.first).put("who", it.second).put("text", it.third)) }
        return out
    }
}
