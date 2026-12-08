package com.example.chores

import android.Manifest
import android.app.Activity
import android.content.BroadcastReceiver
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.app.NotificationManager
import android.net.Uri
import android.os.Build
import android.provider.Settings
import android.graphics.Typeface
import android.os.Bundle
import android.text.InputType
import android.view.Gravity
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast
import org.json.JSONObject

/**
 * 一個畫面：
 *   ① 設定：信箱網址＋鑰匙（電腦跑 `python chores.py init` 印出來的那兩行）。貼上、按「存起來」。
 *   ② 信箱狀態＋還沒做完的事（每件也有三顆鈕，萬一通知被滑掉了還能按）。
 * 也可以用 adb 帶進來，不用在手機上打字：
 *   adb shell am start -n com.example.chores/.MainActivity --es url <網址> --es token <鑰匙>
 */
class MainActivity : Activity() {
    override fun onCreate(b: Bundle?) {
        super.onCreate(b)
        val url = intent.getStringExtra("url"); val token = intent.getStringExtra("token")
        if (!url.isNullOrBlank() && !token.isNullOrBlank()) Store.setConfig(this, url, token)
        if (checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED)
            requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), 1)
        MailboxService.start(this)
    }

    override fun onResume() { super.onResume(); draw() }

    private fun draw() {
        val col = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL; setPadding(48, 64, 48, 48) }
        col.addView(TextView(this).apply { text = "🧺 家務派工"; textSize = 26f; setTypeface(null, Typeface.BOLD) })
        col.addView(TextView(this).apply {
            text = "家裡的電腦會把家務派到這裡，有配對三星手錶的話錶上也會跳。\n" +
                "按 ✅ 好了、🙅 做不到（可以講理由）、⏰ 晚點，回答會原話轉告派工的人。\n\n" +
                "信箱：${Store.status(this@MainActivity)}"
            textSize = 16f; setPadding(0, 16, 0, 24)
        })
        setupBox(col)
        popupBox(col)
        val open = Store.open(this)
        if (Store.configured(this) && open.length() == 0)
            col.addView(TextView(this).apply { text = "現在沒有要做的事 🎉"; textSize = 18f; setPadding(0, 24, 0, 0) })
        for (task in open.keys()) {
            val o: JSONObject = open.getJSONObject(task)
            col.addView(TextView(this).apply { text = o.getString("text"); textSize = 20f; setPadding(0, 24, 0, 8) })
            val row = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.START }
            for ((label, ans) in listOf("✅ 好了" to "done", "🙅 做不到" to "cant", "⏰ 晚點" to "later")) {
                row.addView(Button(this).apply { text = label; setOnClickListener { press(task, ans) } })
            }
            col.addView(row)
        }
        setContentView(ScrollView(this).apply { addView(col) })
    }

    /** 設定欄。設好之後縮成一行「已設定 ✏️ 改」，免得每次打開都看到鑰匙。 */
    private fun setupBox(col: LinearLayout) {
        if (Store.configured(this) && !editing) {
            col.addView(Button(this).apply {
                text = "✏️ 改信箱網址／鑰匙（現在：${Store.url(this@MainActivity)}）"
                isAllCaps = false
                setOnClickListener { editing = true; draw() }
            })
            return
        }
        col.addView(TextView(this).apply { text = "① 信箱網址"; textSize = 16f; setTypeface(null, Typeface.BOLD) })
        val urlBox = EditText(this).apply {
            hint = "http://192.168.0.23:8080 或 https://….run.app"
            setText(Store.url(this@MainActivity)); inputType = InputType.TYPE_TEXT_VARIATION_URI
        }
        col.addView(urlBox); col.addView(pasteBtn(urlBox))
        col.addView(TextView(this).apply { text = "② 鑰匙（手機用的那把）"; textSize = 16f; setTypeface(null, Typeface.BOLD); setPadding(0, 16, 0, 0) })
        val tokBox = EditText(this).apply {
            hint = "chores.py init 印出來的「鑰匙」"
            setText(Store.token(this@MainActivity))
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD
        }
        col.addView(tokBox); col.addView(pasteBtn(tokBox))
        col.addView(Button(this).apply {
            text = "💾 存起來，開始收家務"
            setOnClickListener {
                val u = urlBox.text.toString().trim(); val t = tokBox.text.toString().trim()
                if (!(u.startsWith("http://") || u.startsWith("https://")) || t.isEmpty()) {
                    Toast.makeText(this@MainActivity, "網址要 http:// 或 https:// 開頭，鑰匙不能空白", Toast.LENGTH_LONG).show()
                    return@setOnClickListener
                }
                Store.setConfig(this@MainActivity, u, t)
                Store.setSince(this@MainActivity, 0L)
                Store.setStatus(this@MainActivity, "剛設定好，連線中…")
                editing = false
                MailboxService.start(this@MainActivity)
                window.decorView.postDelayed({ draw() }, 2500)   // 等它第一次看完信箱，狀態列才有東西
                draw()
            }
        })
    }

    private fun pasteBtn(box: EditText) = Button(this).apply {
        text = "📋 從剪貼簿貼上"; isAllCaps = false
        setOnClickListener {
            val clip = getSystemService(ClipboardManager::class.java).primaryClip
            val s = clip?.takeIf { it.itemCount > 0 }?.getItemAt(0)?.coerceToText(this@MainActivity)?.toString()?.trim()
            if (s.isNullOrEmpty()) Toast.makeText(this@MainActivity, "剪貼簿是空的", Toast.LENGTH_SHORT).show() else box.setText(s)
        }
    }

    /** 畫面上的鈕。🙅 跟大卡片一樣先問理由。 */
    private fun press(task: String, ans: String) {
        if (ans == "cant") {
            TaskActivity.askReason(this, task, Store.textOf(this, task)) { window.decorView.postDelayed({ draw() }, 300) }
            return
        }
        startForegroundService(Notify.serviceIntent(this, task, ans))
        window.decorView.postDelayed({ draw() }, 300)
    }

    /** Android 14 以上，「跳出大卡片」要使用者自己允許；沒允許只會是一般的通知。 */
    private fun popupBox(col: LinearLayout) {
        if (Build.VERSION.SDK_INT < 34) return
        if (getSystemService(NotificationManager::class.java).canUseFullScreenIntent()) return
        col.addView(Button(this).apply {
            text = "📣 允許家務「跳出大卡片」（不然只會進通知欄）"; isAllCaps = false
            setOnClickListener {
                startActivity(Intent(Settings.ACTION_MANAGE_APP_USE_FULL_SCREEN_INTENT, Uri.parse("package:$packageName")))
            }
        })
    }

    companion object { private var editing = false }
}

class BootReceiver : BroadcastReceiver() {
    override fun onReceive(ctx: Context, i: Intent) {
        if (Store.configured(ctx)) MailboxService.start(ctx)
    }
}
