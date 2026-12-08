package com.example.chores.wear

import android.Manifest
import android.app.Activity
import android.content.pm.PackageManager
import android.graphics.Color
import android.graphics.Typeface
import android.os.Bundle
import android.view.Gravity
import android.view.WindowManager
import android.widget.LinearLayout
import android.widget.TextView
import org.json.JSONObject

/**
 * 按兩下側鍵 → 這個畫面：馬上開始聽 → 邊聽邊出字 → 講完（停 2.5 秒，或點一下螢幕）自動送給電腦上的阿寶
 * → 「阿寶在查…」→ 回答來了會跳卡片、唸出來（CardActivity）。查的時候可以把手放下。
 */
class TalkActivity : Activity() {
    private lateinit var big: TextView
    private lateinit var small: TextView
    private var ears: Ears? = null
    private var state = "idle"     // listening → sending → waiting → idle

    override fun onCreate(b: Bundle?) {
        super.onCreate(b)
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        Voice.warm(this)
        val col = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL; gravity = Gravity.CENTER; setPadding(36, 36, 36, 36)
            setBackgroundColor(Color.BLACK)
            setOnClickListener { tap() }
        }
        big = TextView(this).apply { textSize = 22f; setTypeface(null, Typeface.BOLD); gravity = Gravity.CENTER; setTextColor(Color.WHITE) }
        small = TextView(this).apply { textSize = 14f; gravity = Gravity.CENTER; setTextColor(Color.LTGRAY); setPadding(0, 12, 0, 0) }
        col.addView(big); col.addView(small)
        setContentView(col)
        Bus.onAck = { j -> onAck(j) }
        if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) != PackageManager.PERMISSION_GRANTED)
            requestPermissions(arrayOf(Manifest.permission.RECORD_AUDIO, Manifest.permission.POST_NOTIFICATIONS), 1)
        else listen()
    }

    override fun onRequestPermissionsResult(rc: Int, p: Array<out String>, g: IntArray) {
        if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED) listen()
        else show("要麥克風權限", "到錶的設定 → 應用程式 → 阿寶 → 權限，打開麥克風")
    }

    override fun onNewIntent(i: android.content.Intent) { super.onNewIntent(i); if (state != "listening") listen() }   // 再按兩下側鍵＝再問一次

    private fun listen() {
        Voice.stop()
        state = "listening"
        show("🎤 我在聽…", "講完停一下，或點螢幕")
        ears?.close()
        ears = Ears(this, onPartial = { big.text = it },
            onFinal = { text -> send(text) },
            onError = { msg -> state = "idle"; show("😶", "$msg\n點螢幕再聽一次") })
        ears?.start()
    }

    private fun tap() = when (state) {
        "listening" -> { ears?.finish(); Unit }
        "waiting", "sending" -> finish()            // 不用等，回答來了會自己跳
        else -> listen()
    }

    private fun send(text: String) {
        state = "sending"
        show("「$text」", "送給阿寶…")
        Link.send(this, Link.SAY, JSONObject().put("text", text)) { err -> state = "idle"; show("沒送出去", "$err\n點螢幕再試") }
    }

    private fun onAck(j: JSONObject) {
        if (j.optString("what") != "say" || state != "sending") return
        if (j.optBoolean("ok")) {
            state = "waiting"
            Buzz.tick(this)
            small.text = "阿寶在查…可以把手放下，好了會震、會唸給你聽"
            window.decorView.postDelayed({ if (state == "waiting") finish() }, 8000)
        } else { state = "idle"; show("沒送到電腦", j.optString("err") + "\n點螢幕再試") }
    }

    private fun show(a: String, b: String) { big.text = a; small.text = b }

    override fun onDestroy() { ears?.close(); if (Bus.onAck != null) Bus.onAck = null; super.onDestroy() }
}
