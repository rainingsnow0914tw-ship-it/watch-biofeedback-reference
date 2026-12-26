package com.example.chores

import android.app.Activity
import android.app.AlertDialog
import android.content.Intent
import android.graphics.Typeface
import android.os.Bundle
import android.view.Gravity
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.TextView

/**
 * 跳出來的大卡片（通知的全螢幕 intent）：螢幕關著／鎖著也會亮起來顯示，三顆大鈕。
 * 為什麼：三星會把這支 App 的通知只放進通知欄、不跳出來。只震一下，手上正忙的人不知道是什麼事，
 *   也不會特地去把通知欄拉下來看，等於沒叫到。要一眼就看到是什麼事、旁邊就有按鈕。
 * Android 14 以上，全螢幕卡片要使用者在設定裡允許（MainActivity 有一顆鈕帶他去）；沒允許就退回一般的彈出通知。
 */
class TaskActivity : Activity() {
    override fun onCreate(b: Bundle?) {
        super.onCreate(b)
        setShowWhenLocked(true); setTurnScreenOn(true)
        draw()
    }

    override fun onNewIntent(i: Intent) { super.onNewIntent(i); setIntent(i); draw() }

    private fun draw() {
        val task = intent.getStringExtra("task") ?: return finish()
        val text = intent.getStringExtra("text") ?: ""
        val n = intent.getIntExtra("n", 1)
        val col = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL; gravity = Gravity.CENTER; setPadding(56, 96, 56, 96)
        }
        col.addView(TextView(this).apply {
            this.text = if (n > 1) "第 $n 次提醒" else "派了一件事給你"; textSize = 20f; gravity = Gravity.CENTER
        })
        col.addView(TextView(this).apply {
            this.text = text; textSize = 34f; setTypeface(null, Typeface.BOLD); gravity = Gravity.CENTER; setPadding(0, 32, 0, 64)
        })
        for ((label, ans) in listOf("✅ 好了" to "done", "🙅 做不到" to "cant", "⏰ 晚點" to "later")) {
            col.addView(Button(this).apply {
                this.text = label; textSize = 24f; isAllCaps = false
                setOnClickListener {
                    if (ans == "cant") askReason(this@TaskActivity, task, text) { finish() }
                    else { startForegroundService(Notify.serviceIntent(this@TaskActivity, task, ans)); finish() }
                }
            }, LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT).apply { topMargin = 24 })
        }
        setContentView(col)
    }

    companion object {
        /** 🙅 的理由：固定選項＋自己打。不給任何「好的」之類的建議，免得意思顛倒。 */
        fun askReason(a: Activity, task: String, what: String, after: () -> Unit) {
            val items = (Notify.REASONS + listOf("✏️ 自己打", "不說理由")).toTypedArray()
            AlertDialog.Builder(a).setTitle("為什麼做不到？").setItems(items) { _, i ->
                when (items[i]) {
                    "✏️ 自己打" -> {
                        val box = EditText(a).apply { hint = "例如：店休息" }
                        AlertDialog.Builder(a).setTitle("為什麼做不到？").setView(box)
                            .setPositiveButton("送出") { _, _ -> send(a, task, box.text.toString().trim()); after() }
                            .setNegativeButton("取消", null).show()
                    }
                    "不說理由" -> { send(a, task, ""); after() }
                    else -> { send(a, task, items[i]); after() }
                }
            }.show()
        }

        private fun send(a: Activity, task: String, reason: String) {
            a.startForegroundService(Notify.serviceIntent(a, task, "cant", reason))
        }
    }
}
