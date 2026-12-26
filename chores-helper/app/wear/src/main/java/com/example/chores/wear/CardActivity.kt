package com.example.chores.wear

import android.app.Activity
import android.content.Intent
import android.graphics.Color
import android.graphics.Typeface
import android.os.Bundle
import android.view.Gravity
import android.view.WindowManager
import android.widget.Button
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import org.json.JSONObject

/**
 * 跳出來的卡片：字放大、亮螢幕、唸出來。按鈕看是什麼卡：
 *   reply／note（阿寶回你、通知）：🔊 再聽　🎤 再問　👌 好
 *   ask（電腦上的 Claude 問你）：選項按鈕（最多 4 個）＋ 🎤 講
 *   chore（家務）：✅ 好了　🙅 做不到（→ 選理由或 🎤 講）　⏰ 晚點
 * 按了 → 「送出中…」→ 手機回「送到了」→ 震一下「已送出 💜」→ 自己關掉。
 * 為什麼要整張跳出來：錶上只震一下、留一則通知，還要自己滑下去找，多半就算了。直接看到字和按鈕，抬手就能按完。
 */
class CardActivity : Activity() {
    private lateinit var card: JSONObject
    private lateinit var col: LinearLayout
    private var ears: Ears? = null
    private var waitingAck = ""

    companion object {
        fun title(kind: String) = when (kind) {
            "ask" -> "💻 Claude 問你"; "chore" -> "🧺 家務"; "note" -> "⌚ 阿寶"; else -> "⌚ 阿寶回你"
        }
        val REASONS = listOf("在忙，晚點做", "東西沒了")
    }

    override fun onCreate(b: Bundle?) {
        super.onCreate(b)
        setShowWhenLocked(true); setTurnScreenOn(true)
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        load(intent)
    }

    override fun onNewIntent(i: Intent) { super.onNewIntent(i); setIntent(i); load(i) }

    private fun load(i: Intent) {
        card = runCatching { JSONObject(i.getStringExtra("card") ?: "{}") }.getOrDefault(JSONObject())
        Bus.onAck = { j -> onAck(j) }
        draw()
        if (card.optBoolean("speak", true)) Voice.say(this, card.optString("text"))
        window.decorView.removeCallbacks(autoOff)
        window.decorView.postDelayed(autoOff, 90_000)   // 一分半沒動就讓螢幕可以熄（卡片還在通知裡）
    }

    private val autoOff = Runnable { window.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON) }

    private fun draw(extra: (LinearLayout) -> Unit = { buttons(it) }) {
        col = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; gravity = Gravity.CENTER_HORIZONTAL; setPadding(28, 40, 28, 60) }
        col.addView(TextView(this).apply {
            text = title(card.optString("kind")) + (if (card.optInt("n", 1) > 1) "（第 ${card.optInt("n")} 次）" else "")
            textSize = 14f; setTextColor(Color.LTGRAY); gravity = Gravity.CENTER
        })
        col.addView(TextView(this).apply {
            text = card.optString("text"); textSize = 20f; setTypeface(null, Typeface.BOLD)
            setTextColor(Color.WHITE); gravity = Gravity.CENTER; setPadding(0, 10, 0, 16)
        })
        extra(col)
        setContentView(ScrollView(this).apply { setBackgroundColor(Color.BLACK); addView(col) })
    }

    private fun btn(label: String, onClick: () -> Unit) = col.addView(Button(this).apply {
        text = label; isAllCaps = false; textSize = 15f; setOnClickListener { onClick() }
    }, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT).apply { topMargin = 6 })

    private fun buttons(c: LinearLayout) {
        when (card.optString("kind")) {
            "ask" -> {
                val ch = card.optJSONArray("choices")
                for (k in 0 until (ch?.length() ?: 0)) { val o = ch!!.getString(k); btn(o) { answer(o) } }
                btn("🎤 講") { speakAnswer { answer(it) } }
            }
            "chore" -> {
                btn("✅ 好了") { chore("done", "") }
                btn("🙅 做不到") { reasons() }
                btn("⏰ 晚點") { chore("later", "") }
            }
            else -> {
                btn("🔊 再聽") { Voice.say(this, card.optString("text")) }
                btn("🎤 再問") { startActivity(Intent(this, TalkActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)); finish() }
                btn("👌 好") { finish() }
            }
        }
    }

    /** 🙅 第二步：選理由。不給任何系統建議回覆（以前錶上點了「好的」，變成「做不到——『好的』」）。 */
    private fun reasons() = draw { c ->
        c.addView(TextView(this).apply { text = "為什麼做不到？"; textSize = 15f; setTextColor(Color.WHITE); gravity = Gravity.CENTER })
        for (r in REASONS) btn(r) { chore("cant", r) }
        btn("🎤 自己講") { speakAnswer { chore("cant", it) } }
        btn("不說理由") { chore("cant", "") }
    }

    private fun speakAnswer(then: (String) -> Unit) {
        Voice.stop()
        draw { c -> c.addView(TextView(this).apply { text = "🎤 我在聽…（講完停一下）"; textSize = 15f; setTextColor(Color.CYAN); gravity = Gravity.CENTER }) }
        ears?.close()
        ears = Ears(this, onPartial = {}, onFinal = { then(it) }, onError = { msg -> draw { c ->
            c.addView(TextView(this).apply { text = msg; setTextColor(Color.YELLOW); gravity = Gravity.CENTER }); buttons(c) } })
        ears?.start()
    }

    private fun answer(text: String) = sendNow(Link.ANSWER, JSONObject().put("ask_id", card.optString("ask_id")).put("answer", text), "answer", "回答：$text")

    private fun chore(ans: String, reason: String) = sendNow(Link.CHORE,
        JSONObject().put("task", card.optString("task")).put("ans", ans).put("reason", reason), "chore",
        when (ans) { "done" -> "✅ 好了"; "cant" -> "🙅 做不到" + (if (reason.isNotEmpty()) "：$reason" else ""); else -> "⏰ 30 分鐘後再叫你" })

    private fun sendNow(path: String, body: JSONObject, what: String, line: String) {
        Voice.stop()
        waitingAck = what
        draw { c -> c.addView(TextView(this).apply { text = "送出中…\n$line"; textSize = 15f; setTextColor(Color.LTGRAY); gravity = Gravity.CENTER }) }
        Link.send(this, path, body) { err -> waitingAck = ""; done("沒送出去：$err", ok = false) }
        window.decorView.postDelayed({ if (waitingAck.isNotEmpty()) done("手機沒回音，可能還在重送", ok = false) }, 15_000)
    }

    private fun onAck(j: JSONObject) {
        if (waitingAck.isEmpty() || j.optString("what") != waitingAck) return
        waitingAck = ""
        if (j.optBoolean("ok")) done("已送出 💜", ok = true) else done(j.optString("err"), ok = false)
    }

    private fun done(msg: String, ok: Boolean) {
        if (ok) Buzz.tick(this)
        draw { c -> c.addView(TextView(this).apply { text = msg; textSize = 17f; setTextColor(if (ok) Color.GREEN else Color.YELLOW); gravity = Gravity.CENTER }) }
        window.decorView.postDelayed({ finish() }, if (ok) 1500 else 4000)
    }

    override fun onDestroy() { ears?.close(); super.onDestroy() }
}
