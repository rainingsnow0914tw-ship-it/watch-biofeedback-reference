package com.example.watchbridge

import android.app.Activity
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.graphics.Color
import android.os.Bundle
import android.os.CountDownTimer
import android.view.Gravity
import android.widget.Button
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView

/**
 * 🫀 量心電圖／體脂 —— 一次性的探針畫面（2026-10-27 code64）。
 *
 * ## 這頁為什麼存在
 *
 * ECG_ON_DEMAND／BIA_ON_DEMAND 從 08-12 起就在這台錶的能力清單裡（19 種之一），
 * 但我們從沒開過：要手指按著錶框電極才量得到，背景跑不了。
 * 10-27 新錶調查把「文件列有卻說拿不到」當成矛盾 —— 查證後是設計選擇不是政策擋。
 * 這頁就是**真的按一次**，看 SDK 回不回資料、status 是什麼，
 * 給「買不買新錶、要不要做這條線」當依據。目前是探針，不是功能。
 *
 * ## 感測器只能有一個主人
 *
 * 這頁**不自己碰 SDK**（MainActivity 檔頭 08-12 的教訓：兩邊搶會把心率餓死）。
 * 按鈕只送廣播給 CollectorService，由它手上那個 SamsungSensors 去開 tracker；
 * 進度一句話再用廣播送回來顯示。資料走 CollectorService.write 那條路，
 * 跟心率、標記同一個 jsonl，自動享有補送與斷點續傳。
 *
 * ## 手指放哪（三星官方 ECG／BIA 的按法）
 *
 *   ECG：前臂放桌上，另一手的手指**輕按住上方那顆鍵**（Home 鍵）30 秒，不要說話不要動。
 *   BIA：手臂抬到胸口高度，另一手的**中指按上鍵、無名指按下鍵**，兩指同時按住，手指不碰到彼此。
 *
 * 家規：不講醫療判斷。這頁只顯示「收到幾筆／status」，不畫波形、不講心律。
 */
class ProbeActivity : Activity() {

    private lateinit var status: TextView
    private var timer: CountDownTimer? = null

    private val statusRx = object : BroadcastReceiver() {
        override fun onReceive(c: Context?, i: Intent?) {
            val text = i?.getStringExtra("text") ?: return
            status.text = text
            // 服務說結束了（量完／出錯／逾時），倒數就不用繼續騙人。
            if (text.contains("量完") || text.contains("結束") || text.contains("出錯") || text.contains("開不起來")) {
                timer?.cancel(); timer = null
            }
        }
    }

    override fun onCreate(saved: Bundle?) {
        super.onCreate(saved)
        // 量的時候螢幕不能暗：暗掉 app 就凍結（wearos skill 鐵律），30 秒就白按了。
        window.addFlags(android.view.WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        val box = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(24, 28, 24, 40)
            addView(TextView(this@ProbeActivity).apply {
                text = "🫀 量心電圖／體脂"
                textSize = 15f
                setTextColor(Color.parseColor("#E8637A"))
                gravity = Gravity.CENTER
                setPadding(0, 0, 0, 8)
            })
        }
        status = TextView(this).apply {
            text = "按一顆開始。量的時候螢幕會亮著。"
            textSize = 11f
            setTextColor(Color.parseColor("#9BAAA7"))
            gravity = Gravity.CENTER
            setPadding(0, 4, 0, 8)
        }
        box.addView(status)
        box.addView(button("🫀 量心電圖 30 秒", "#E8637A") {
            start("ecg", "手指輕按住上方那顆鍵，不動不說話")
        })
        box.addView(hint("ECG：前臂放桌上，另一手手指**按住上方按鍵**（錶框電極）30 秒。"))
        box.addView(button("⚖️ 量體脂", "#F0B64A") {
            start("bia", "中指按上鍵、無名指按下鍵，兩指同時按住")
        })
        box.addView(hint("BIA：手臂抬到胸口，另一手**中指按上鍵、無名指按下鍵**，兩指不要碰到彼此。"))
        box.addView(hint("只記 SDK 回的原始值與 status，不解讀。"))
        setContentView(ScrollView(this).apply {
            setBackgroundColor(Color.BLACK); addView(box)
        })
    }

    private fun start(kind: String, fingers: String) {
        sendBroadcast(Intent(ACTION).apply {
            setPackage(packageName)
            putExtra("kind", kind)
        })
        status.text = "$fingers\n送出請求…"
        timer?.cancel()
        timer = object : CountDownTimer(SamsungSensors.PROBE_SECONDS * 1000L, 1000L) {
            override fun onTick(ms: Long) {
                val cur = status.text.toString()
                
                val head = cur.substringBefore("\n")
                status.text = "$head\n${ms / 1000} 秒"
            }
            override fun onFinish() = Unit
        }.start()
    }

    private fun button(label: String, color: String, onClick: () -> Unit) = Button(this).apply {
        text = label
        textSize = 14f
        setTextColor(Color.BLACK)
        setBackgroundColor(Color.parseColor(color))
        setOnClickListener { onClick() }
        layoutParams = LinearLayout.LayoutParams(
            LinearLayout.LayoutParams.MATCH_PARENT,
            LinearLayout.LayoutParams.WRAP_CONTENT,
        ).apply { setMargins(0, 6, 0, 0) }
    }

    private fun hint(text: String) = TextView(this).apply {
        this.text = text.replace("**", "")
        textSize = 10f
        setTextColor(Color.parseColor("#9BAAA7"))
        setPadding(4, 2, 4, 6)
    }

    override fun onResume() {
        super.onResume()
        registerReceiver(statusRx, IntentFilter(STATUS), Context.RECEIVER_NOT_EXPORTED)
    }

    override fun onPause() {
        super.onPause()
        runCatching { unregisterReceiver(statusRx) }
    }

    override fun onDestroy() {
        timer?.cancel()
        super.onDestroy()
    }

    companion object {
        /** 畫面 → 服務：開始量。extra kind = "ecg" | "bia"。adb 也能打：
         *  adb shell am broadcast -a com.example.watchbridge.PROBE --es kind ecg */
        const val ACTION = "com.example.watchbridge.PROBE"
        /** 服務 → 畫面：進度一句話。extra text。 */
        const val STATUS = "com.example.watchbridge.PROBE_STATUS"
        /** 設定 BIA 用的身高體重（只存在錶上的 SharedPreferences，**不進 git**）：
         *  adb shell am broadcast -a com.example.watchbridge.PROBE_PROFILE --ef height 160 --ef weight 55 --ei gender 0 --ei age 35 */
        const val PROFILE = "com.example.watchbridge.PROBE_PROFILE"
    }
}
