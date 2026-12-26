package com.example.watchbridge

import android.app.Activity
import android.app.NotificationChannel
import android.app.NotificationManager
import android.content.Intent
import android.graphics.Color
import android.os.Bundle
import android.os.VibrationEffect
import android.os.Vibrator
import android.speech.RecognizerIntent
import android.speech.tts.TextToSpeech
import android.util.Log
import android.view.Gravity
import android.widget.TextView
import com.google.android.gms.tasks.Tasks
import com.google.android.gms.wearable.MessageEvent
import com.google.android.gms.wearable.Wearable
import com.google.android.gms.wearable.WearableListenerService
import java.util.Locale
import org.json.JSONObject

/**
 * 手腕對講機。
 *
 * 為什麼在錶上就變成文字、不送錄音檔：文字很小，藍牙一下就過去；回來的也是文字，再由錶自己的語音引擎唸出來。
 *
 * 這支分兩半：
 *   TalkActivity  人 → 阿寶：按一下 → 錶自己把聲音變文字（系統的辨識器，不是錄音檔）
 *                 → 一行字走 MessageClient 到手機 /said → 手機存起來等電腦來拿。
 *   SayService    阿寶 → 人：手機送 /say 過來 → 震一下 → 用錶的語音引擎唸出來，
 *                 同時留一則通知，沒聽清楚可以看字。
 *
 * ⚠ 為什麼這裡用 MessageClient 而生理資料用 DataClient：
 *   生理資料不能丟，所以走會排隊重送的 DataClient；
 *   一句話要的是**快**，手機不在旁邊就當場說「沒送出去」，再講一次就好。兩條路分工，不是取代。
 *
 * 要錶上的辨識器和語音引擎都會中文才能用：辨識中文多半要連網（見 onError 的 12），
 * 引擎沒有中文聲音的話，會完全沒聲音也不報錯（見 Speaker.warmUp）。
 */
private const val OUTFITS = 5   // 錶上阿寶的衣服套數（res/drawable-nodpi 的 abao_、abao2_～abao5_）

class TalkActivity : Activity() {

    private lateinit var status: TextView

    override fun onCreate(saved: Bundle?) {
        super.onCreate(saved)
        // 離線中文辨識包。隱藏指令（電腦用 adb 下）：
        //   am start -n com.example.watchbridge/.TalkActivity --es model check     只查狀態
        //   am start -n com.example.watchbridge/.TalkActivity --es model download  請辨識服務下載中文
        // 結果寫進 TalkLog「離線包」（installed／pending／supported）。錶上的設定頁找不到下載入口才走這條。
        intent.getStringExtra("model")?.let { modelPack(it); finish(); return }
        // 為什麼一定要這一行：講到一半，螢幕逾時熄掉 → 這個畫面被關、麥克風跟著被切斷。
        // 收音畫面開著的時候螢幕不准熄；畫面關掉（送出、收起）旗子就跟著消失，不會害錶一直亮。
        window.addFlags(android.view.WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        status = TextView(this).apply {
            text = "跟阿寶說…"
            textSize = 16f
            setTextColor(Color.parseColor("#C9B6F2"))
            gravity = Gravity.CENTER
            setPadding(24, 40, 24, 20)
        }
        // 底下一顆小鈕，開音量畫面。
        val volumeBtn = android.widget.Button(this).apply {
            text = "🔊 阿寶音量"
            textSize = 12f
            setTextColor(Color.BLACK)
            setBackgroundColor(Color.parseColor("#9B6DD6"))
            setOnClickListener {
                runCatching { recognizer?.cancel() }
                startActivity(Intent(this@TalkActivity, VoiceVolumeActivity::class.java))
                finishAndRemoveTask()
            }
        }
        // 收音光圈：隨音量呼吸（onRmsChanged），看得出麥克風真的有收到聲音。
        // 用畫的、不用文字：圓點字元在錶的字型裡畫不出來，會整顆不見。
        // 三個狀態要看得出來：準備中（暗、不動）→ 在聽（光波流轉：紫色漸層繞圈）→ 收到聲音（忽大忽小）
        halo = android.view.View(this).apply {
            background = android.graphics.drawable.GradientDrawable().apply {
                shape = android.graphics.drawable.GradientDrawable.OVAL
                gradientType = android.graphics.drawable.GradientDrawable.SWEEP_GRADIENT
                colors = intArrayOf(Color.parseColor("#9B6DD6"), Color.parseColor("#E9DDFF"), Color.parseColor("#5A3A8A"), Color.parseColor("#9B6DD6"))
            }
            alpha = 0.25f
            // 圓圈也是送出鈕：旁邊有持續的噪音時，辨識器會一直以為還有人在講，要有一個手動收尾的方法。
            setOnClickListener {
                if (done) return@setOnClickListener
                if (heard.isEmpty() && partial.isBlank()) { status.text = "還沒聽到字，說完再點我"; return@setOnClickListener }
                TalkLog.record(applicationContext, "點圓送出", JSONObject().put("heard_len", heard.length + partial.length)
                    .put("listen_ms", System.currentTimeMillis() - listenStartedAt))
                finishListening()
            }
        }
        // 圓圈中間疊一張臉：光圈留在外面（程式畫的，才能跟著真實的音量動），臉是六張圖
        // （res/drawable-nodpi/abao_*：wait 等人開口／listen 專心聽／blink 眨眼／nod 點頭／think 想一下／done 收到了）。
        // 動起來靠換圖：在聽時每四五秒眨一次眼、有人出聲時每一兩秒做一個小動作。點臉＝點圓圈＝說完送出。
        pickOutfit()
        faceBase = fWait
        face = android.widget.ImageView(this).apply {
            setImageResource(fWait)
            scaleType = android.widget.ImageView.ScaleType.CENTER_CROP
            clipToOutline = true
            outlineProvider = object : android.view.ViewOutlineProvider() {
                override fun getOutline(v: android.view.View, o: android.graphics.Outline) { o.setOval(0, 0, v.width, v.height) }
            }
            alpha = 0.6f
            setOnTouchListener { _, e -> onFaceTouch(e); true }
        }
        bubble = TextView(this).apply {
            textSize = 13f; setTextColor(Color.parseColor("#E9DDFF")); gravity = Gravity.CENTER
            visibility = android.view.View.GONE
        }
        spin = android.animation.ObjectAnimator.ofFloat(halo, "rotation", 0f, 360f).apply {
            duration = 1600; repeatCount = android.animation.ValueAnimator.INFINITE
            interpolator = android.view.animation.LinearInterpolator()
        }
        Speaker.warmUp(this)   // 話一送出很快就會有回答，先把語音引擎暖好
        setContentView(android.widget.LinearLayout(this).apply {
            orientation = android.widget.LinearLayout.VERTICAL
            gravity = Gravity.CENTER
            setBackgroundColor(Color.BLACK)
            clipChildren = false
            val den = resources.displayMetrics.density
            val d = (den * 128).toInt()  // 光圈外徑。試過 96，臉太小看不清楚表情
            val f = (den * 116).toInt()  // 臉；露出來的光圈寬 6dp
            addView(android.widget.FrameLayout(this@TalkActivity).apply {
                clipChildren = false
                addView(halo, android.widget.FrameLayout.LayoutParams(d, d, Gravity.CENTER))
                addView(face, android.widget.FrameLayout.LayoutParams(f, f, Gravity.CENTER))
                // 頭像右邊多一顆綠色 📞，點了就改成講電話（Call.kt）。
                //   放頭像右邊＝圓形錶面最寬的地方（放底下會被圓邊切到）。先把辨識器整個放掉（它佔著麥克風），再開通話畫面。
                val cs = (den * 40).toInt()
                addView(TextView(this@TalkActivity).apply {
                    text = "📞"; textSize = 17f; gravity = Gravity.CENTER
                    background = android.graphics.drawable.GradientDrawable().apply { shape = android.graphics.drawable.GradientDrawable.OVAL; setColor(Color.parseColor("#2ECC71")) }
                    isClickable = true
                    setOnClickListener {
                        done = true
                        runCatching { recognizer?.cancel() }
                        Ears.drop()
                        Speaker.stop()
                        TalkLog.record(applicationContext, "改講電話", JSONObject())
                        startActivity(Intent(this@TalkActivity, CallActivity::class.java))
                        finishAndRemoveTask()
                    }
                }, android.widget.FrameLayout.LayoutParams(cs, cs, Gravity.END or Gravity.CENTER_VERTICAL).apply { marginEnd = (den * 5).toInt() })
            }, android.widget.LinearLayout.LayoutParams(android.widget.LinearLayout.LayoutParams.MATCH_PARENT, d).apply { setMargins(0, 18, 0, 6) })
            addView(bubble)
            addView(status)
            addView(volumeBtn, android.widget.LinearLayout.LayoutParams(
                android.widget.LinearLayout.LayoutParams.WRAP_CONTENT,
                android.widget.LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { gravity = Gravity.CENTER_HORIZONTAL; setMargins(0, 8, 0, 30) })
        })
        // 為什麼自己聽，不開系統的語音輸入畫面：
        // 第一版用 RecognizerIntent（交給系統的語音輸入畫面），多一層，也多等一下。
        // 改成 App 自己用 SpeechRecognizer 聽：按下去就「我在聽…」，字邊聽邊出，講完直接送。
        // 需要 RECORD_AUDIO 權限（manifest＋adb pm grant）；引擎還是系統那個（Google）。
        val intent = Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).apply {
            putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
            putExtra(RecognizerIntent.EXTRA_LANGUAGE, "zh-TW")
            putExtra(RecognizerIntent.EXTRA_PARTIAL_RESULTS, true)
            putExtra(RecognizerIntent.EXTRA_MAX_RESULTS, 1)
            // 固定錄幾秒的話，怎麼設都不對：太短會切掉後半句，太長要乾等。所以看靜音多久：
            // 至少聽 3 秒；靜音 4 秒算「可能講完」、5 秒算「講完」。寧可多等一下，也不要把一句話切成兩段。
            // ⚠ 這三個值只是建議，辨識服務可以不理；真正的收尾靠自己的 GRACE_MS（見 onResults）。
            putExtra(RecognizerIntent.EXTRA_SPEECH_INPUT_COMPLETE_SILENCE_LENGTH_MILLIS, 5000L)
            putExtra(RecognizerIntent.EXTRA_SPEECH_INPUT_POSSIBLY_COMPLETE_SILENCE_LENGTH_MILLIS, 4000L)
            putExtra(RecognizerIntent.EXTRA_SPEECH_INPUT_MINIMUM_LENGTH_MILLIS, 3000L)
        }
        val micOk = checkSelfPermission(android.Manifest.permission.RECORD_AUDIO) ==
            android.content.pm.PackageManager.PERMISSION_GRANTED
        if (micOk && android.speech.SpeechRecognizer.isRecognitionAvailable(this)) {
            listenInApp(intent)
        } else {
            // 退路：沒麥克風權限或沒有辨識服務 → 還是開 Google 那個畫面
            Log.w(TAG, "改走 RecognizerIntent（mic=$micOk）")
            try {
                @Suppress("DEPRECATION")
                startActivityForResult(intent, REQ)
            } catch (e: Exception) {
                Log.e(TAG, "錶上沒有語音辨識器", e)
                status.text = "這支錶沒有語音辨識\n改用錄音機敲門手勢"
                status.postDelayed({ finishAndRemoveTask() }, 2500)
            }
        }
    }

    private var recognizer: android.speech.SpeechRecognizer? = null
    private lateinit var halo: android.view.View
    private lateinit var face: android.widget.ImageView
    // 五套衣服（abao_*.png 是第 1 套；abao2_～abao5_*.webp 是第 2～5 套），每套同樣六個姿勢。
    // 照錶自己的日期每天換一套、同一天不變（OutfitPolicy）。找不到某一格就用第 1 套的，不會空白。
    private var fListen = R.drawable.abao_listen
    private var fBlink = R.drawable.abao_blink
    private var fNod = R.drawable.abao_nod
    private var fWait = R.drawable.abao_wait
    private var fThink = R.drawable.abao_think
    private var fDone = R.drawable.abao_done
    // 搔癢專用的四格（目前只有第 1 套的衣服）：大笑、往旁邊躲、嘟嘴瞪人、舒服瞇眼
    private val fLaugh = R.drawable.abao_t_laugh
    private val fDodge = R.drawable.abao_t_dodge
    private val fPout = R.drawable.abao_t_pout
    private val fPurr = R.drawable.abao_t_purr
    private var outfit = 1
    private fun pickOutfit() {
        outfit = OutfitPolicy.pick(OUTFITS)
        if (outfit == 1) return
        fun id(pose: String, fallback: Int): Int =
            resources.getIdentifier("abao${outfit}_$pose", "drawable", packageName).let { if (it != 0) it else fallback }
        fListen = id("listen", fListen); fBlink = id("blink", fBlink); fNod = id("nod", fNod)
        fWait = id("wait", fWait); fThink = id("think", fThink); fDone = id("done", fDone)
    }
    private var faceBase = fWait   // 現在該顯示哪個姿勢（眨眼、點頭是短暫蓋上去的）
    private var speaking = false
    private var loud = 0f                         // 0～1，最近的音量
    private val blinkR = object : Runnable {
        override fun run() {
            if (faceBase != fListen || isFinishing) return
            face.setImageResource(fBlink)
            face.postDelayed({ if (faceBase == fListen) face.setImageResource(fListen) }, 150)
            face.postDelayed(this, 3800L + (Math.random() * 1800).toLong())
        }
    }
    // 有人出聲時，每 1.4～2.4 秒抽一個小動作：點頭為主，穿插想一下、歪頭、偷笑；同一個非點頭動作不連續兩次；有時什麼都不做。
    // 動作只有一種的話，話一長就看得出是循環播放，所以混幾種、間隔也隨機。
    private var lastAct = ""
    private fun flash(res: Int, ms: Long, dy: Float = 0f, rot: Float = 0f) {
        face.setImageResource(res)
        face.translationY = resources.displayMetrics.density * dy
        face.rotation = rot
        face.postDelayed({
            if (reacting) return@postDelayed
            face.translationY = 0f; face.rotation = 0f
            if (faceBase == fListen) face.setImageResource(fListen)
        }, ms)
    }
    private val nodR = object : Runnable {
        override fun run() {
            if (faceBase != fListen || isFinishing) return
            if (!reacting) {
                if (speaking) {
                    val r = Math.random()
                    val act = when {
                        r < 0.45 -> "nod"
                        r < 0.60 -> "think"
                        r < 0.72 -> "tilt"
                        r < 0.82 -> "smile"
                        else -> "none"
                    }.let { if (it != "nod" && it == lastAct) "nod" else it }
                    lastAct = act
                    when (act) {
                        "nod" -> flash(fNod, 320, dy = 3f)
                        "think" -> flash(fThink, 750)
                        "tilt" -> flash(fWait, 650, rot = if (Math.random() < 0.5) -5f else 5f)
                        "smile" -> flash(fDone, 550)
                    }
                } else if (Math.random() < 0.25) {
                    flash(fWait, 700, rot = 4f)   // 沒有人出聲：偶爾歪頭等一下
                }
            }
            face.postDelayed(this, (if (loud > 0.6f) 1400L else 1900L) + (Math.random() * 500).toLong())
        }
    }

    // ───── 搔癢互動 ─────
    // 三種觸摸、三種反應：摸＝舒服，搔＝大笑、往旁邊躲（搔太久會抗議），戳＝歪頭；連摸三下就假裝不理人、尾巴卻偷偷搖。
    // 規則：點一下（沒滑、0.25 秒內放開）＝原本的「說完送出」。慢慢滑、或碰一下才放開＝摸；快速來回＝搔；按住 0.7 秒不動＝戳。
    // 全部在錶上當場反應，不叫雲端、不打斷收音。搔了幾下會附在送出的字後面，讓回話的那一端知道（3 下以上才附）。
    private lateinit var bubble: TextView
    private var reacting = false
    private var tDownAt = 0L; private var tDownX = 0f; private var tDownY = 0f
    private var tLastX = 0f; private var tLastDir = 0; private var tPath = 0f
    private var tMoved = false; private var tFlips = 0; private var tFlipWindowAt = 0L
    private var tickleSince = 0L; private var lastTickleAt = 0L
    private var tickles = 0; private var pets = 0; private var petStreak = 0; private var lastPetAt = 0L
    private var lastLine = ""
    private val LINES_TICKLE = arrayOf("好癢啦 😆", "哈哈哈不要～", "那裡不行！", "會癢會癢 🤣", "很故意喔", "噗，停一下啦", "我在聽你講話耶 😆", "手很閒齁")
    private val LINES_STOP = arrayOf("不要一直弄我～", "夠了夠了啦", "我要躲了喔", "你到底要不要講話 😼", "再搔我就不理你")
    private val LINES_WARN = arrayOf("再弄我要生氣囉", "我數到三…", "哼，瞪你 😾")
    private val LINES_BITE = arrayOf("啊姆（假裝咬一口）", "抓到了，不放 😼", "換我搔你喔")
    private val LINES_PET = arrayOf("嗯…舒服 😌", "再摸一下", "呼嚕呼嚕", "這樣可以", "好乖好乖是在說我嗎")
    private val LINES_SULK = arrayOf("哼，不理你（尾巴偷偷搖）", "假裝沒感覺（尾巴在動）", "才沒有很開心（搖搖）")
    private val LINES_POKE = arrayOf("幹嘛戳我", "按住我做什麼 😼", "有事嗎", "我的臉不是按鈕啦…好啦是")
    private fun pick(a: Array<String>): String { var x = a[(Math.random() * a.size).toInt()]; if (x == lastLine) x = a[(a.indexOf(x) + 1) % a.size]; lastLine = x; return x }
    private fun buzzTiny(ms: Long, amp: Int) {
        runCatching { getSystemService(android.os.Vibrator::class.java)?.vibrate(android.os.VibrationEffect.createOneShot(ms, amp)) }
    }
    private val endReact = Runnable {
        reacting = false
        bubble.visibility = android.view.View.GONE
        face.animate().translationX(0f).scaleX(1f).scaleY(1f).rotation(0f).setDuration(180).start()
        face.translationY = 0f
        face.setImageResource(faceBase)
    }
    /** 蓋一個反應上去：換圖、冒一句話、過 ms 毫秒恢復。 */
    private fun react(res: Int, line: String, ms: Long) {
        reacting = true
        face.removeCallbacks(endReact)
        face.setImageResource(res)
        bubble.text = line; bubble.visibility = android.view.View.VISIBLE
        face.postDelayed(endReact, ms)
    }
    private val pokeR = Runnable {
        if (!tMoved) { tMoved = true; buzzTiny(30, 120); react(fWait, pick(LINES_POKE), 1600); face.rotation = -6f }
    }
    private fun onFaceTouch(e: android.view.MotionEvent) {
        val den = resources.displayMetrics.density
        val now = System.currentTimeMillis()
        when (e.actionMasked) {
            android.view.MotionEvent.ACTION_DOWN -> {
                tDownAt = now; tDownX = e.x; tDownY = e.y; tLastX = e.x; tLastDir = 0; tPath = 0f
                tMoved = false; tFlips = 0; tFlipWindowAt = now
                face.postDelayed(pokeR, 700)
                // 來回搔的時候，整個畫面會被拖著跑、後面露出錶面 → 那是 Wear OS 的「往右滑退出」在搶手勢。
                // 手指按在臉上的這段時間，請上層不要攔（放開後自動恢復，別的地方照樣可以滑動退出）。
                var v: android.view.ViewParent? = face.parent
                while (v != null) { v.requestDisallowInterceptTouchEvent(true); v = v.parent }
            }
            android.view.MotionEvent.ACTION_MOVE -> {
                val dx = e.x - tLastX
                tPath += Math.abs(dx) + Math.abs(e.y - tDownY) * 0f
                if (Math.abs(e.x - tDownX) + Math.abs(e.y - tDownY) > 4 * den && !tMoved) { tMoved = true; face.removeCallbacks(pokeR) }   // 只給 4dp：再寬的話，短短的撫摸會被誤判成點擊
                if (Math.abs(dx) > 3 * den) {
                    val dir = if (dx > 0) 1 else -1
                    if (tLastDir != 0 && dir != tLastDir) tFlips++
                    tLastDir = dir; tLastX = e.x
                }
                if (now - tFlipWindowAt > 900) {          // 每 0.9 秒結算一次：這段時間來回幾次
                    if (tFlips >= 3) onTickle(now) else if (tMoved && tPath > 30 * den) onPet(now)
                    tFlips = 0; tPath = 0f; tFlipWindowAt = now
                }
            }
            android.view.MotionEvent.ACTION_UP, android.view.MotionEvent.ACTION_CANCEL -> {
                face.removeCallbacks(pokeR)
                // 點擊要判得嚴（沒滑動、0.25 秒內放開），觸摸和送出才不會混在一起。
                // 放得慢一點的算「摸一下」，不送。
                if (!tMoved && now - tDownAt < 250 && e.actionMasked == android.view.MotionEvent.ACTION_UP) { halo.performClick(); return }
                if (!tMoved && now - tDownAt >= 250) { onPet(now); return }
                if (tMoved && now - tFlipWindowAt > 250) { if (tFlips >= 2) onTickle(now) else if (tPath > 30 * den) onPet(now) }
            }
        }
    }
    private fun onTickle(now: Long) {
        if (now - lastTickleAt > 2500) tickleSince = now      // 停了兩秒半就重新算
        lastTickleAt = now; tickles++; petStreak = 0
        val held = now - tickleSince
        val den = resources.displayMetrics.density
        when {
            held > 8000 -> { buzzTiny(120, 255); react(fNod, pick(LINES_BITE), 1800); tickleSince = now }
            held > 5500 -> { buzzTiny(40, 160); react(fPout, pick(LINES_WARN), 1500); face.rotation = 7f }
            held > 3000 -> {
                buzzTiny(25, 120); react(fDodge, pick(LINES_STOP), 1400)
                face.animate().translationX((if (Math.random() < 0.5) -1 else 1) * 16 * den).scaleX(0.9f).scaleY(0.9f).setDuration(160).start()
            }
            else -> {
                buzzTiny(18, 90); react(fLaugh, pick(LINES_TICKLE), 1200)
                face.animate().translationX(5 * den).setDuration(60).withEndAction {
                    face.animate().translationX(-5 * den).setDuration(90).withEndAction { face.animate().translationX(0f).setDuration(60).start() }.start()
                }.start()
            }
        }
    }
    private fun onPet(now: Long) {
        petStreak = if (now - lastPetAt < 6000) petStreak + 1 else 1
        lastPetAt = now; pets++
        if (petStreak >= 3) {
            petStreak = 0; buzzTiny(20, 70)
            react(fThink, pick(LINES_SULK), 2200)
            face.animate().rotation(5f).setDuration(150).withEndAction { face.animate().rotation(-5f).setDuration(200).withEndAction { face.animate().rotation(0f).setDuration(150).start() }.start() }.start()
        } else {
            buzzTiny(35, 50); react(fPurr, pick(LINES_PET), 1300)
        }
    }

    /** 換姿勢。listen 會自己開始眨眼與點頭，其他姿勢是靜止的。 */
    private fun setFace(res: Int, a: Float = 1f) {
        face.removeCallbacks(blinkR); face.removeCallbacks(nodR)
        faceBase = res
        face.translationY = 0f
        face.setImageResource(res)
        face.alpha = a
        if (res == fListen) { face.postDelayed(blinkR, 2500); face.postDelayed(nodR, 1500) }
    }

    private fun listenInApp(intent: Intent) {
        Speaker.stop()   // 阿寶還在唸就先閉嘴，不然麥克風會把喇叭錄進去
        status.text = "準備中…"
        listenIntent = intent
        afterResults = false; quietContinues = 0   // 重新開始聽（第一次按、或沒字時的重試），不是段落之間
        buzz(40)
        // 為什麼重用同一個辨識器：
        // 以前每次開畫面都新建一個 SpeechRecognizer、關畫面就銷毀，每次都要重新綁 Google 的辨識服務（1～2 秒）。
        // 現在放在 Ears 裡留著重用：第二次起不用重綁。
        val sr = Ears.get(this)
        recognizer = sr
        listenStartedAt = System.currentTimeMillis()
        sr.setRecognitionListener(object : android.speech.RecognitionListener {
            override fun onReadyForSpeech(p: Bundle?) {
                status.text = if (heard.isEmpty()) "🎤 說吧\n說完點圓圈就送" else "「$heard」\n還在聽…點圓圈就送"
                halo.alpha = 0.7f
                if (faceBase != fListen) setFace(fListen)
                if (!spin!!.isStarted) spin!!.start()   // 光波流轉＝在聽
                if (heard.isEmpty()) Log.i(TAG, "耳朵就位，從按下到能聽 ${System.currentTimeMillis() - listenStartedAt} ms")
            }
            override fun onBeginningOfSpeech() {
                halo.alpha = 1f
                speaking = true
                status.removeCallbacks(grace)   // 又開口了，剛才那段不是結尾
            }
            override fun onRmsChanged(rms: Float) {
                // rms 大約 -2～10 dB；映射成 0～1，光圈跟著忽大忽小＝正在收聲音
                loud = ((rms + 2f) / 12f).coerceIn(0f, 1f)
                val s = 1f + loud * 0.2f   // 中間有臉，光圈只放大到 1.2 倍
                halo.scaleX = s; halo.scaleY = s
            }
            override fun onBufferReceived(b: ByteArray?) {}
            override fun onEndOfSpeech() { halo.alpha = 0.7f; halo.scaleX = 1f; halo.scaleY = 1f; speaking = false; loud = 0f }
            override fun onPartialResults(p: Bundle?) {
                val s = p?.getStringArrayList(android.speech.SpeechRecognizer.RESULTS_RECOGNITION)?.firstOrNull()
                if (!s.isNullOrBlank()) { partial = s; status.text = "「${heard}${if (heard.isEmpty()) "" else " "}$s」" }
            }
            override fun onEvent(t: Int, p: Bundle?) {}
            override fun onError(code: Int) {
                // 送出之後的錯誤一律不理。實測遇過：話明明已經送出去了，畫面卻顯示「辨識失敗（5）」。
                //   finishListening 會先 cancel() 辨識器，辨識器就回一個錯誤 5（被關掉了）；超過 15 秒不走重聽，就蓋成失敗畫面。
                //   所以已經在送／送完了，辨識器再說什麼都不理。
                if (done || finishing) { Log.i(TAG, "送出後的辨識錯誤 $code，不理"); return }
                Log.w(TAG, "辨識錯誤 $code")
                TalkLog.record(applicationContext, "辨識錯誤", JSONObject().put("code", code).put("heard_len", heard.length)
                    .put("listen_ms", System.currentTimeMillis() - listenStartedAt))
                if (code == android.speech.SpeechRecognizer.ERROR_CLIENT || code == android.speech.SpeechRecognizer.ERROR_SERVER ||
                    code == android.speech.SpeechRecognizer.ERROR_RECOGNIZER_BUSY) { recognizer = null; Ears.drop() }
                val silent = code == android.speech.SpeechRecognizer.ERROR_NO_MATCH || code == android.speech.SpeechRecognizer.ERROR_SPEECH_TIMEOUT
                // 有字的錯誤一律先送，不能丟：實測遇過已經收好一整句，第二段碰到錯誤 5 → 整句不見。
                // 例外是「段落之間的沒聽到」（7／6）：兩句中間停一下，新的那段很快就回 7。
                //   一有字就送的話，後半句還沒講，前半句已經出去了。這種改成續聽：重新等 GRACE_MS、再開一段；
                //   又開口的話 onBeginningOfSpeech 會取消等待，沒開口就由等待送出。
                //   判斷在 ListenGracePolicy（連續最多 3 次；不吃下面「15 秒內重聽 3 次」的計數；60 秒上限不動）。
                when (ListenGracePolicy.onError(code, heard.length, partial.isBlank(), afterResults, quietContinues)) {
                    ListenGracePolicy.Act.SEND_NOW -> { finishListening(); return }
                    ListenGracePolicy.Act.KEEP_LISTENING -> {
                        quietContinues++
                        TalkLog.record(applicationContext, "沒聽到續聽", JSONObject().put("code", code).put("heard_len", heard.length)
                            .put("n", quietContinues).put("listen_ms", System.currentTimeMillis() - listenStartedAt))
                        status.text = "「$heard」\n還在聽…點圓圈就送"
                        status.removeCallbacks(grace)
                        status.postDelayed(grace, GRACE_MS)
                        runCatching { listenIntent?.let { sr.startListening(it) } }
                        return
                    }
                    ListenGracePolicy.Act.NO_TEXT -> {}   // 一個字都還沒有：照下面原本的重聽／網路那幾條
                }
                // 實測遇過：一開口，辨識器同一毫秒就判「講完了」、回「沒聽到」；直接放棄的話，才講兩句畫面就關了。
                // 所以前 15 秒內「沒聽到」不放棄：悄悄重開再聽（最多 3 次）。
                // 剛從充電座拿起來就開口時，辨識器常常還沒好、回錯誤 5 → 也重來，換一個新的辨識器。
                val client = code == android.speech.SpeechRecognizer.ERROR_CLIENT
                if ((silent || client) && System.currentTimeMillis() - listenStartedAt < 15_000 && retries < 3) {
                    retries++
                    TalkLog.record(applicationContext, if (client) "錯誤5重聽" else "沒聽到重聽", JSONObject().put("retry", retries).put("listen_ms", System.currentTimeMillis() - listenStartedAt))
                    status.text = "🎤 我在聽，說吧"
                    if (client) {
                        val again = listenIntent
                        status.postDelayed({ if (!done && again != null) listenInApp(again) }, 400)
                    } else runCatching { listenIntent?.let { sr.startListening(it) } }
                    return
                }
                // 這幾個都當成「沒有網路」。12 字面上是「不支援這個語言」，
                // 其實是辨識中文要連網，而錶沒網路、又沒裝離線中文包。
                val offline = code in intArrayOf(1, 2, 11, 12, 13)
                if (offline) { recognizer = null; Ears.drop() }
                // 螢幕剛醒的那一兩秒，藍牙借網路的那條路常常還沒建好：手機就在旁邊，照樣回 12。等一下自己重試，不要叫人重按。
                //   錯誤 2（net=wifi）：「保持 Wi-Fi」讓錶走 Wi-Fi，Wi-Fi 一深睡就斷 → 先放掉 Wi-Fi 改走藍牙，1 分鐘後接回。
                //   手機不在旁邊（沒有藍牙這條路）→ 不放 Wi-Fi，主動要 Wi-Fi、等它接上再聽（為什麼見 TalkNetPolicy）
                if (offline) {
                    val net = TalkLog.netNow(applicationContext)
                    when (TalkNetPolicy.onOffline(net, wifiWaits)) {
                        TalkNetPolicy.Act.WAIT_WIFI -> { listenIntent?.let { waitWifiThenListen(it, code) }; return }
                        TalkNetPolicy.Act.GIVE_UP -> {
                            spin?.cancel()
                            status.text = "Wi-Fi 一直接不上 📵\n靠近手機再按一次"
                            status.postDelayed({ finishAndRemoveTask() }, 3000)
                            return
                        }
                        TalkNetPolicy.Act.BLUETOOTH -> {}
                    }
                }
                if (offline && System.currentTimeMillis() - listenStartedAt < 15_000 && netRetries < 2) {
                    netRetries++
                    var dropped = false
                    if (code == android.speech.SpeechRecognizer.ERROR_NETWORK && WifiKeeper.holding) {
                        WifiKeeper.pauseForBluetooth(applicationContext, 60_000L); dropped = true
                    }
                    TalkLog.record(applicationContext, "沒網路重試", JSONObject().put("code", code).put("retry", netRetries).put("wifi_paused", dropped))
                    status.text = "📶 等網路接上…"
                    val again = listenIntent
                    status.postDelayed({ if (!done && again != null) listenInApp(again) }, 2_500)
                    return
                }
                spin?.cancel()
                status.text = when {
                    silent -> "沒聽到，再按一次"
                    offline -> "錶現在沒網路 📵\n等 2～3 秒再按一次"
                    else -> "辨識失敗（$code）"
                }
                status.postDelayed({ finishAndRemoveTask() }, if (offline) 3000 else 1500)
            }
            override fun onResults(r: Bundle?) {
                val text = r?.getStringArrayList(android.speech.SpeechRecognizer.RESULTS_RECOGNITION)?.firstOrNull()?.trim().orEmpty()
                if (text.isBlank() && heard.isEmpty()) { onError(android.speech.SpeechRecognizer.ERROR_NO_MATCH); return }
                // 辨識器自己切一段就先收著，再開一段繼續聽；GRACE_MS 內沒再開口 → 整段送出。
                // 為什麼要等：辨識器切段不等於一句話講完，一切就送，話會被拆成兩半。
                if (text.isNotBlank()) { if (heard.isNotEmpty()) heard.append(' '); heard.append(text); quietContinues = 0 }
                partial = ""
                status.text = "「$heard」\n還在聽…點圓圈就送"
                status.removeCallbacks(grace)
                status.postDelayed(grace, GRACE_MS)
                afterResults = true   // 接下來這段是收完結果後重開的（ListenGracePolicy 要看）
                runCatching { listenIntent?.let { sr.startListening(it) } }
            }
        })
        sr.startListening(intent)
        // 收音最多 60 秒：旁邊一直有人在講話的話，辨識器會以為還沒講完。時間到就把聽到的送出
        status.postDelayed(maxListen, MAX_LISTEN_MS)
    }

    private val maxListen = Runnable {
        if (!done) {
            TalkLog.record(applicationContext, "聽太久先送", JSONObject().put("heard_len", heard.length + partial.length))
            finishListening()
        }
    }

    private val heard = StringBuilder()
    // 遇過的事：講完、看到字出現，手腕一放下就熄屏 → 畫面關掉、辨識被取消，
    // 而邊講邊出的字（partial）沒有存起來，話整個不見，連一筆 talk 紀錄都沒有。
    // 現在：partial 先收著；畫面一離開（onStop）就把已經聽到的馬上送出；什麼都沒聽到也記一筆「離開畫面」。
    private var partial = ""
    private var retries = 0
    private var afterResults = false   // 現在這段是 onResults 之後重開的
    private var quietContinues = 0     // 從上次收到新字以來「沒聽到續聽」了幾次（最多 ListenGracePolicy.MAX_QUIET_CONTINUES）
    private var netRetries = 0   // 沒網路類錯誤的自動重試次數（最多 2）
    private var wifiWaits = 0    // 這次按下去已經等過幾輪 Wi-Fi
    private var finishing = false   // 正在收尾送出（cancel 之後的辨識錯誤不算失敗）

    /** 手機不在旁邊 → 要 Wi-Fi、每秒看一次，接上（驗證過）就自動重聽；30 秒沒接上就收。 */
    private fun waitWifiThenListen(again: Intent, code: Int) {
        wifiWaits++
        val started = System.currentTimeMillis()
        status.removeCallbacks(maxListen)   // 等 Wi-Fi 的時間不算在「最多聽 60 秒」裡，接上後 listenInApp 會重新計時
        val hadHold = WifiKeeper.holding
        if (!hadHold) WifiKeeper.hold(applicationContext, 3)   // 借 3 分鐘，時間到自己放掉；「保持 Wi-Fi」本來就開著的話不動它
        TalkLog.record(applicationContext, "等WiFi", JSONObject().put("code", code).put("wait", wifiWaits).put("held", hadHold))
        halo.alpha = 0.4f
        setFace(fWait, 0.7f)
        val tick = object : Runnable {
            override fun run() {
                if (done || isFinishing) return
                val waited = System.currentTimeMillis() - started
                val net = TalkLog.netNow(applicationContext)
                when {
                    TalkNetPolicy.ready(net) -> {
                        TalkLog.record(applicationContext, "WiFi接上", JSONObject().put("waited_ms", waited))
                        status.text = "📶 接上了"
                        status.postDelayed({ if (!done) listenInApp(again) }, 500)
                    }
                    TalkNetPolicy.timedOut(waited) -> {
                        TalkLog.record(applicationContext, "WiFi等不到", JSONObject().put("waited_ms", waited))
                        spin?.cancel()
                        status.text = "Wi-Fi 接不上 📵\n靠近手機再按一次"
                        status.postDelayed({ finishAndRemoveTask() }, 3000)
                    }
                    else -> {
                        status.text = "📶 手機不在旁邊\n正在接 Wi-Fi… ${waited / 1000} 秒"
                        status.postDelayed(this, 1000)
                    }
                }
            }
        }
        status.post(tick)
    }
    private var done = false   // 已送出／已處理，避免 onStop 和 finishListening 送兩次
    private var listenIntent: Intent? = null
    private var spin: android.animation.ObjectAnimator? = null
    private val grace = Runnable { finishListening() }

    /** 真的講完了：停聽、把收到的整段送出去。 */
    private fun finishListening() {
        finishing = true   // 接下來的 cancel() 會讓辨識器回錯誤 5，那不是失敗
        status.removeCallbacks(grace); status.removeCallbacks(maxListen)
        runCatching { recognizer?.cancel() }
        spin?.cancel()
        halo.alpha = 0.35f; halo.scaleX = 1f; halo.scaleY = 1f
        speaking = false
        setFace(fThink)   // 講完了，換阿寶想
        if (done) return
        var text = (heard.toString() + (if (partial.isNotBlank()) " $partial" else "")).trim()
        if (tickles + pets > 0) TalkLog.record(applicationContext, "摸臉", JSONObject().put("tickles", tickles).put("pets", pets))
        if (text.isNotBlank() && tickles >= 3) text += "（手錶註：講話的時候，對方搔了你的臉 $tickles 下）"
        else if (text.isNotBlank() && pets >= 3) text += "（手錶註：講話的時候，對方摸了你的臉 $pets 下）"
        heard.clear(); partial = ""
        if (text.isBlank()) { finishing = false; status.text = "沒聽到，再按一次"; status.postDelayed({ finishAndRemoveTask() }, 1500); return }
        sendToAbao(text)
    }

    override fun onStop() {
        super.onStop()
        if (done || isChangingConfigurations) return
        val text = (heard.toString() + (if (partial.isNotBlank()) " $partial" else "")).trim()
        status.removeCallbacks(grace)
        runCatching { recognizer?.cancel() }
        spin?.cancel()
        if (text.isNotBlank()) {
            heard.clear(); partial = ""
            TalkLog.record(applicationContext, "熄屏先送", JSONObject().put("text_len", text.length)
                .put("listen_ms", System.currentTimeMillis() - listenStartedAt))
            sendToAbao(text)
        } else {
            done = true
            TalkLog.record(applicationContext, "離開畫面", JSONObject().put("listen_ms", System.currentTimeMillis() - listenStartedAt))
        }
        finishAndRemoveTask()
    }

    private var listenStartedAt = 0L

    override fun onDestroy() {
        status.removeCallbacks(grace); status.removeCallbacks(maxListen)
        spin?.cancel()
        runCatching { recognizer?.cancel() }   // 不馬上銷毀，留 2 分鐘給下一句（見 Ears）
        Ears.release()
        super.onDestroy()
    }

    @Deprecated("Deprecated in Java")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        if (requestCode != REQ) return
        val text = data?.getStringArrayListExtra(RecognizerIntent.EXTRA_RESULTS)?.firstOrNull()?.trim().orEmpty()
        if (resultCode != RESULT_OK || text.isBlank()) {
            status.text = "沒聽到，再按一次"
            status.postDelayed({ finishAndRemoveTask() }, 1500)
            return
        }
        sendToAbao(text)
    }

    private fun sendToAbao(text: String) {
        done = true
        runCatching { VoiceTeach.onSaid(applicationContext, text) }   // 用講的教動作：錶自己開／停 50 Hz 錄音
        status.text = "「$text」\n送給阿寶…"
        Thread {
            val payload = JSONObject().put("t", System.currentTimeMillis()).put("text", text).toString()
                .toByteArray(Charsets.UTF_8)
            val sent = runCatching {
                val nodes = Tasks.await(Wearable.getNodeClient(applicationContext).connectedNodes)
                var n = 0
                for (node in nodes) {
                    Tasks.await(Wearable.getMessageClient(applicationContext).sendMessage(node.id, SAID_PATH, payload))
                    n++
                }
                n
            }.onFailure { Log.e(TAG, "送不出去", it) }.getOrDefault(0)
            TalkLog.record(applicationContext, if (sent > 0) "送出" else "送不出去", JSONObject().put("nodes", sent).put("text_len", text.length))
            runOnUiThread {
                if (sent > 0) {
                    status.text = "送出了，等阿寶回"
                    runCatching { setFace(fDone) }   // 收到了，笑一個
                    buzz(60)
                } else {
                    status.text = "手機不在旁邊，沒送出去\n（可改用錄音機）"
                    buzz(200)
                }
                status.postDelayed({ finishAndRemoveTask() }, if (sent > 0) 1200 else 3000)
            }
        }.start()
    }

    private fun buzz(ms: Long) = runCatching {
        getSystemService(Vibrator::class.java).vibrate(VibrationEffect.createOneShot(ms, VibrationEffect.DEFAULT_AMPLITUDE))
    }

    companion object {
        const val TAG = "WatchBridge"
        const val REQ = 7
        const val SAID_PATH = "/said"
        const val MAX_LISTEN_MS = 60_000L
        const val GRACE_MS = 2000L   // 辨識器切段後，再等這麼久沒新聲音才送（切段不等於講完）
    }
}

/** 離線辨識包：查狀態，mode=download 時順便請辨識服務下載 zh-TW（Android 13 以上才有這兩個 API）。 */
private fun android.app.Activity.modelPack(mode: String) {
    val ctx = applicationContext
    if (android.os.Build.VERSION.SDK_INT < 33) { TalkLog.record(ctx, "離線包", JSONObject().put("mode", mode).put("error", "sdk<33")); return }
    val sr = android.speech.SpeechRecognizer.createSpeechRecognizer(ctx)
    val want = Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).putExtra(RecognizerIntent.EXTRA_LANGUAGE, "zh-TW")
    if (mode == "download") sr.triggerModelDownload(want)
    sr.checkRecognitionSupport(want, ctx.mainExecutor, object : android.speech.RecognitionSupportCallback {
        override fun onSupportResult(s: android.speech.RecognitionSupport) {
            val zh = { l: List<String> -> l.filter { it.startsWith("zh") || it.startsWith("cmn") || it.startsWith("yue") }.joinToString() }
            TalkLog.record(ctx, "離線包", JSONObject().put("mode", mode)
                .put("installed", zh(s.installedOnDeviceLanguages)).put("pending", zh(s.pendingOnDeviceLanguages))
                .put("supported", zh(s.supportedOnDeviceLanguages)).put("online", zh(s.onlineLanguages)))
            sr.destroy()
        }
        override fun onError(error: Int) {
            TalkLog.record(ctx, "離線包", JSONObject().put("mode", mode).put("error", error)); sr.destroy()
        }
    })
}

/**
 * 「跟阿寶說」每一次的結果都寫進資料檔（type=talk），跟心率一起傳回電腦。
 * 為什麼：連不上的時候要查原因，可是錶的 logcat 只留幾小時，等接上電腦時證據早就沒了。
 * 所以每次失敗都留：錯誤碼、錶這時靠什麼上網（Wi-Fi／藍牙借手機／沒網）、找不找得到手機。
 * 不記講了什麼（只記長度），內容本來就走 /said。
 */
object TalkLog {
    fun record(ctx: android.content.Context, what: String, extra: JSONObject) {
        runCatching {
            val o = JSONObject()
                .put("t", java.text.SimpleDateFormat("yyyy-MM-dd'T'HH:mm:ss.SSS", java.util.Locale.US).format(java.util.Date()))
                .put("type", "talk").put("what", what).put("net", netNow(ctx))
            extra.keys().forEach { k -> o.put(k, extra.get(k)) }
            val dir = java.io.File(ctx.filesDir, "生理資料").apply { mkdirs() }
            val f = java.io.File(dir, java.text.SimpleDateFormat("yyyy-MM-dd", java.util.Locale.US).format(java.util.Date()) + ".jsonl")
            JsonlBuffer.append(f, o.toString())
            android.util.Log.i("WatchBridge", "talk $what $o")
        }
    }

    /** 錶現在靠什麼上網：wifi／bluetooth（借手機）／cellular／none。 */
    fun netNow(ctx: android.content.Context): String = runCatching {
        val cm = ctx.getSystemService(android.net.ConnectivityManager::class.java)
        val caps = cm.getNetworkCapabilities(cm.activeNetwork) ?: return "none"
        val parts = mutableListOf<String>()
        if (caps.hasTransport(android.net.NetworkCapabilities.TRANSPORT_WIFI)) parts += "wifi"
        if (caps.hasTransport(android.net.NetworkCapabilities.TRANSPORT_BLUETOOTH)) parts += "bluetooth"
        if (caps.hasTransport(android.net.NetworkCapabilities.TRANSPORT_CELLULAR)) parts += "cellular"
        if (!caps.hasCapability(android.net.NetworkCapabilities.NET_CAPABILITY_VALIDATED)) parts += "未驗證"
        if (parts.isEmpty()) "其他" else parts.joinToString("+")
    }.getOrDefault("讀不到")
}

/** 快速回覆：跟 TalkActivity.sendToAbao 同一個封包、同一條 /said，只是不用講話。 */
object QuickSaid {
    fun send(ctx: android.content.Context, text: String) {
        Thread {
            val payload = JSONObject().put("t", System.currentTimeMillis()).put("text", text).put("quick", true).toString().toByteArray(Charsets.UTF_8)
            // 第一版：按「做了／對／不是」那一秒手機剛好沒連上 → 只多震一下、卡片照關，這句直接不見；
            //   電腦沒收到就繼續追問，按的人卻以為已經按過了。現在：沒送到就隔 2 秒再試，最多 4 次（封包同一個時間戳，電腦那邊分得出是同一句）；
            //   還是送不到 → 長震＋跳一行字說沒送出去。
            var sent = 0
            for (attempt in 0 until 4) {
                sent = runCatching {
                    val nodes = Tasks.await(Wearable.getNodeClient(ctx).connectedNodes, 5, java.util.concurrent.TimeUnit.SECONDS)
                    var n = 0
                    for (node in nodes) { Tasks.await(Wearable.getMessageClient(ctx).sendMessage(node.id, TalkActivity.SAID_PATH, payload), 5, java.util.concurrent.TimeUnit.SECONDS); n++ }
                    n
                }.onFailure { Log.e("WatchBridge", "快速回覆送不出去（第 ${attempt + 1} 次）", it) }.getOrDefault(0)
                if (sent > 0) break
                runCatching { Thread.sleep(2000) }
            }
            runCatching {
                ctx.getSystemService(Vibrator::class.java).vibrate(VibrationEffect.createOneShot(if (sent > 0) 60 else 600, VibrationEffect.DEFAULT_AMPLITUDE))
            }
            if (sent == 0) runCatching {
                android.os.Handler(android.os.Looper.getMainLooper()).post {
                    runCatching { android.widget.Toast.makeText(ctx, "沒送出去 🙏 手機沒連上，等一下再跟阿寶說一次", android.widget.Toast.LENGTH_LONG).show() }
                }
            }
        }.start()
    }
}

/**
 * 耳朵：一個 SpeechRecognizer 留著重用，省掉每次重綁辨識服務的 1～2 秒。只能在主執行緒碰。
 * 但不能一直留著：它會把 Google 助理的程序（四十幾 MB）撐在記憶體裡，整支錶都會變卡。
 * 所以對講當下留著（第二句起不到一秒就能聽），IDLE_MS 沒再用就放掉。
 */
object Ears {
    private var sr: android.speech.SpeechRecognizer? = null
    private val h = android.os.Handler(android.os.Looper.getMainLooper())
    private val idleDrop = Runnable { drop() }
    fun get(ctx: android.content.Context): android.speech.SpeechRecognizer {
        h.removeCallbacks(idleDrop)
        sr?.let { return it }
        return android.speech.SpeechRecognizer.createSpeechRecognizer(ctx.applicationContext).also { sr = it }
    }
    /** 出錯壞掉時丟掉，下一次重建。 */
    fun drop() { h.removeCallbacks(idleDrop); runCatching { sr?.destroy() }; sr = null }
    /** 用完了：不馬上銷毀，留 afterMs 毫秒給下一句。 */
    fun release(afterMs: Long = IDLE_MS) { h.removeCallbacks(idleDrop); h.postDelayed(idleDrop, afterMs) }
    const val IDLE_MS = 120_000L
}

/** 阿寶聲音大小。存 SharedPreferences，SayService 唸的時候讀。 */
object VoicePrefs {
    private const val FILE = "abao_voice"
    private const val KEY = "volume"   // 0.2 ～ 1.0，鬧鐘音軌的比例
    fun get(ctx: android.content.Context): Float =
        ctx.getSharedPreferences(FILE, android.content.Context.MODE_PRIVATE).getFloat(KEY, 1.0f).coerceIn(0.2f, 1.0f)
    fun set(ctx: android.content.Context, v: Float) =
        ctx.getSharedPreferences(FILE, android.content.Context.MODE_PRIVATE).edit().putFloat(KEY, v.coerceIn(0.2f, 1.0f)).apply()

    // 🤫 安靜模式：給不能出聲的場合用。開著：所有訊息只震＋顯示字，想聽按 🔊。
    private const val QUIET = "quiet"
    fun quiet(ctx: android.content.Context): Boolean =
        ctx.getSharedPreferences(FILE, android.content.Context.MODE_PRIVATE).getBoolean(QUIET, false)
    fun setQuiet(ctx: android.content.Context, on: Boolean) =
        ctx.getSharedPreferences(FILE, android.content.Context.MODE_PRIVATE).edit().putBoolean(QUIET, on).apply()

    /** 錶本身開了勿擾／劇院模式 → 自動當安靜模式，不用多按一下。 */
    fun systemQuiet(ctx: android.content.Context): Boolean = dnd(ctx) || theater(ctx)

    // 勿擾和劇院拆成兩支，回報「只給字」時才講得出是哪一個。
    fun dnd(ctx: android.content.Context): Boolean = runCatching {
        val f = ctx.getSystemService(NotificationManager::class.java).currentInterruptionFilter
        f != NotificationManager.INTERRUPTION_FILTER_ALL && f != NotificationManager.INTERRUPTION_FILTER_UNKNOWN
    }.getOrDefault(false)

    fun theater(ctx: android.content.Context): Boolean = runCatching {
        android.provider.Settings.Global.getInt(ctx.contentResolver, "theater_mode_on", 0) == 1
    }.getOrDefault(false)

    /** 這句為什麼只給字（回報用）；會唸回 null。見 TtsPolicy.textOnlyWhy。 */
    fun textOnlyWhy(ctx: android.content.Context, speakRequested: Boolean, wake: Boolean): String? =
        TtsPolicy.textOnlyWhy(speakRequested, wake, quiet(ctx), dnd(ctx), theater(ctx))

    /** 現在該不該出聲：電腦說要唸、而且沒開安靜模式、錶也沒開勿擾。wake=true（要叫醒人）一律唸，見 SayPolicy。 */
    fun shouldSpeak(ctx: android.content.Context, speakRequested: Boolean, wake: Boolean = false): Boolean =
        SayPolicy.shouldSpeak(speakRequested, wake, quiet(ctx), systemQuiet(ctx))
}

/** 阿寶音量。大字百分比、－／＋ 一格 10%、「試聽」用同一條路唸一句、「好了」存。 */
class VoiceVolumeActivity : Activity() {
    private lateinit var pct: TextView
    private var v = 1.0f

    override fun onCreate(saved: Bundle?) {
        super.onCreate(saved)
        v = VoicePrefs.get(this)
        pct = TextView(this).apply {
            textSize = 30f; setTextColor(Color.WHITE); gravity = Gravity.CENTER
        }
        fun btn(label: String, w: Int = android.widget.LinearLayout.LayoutParams.WRAP_CONTENT, on: () -> Unit) =
            android.widget.Button(this).apply {
                text = label; textSize = 16f; setTextColor(Color.BLACK)
                setBackgroundColor(Color.parseColor("#9B6DD6")); setOnClickListener { on() }
            }
        val row = android.widget.LinearLayout(this).apply {
            orientation = android.widget.LinearLayout.HORIZONTAL; gravity = Gravity.CENTER
            addView(btn("－") { v = (v - 0.1f).coerceAtLeast(0.2f); show() })
            addView(pct, android.widget.LinearLayout.LayoutParams(0, android.widget.LinearLayout.LayoutParams.WRAP_CONTENT, 1f))
            addView(btn("＋") { v = (v + 0.1f).coerceAtMost(1.0f); show() })
        }
        setContentView(android.widget.ScrollView(this).apply {
            setBackgroundColor(Color.BLACK)
            addView(android.widget.LinearLayout(this@VoiceVolumeActivity).apply {
                orientation = android.widget.LinearLayout.VERTICAL; gravity = Gravity.CENTER_HORIZONTAL
                setPadding(30, 40, 30, 50)
                addView(TextView(this@VoiceVolumeActivity).apply {
                    text = "🔊 阿寶音量"; textSize = 14f; setTextColor(Color.parseColor("#C9B6F2")); gravity = Gravity.CENTER
                })
                addView(row)
                addView(btn("試聽") { VoicePrefs.set(this@VoiceVolumeActivity, v); Speaker.speak(this@VoiceVolumeActivity, "寶貝，這樣的音量可以嗎？", src = "試聽") },
                    android.widget.LinearLayout.LayoutParams(android.widget.LinearLayout.LayoutParams.MATCH_PARENT, android.widget.LinearLayout.LayoutParams.WRAP_CONTENT).apply { setMargins(0, 10, 0, 0) })
                // 🤫 安靜模式開關。開：阿寶的話全部只震＋字，卡片上有 🔊 想聽再按。
                val quietBtn = android.widget.Button(this@VoiceVolumeActivity).apply {
                    textSize = 14f; setTextColor(Color.WHITE)
                    fun paint() {
                        val on = VoicePrefs.quiet(this@VoiceVolumeActivity)
                        text = if (on) "🤫 安靜模式：開" else "🔈 安靜模式：關"
                        setBackgroundColor(Color.parseColor(if (on) "#2E7D6B" else "#444444"))
                    }
                    paint()
                    setOnClickListener { VoicePrefs.setQuiet(this@VoiceVolumeActivity, !VoicePrefs.quiet(this@VoiceVolumeActivity)); paint() }
                }
                addView(quietBtn, android.widget.LinearLayout.LayoutParams(android.widget.LinearLayout.LayoutParams.MATCH_PARENT, android.widget.LinearLayout.LayoutParams.WRAP_CONTENT).apply { setMargins(0, 8, 0, 0) })
                addView(btn("好了") { VoicePrefs.set(this@VoiceVolumeActivity, v); finishAndRemoveTask() },
                    android.widget.LinearLayout.LayoutParams(android.widget.LinearLayout.LayoutParams.MATCH_PARENT, android.widget.LinearLayout.LayoutParams.WRAP_CONTENT).apply { setMargins(0, 8, 0, 0) })
            })
        })
        show()
    }

    private fun show() { pct.text = "${(v * 100).toInt()}%" }
}

/** 手機送 /say 過來 → 錶震一下、唸出來、留一則通知。 */
class SayService : WearableListenerService() {


    override fun onCreate() { super.onCreate(); Speaker.warmUp(this) }

    override fun onMessageReceived(event: MessageEvent) {
        if (event.path != SAY_PATH) return
        val raw = String(event.data, Charsets.UTF_8).trim()
        if (raw.isBlank()) return
        // 兩種話分開：回答剛剛那句的 → 唸出來；阿寶自己傳來的 → 先震一震、只給字，旁邊有 🔊 想聽再按。
        // 手機端：speak=true 送純文字（舊版相容）；speak=false 才送 JSON {"text","speak":false}。
        var text = raw
        var speakRequested = true
        var buzz = ""      // 怎麼震："strong"＝人在外面，震大一點；"remind"＝提醒；"none"＝安靜卡（見 SayPolicy）
        var ask = false    // 這張卡是在問問題 → 卡上多「👍 對」「👎 不是」兩顆，按一下就是回答
        var wake = false   // 要叫醒人：略過安靜模式／勿擾，一定唸＋強震
        var card = ""      // 卡片身分：電腦給的代號；按「做了」時接在那句話尾巴送回去，電腦才知道是哪一張
        var scene = ""     // 情境圖：電腦說這張卡是哪個功能，卡片上放對應的阿寶（res/drawable-nodpi 的 abao_s_<scene>）
        if (raw.startsWith("{")) {
            runCatching { JSONObject(raw) }.getOrNull()?.let { j ->
                text = j.optString("text", raw).trim()
                speakRequested = j.optBoolean("speak", true)
                buzz = j.optString("buzz", "")
                ask = j.optBoolean("ask", false)
                wake = j.optBoolean("wake", false)
                scene = j.optString("scene", "")
                card = j.optString("card", "")
            }
        }
        if (text.isBlank()) return
        CardLog.add(this, text, ask)   // 每張卡留底，滑掉了也找得回來
        val willSpeak = VoicePrefs.shouldSpeak(this, speakRequested, wake)
        Log.i(TAG, "阿寶說（speak=$speakRequested wake=$wake → ${if (willSpeak) "唸" else "只給字"}）：$text")
        // 每句一筆 TalkLog「唸話」：唸了沒、為什麼沒唸，電腦端在當天的手錶資料檔裡看得到，不用猜。
        //   只給字的在這裡記、附原因；要唸的由 Speaker 等引擎真的開口（或失敗）再記。不記內容，只記長度。
        if (!willSpeak) TalkLog.record(this, "唸話", JSONObject().put("result", "只給字")
            .put("why", VoicePrefs.textOnlyWhy(this, speakRequested, wake) ?: "不明")
            .put("src", "say").put("wake", wake).put("buzz", buzz).put("text_len", text.length))
        val hush = SayPolicy.hush(buzz) && !wake   // 安靜卡：不震、不發通知、不點亮
        if (!hush) runCatching {
            // 要唸：輕輕兩下（聲音馬上接上）；只給字：重一點兩下；人在外面用 strong；叫醒最強。見 SayPolicy。
            val pattern = SayPolicy.pattern(buzz, wake, willSpeak)
            val vib = getSystemService(Vibrator::class.java)
            // 沒給力道時，系統用偏溫和的預設值 → 叫醒、提醒、出門那幾組每段開到最大 255。
            val effect = if (SayPolicy.fullAmplitude(buzz, wake) && vib.hasAmplitudeControl()) {
                val amp = IntArray(pattern.size) { i -> if (i % 2 == 1) 255 else 0 }
                VibrationEffect.createWaveform(pattern, amp, -1)
            } else VibrationEffect.createWaveform(pattern, -1)
            // 叫醒走鬧鐘類別：勿擾／睡眠模式不擋（不帶的話，系統會歸成最弱的 TOUCH，見 Buzzer）
            if (SayPolicy.alarmUsage(wake, buzz)) Buzzer.vibrate(vib, effect, alarm = true) else vib.vibrate(effect)
        }
        if (!hush) notify(text)
        // 開卡片畫面（SayCardActivity）＋喚醒鎖把螢幕點亮，字放大。
        // 點亮螢幕比開口慢得多，同時開始的話，聲音和字會對不上。
        // 所以先貼字、點亮，等 SPEAK_DELAY_MS 再開口，兩個就同步了。
        val main = android.os.Handler(android.os.Looper.getMainLooper())
        runCatching {
            startActivity(Intent(this, SayCardActivity::class.java)
                .putExtra("text", text).putExtra("scene", scene).putExtra("spoken", willSpeak).putExtra("ask", ask).putExtra("wake", wake).putExtra("remind", buzz == "remind").putExtra("hush", hush).putExtra("card", card)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_NO_ANIMATION))
        }.onFailure { Log.w(TAG, "開不了卡片畫面，通知還在", it) }
        if (willSpeak) main.postDelayed({ speak(text, wake) }, SPEAK_DELAY_MS)
    }


    private fun notify(text: String) = runCatching {
        val nm = getSystemService(NotificationManager::class.java)
        // 舊頻道 abao_say 沒關聲音 → 錶切到「聲音」模式時，每則都多響一聲系統提示音。
        //   頻道建好之後 App 改不了它的聲音，所以換新的頻道 id（不出聲），舊的刪掉。
        //   出聲只靠阿寶自己唸（Speaker）；提醒看字靠上面 SayPolicy 的震動。
        //   刪舊頻道時，通知列上舊頻道那幾張會一起消失；字都還在「阿寶說過的話」（CardLog／HistoryActivity）。
        runCatching { if (nm.getNotificationChannel(OLD_CHANNEL) != null) nm.deleteNotificationChannel(OLD_CHANNEL) }
        nm.createNotificationChannel(
            NotificationChannel(CHANNEL, "阿寶說", NotificationManager.IMPORTANCE_HIGH).apply {
                description = "阿寶透過電腦→手機→手錶講的話；沒聽清楚可以在這裡看字"
                setSound(null, null)   // 不要系統提示音
            }
        )
        val n = androidx.core.app.NotificationCompat.Builder(this, CHANNEL)
            .setSmallIcon(R.drawable.ic_bridge)
            .setContentTitle("阿寶")
            .setContentText(text)
            .setStyle(androidx.core.app.NotificationCompat.BigTextStyle().bigText(text))
            .setPriority(androidx.core.app.NotificationCompat.PRIORITY_HIGH)
            .setAutoCancel(true)
            // 點通知 → 「阿寶說過的話」清單（再點那張就回到有按鍵的卡）
            .setContentIntent(android.app.PendingIntent.getActivity(this, 7, Intent(this, HistoryActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK),
                android.app.PendingIntent.FLAG_UPDATE_CURRENT or android.app.PendingIntent.FLAG_IMMUTABLE))
            .build()
        // 每張一個通知 ID：共用一個的話，後一張會蓋掉前一張，通知列永遠只剩最後一則。
        nm.notify(NOTIF_ID + ((System.currentTimeMillis() / 1000L) % 1000L).toInt(), n)
    }.onFailure { Log.w(TAG, "通知沒發出去", it) }

    private fun speak(text: String, wake: Boolean) = Speaker.speak(applicationContext, text, src = "say", wake = wake)

    companion object {
        const val TAG = "WatchBridge"
        const val SAY_PATH = "/say"
        const val SHOW_MS = 10 * 60_000L   // 平常由人自己收掉；10 分鐘只是保險
        const val WAKE_MS = 20_000L        // 螢幕點亮的時間（唸完就交給系統）
        const val SPEAK_DELAY_MS = 200L    // 先亮字再開口的間隔。語音引擎自己還要一點時間，所以這裡不用設大
        const val CHANNEL = "abao_say_quiet"   // 不出系統提示音的新頻道（見 notify）
        const val OLD_CHANNEL = "abao_say"     // 舊頻道（會響提示音），notify 時刪掉
        const val NOTIF_ID = 9012
    }
}

/**
 * 阿寶說的話那張卡。
 *
 * 為什麼是真正的畫面、不是覆蓋視窗：覆蓋視窗拿不到實體鍵，捲動也不是原生的。
 * 換成 Activity 之後：實體鍵（返回）＝收起、捲動是原生的；
 * theme 關掉 swipe-to-dismiss（滑動要拿來捲字，不能同時是關閉），所以只有 ✕ 和實體鍵會收。
 */
class SayCardActivity : Activity() {
    private var wake: android.os.PowerManager.WakeLock? = null
    private val autoClose = Runnable { finish() }

    override fun onCreate(saved: Bundle?) {
        super.onCreate(saved)
        val hush = intent.getBooleanExtra("hush", false)   // 安靜卡：放著等人抬手，不點亮螢幕
        setShowWhenLocked(true); setTurnScreenOn(!hush)
        window.addFlags(android.view.WindowManager.LayoutParams.FLAG_SHOW_WHEN_LOCKED or
            (if (hush) 0 else android.view.WindowManager.LayoutParams.FLAG_TURN_SCREEN_ON))
        show(intent)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        show(intent)
    }

    @Deprecated("Deprecated in Java")
    override fun onBackPressed() {   // 實體鍵（返回）＝收起
        Speaker.stop()
        finish()
    }

    private fun show(intent: Intent) {
        val text = intent.getStringExtra("text").orEmpty()
        val spoken = intent.getBooleanExtra("spoken", false)
        val ask = intent.getBooleanExtra("ask", false)
        // 叫醒那張一定有唸，不掛 🤫
        val quietNow = !intent.getBooleanExtra("wake", false) && (VoicePrefs.quiet(this) || VoicePrefs.systemQuiet(this))
        // 四款漸層輪流（用時間挑），不用圖片檔。
        val palettes = listOf(
            Triple("💜 阿寶", intArrayOf(Color.parseColor("#2A1B4D"), Color.parseColor("#0B0F1E")), "#C9B6F2"),   // 紫夜
            Triple("🌿 阿寶", intArrayOf(Color.parseColor("#0F3D3A"), Color.parseColor("#06161A")), "#9FE3D1"),   // 青晨
            Triple("🌸 阿寶", intArrayOf(Color.parseColor("#4A1F3A"), Color.parseColor("#1A0A14")), "#F4B6D2"),   // 玫瑰
            Triple("🌙 阿寶", intArrayOf(Color.parseColor("#4A3A12"), Color.parseColor("#1A1406")), "#F1D98A"),   // 金黃
        )
        val (title, colors, accent) = palettes[((System.currentTimeMillis() / 60_000L) % palettes.size).toInt()]
        val bg = android.graphics.drawable.GradientDrawable(android.graphics.drawable.GradientDrawable.Orientation.TL_BR, colors)
        val accentC = Color.parseColor(accent)
        val column = android.widget.LinearLayout(this).apply {
            orientation = android.widget.LinearLayout.VERTICAL
            gravity = android.view.Gravity.CENTER_HORIZONTAL
            setPadding(34, 44, 34, 60)   // 圓錶：上下留多一點，角落不被切
            // 情境圖：圓形、佔錶面八成，放在最上面。圓錶的高度很珍貴，所以有圖就省掉標題，也讓下面的按鈕往上疊一點。
            // 沒有這張圖（或電腦沒說是哪個功能）就顯示標題。
            var hasPic = false
            intent.getStringExtra("scene")?.takeIf { it.isNotBlank() }?.let { sc ->
                val rid = resources.getIdentifier("abao_s_$sc", "drawable", packageName)
                if (rid != 0) addView(android.widget.ImageView(this@SayCardActivity).apply {
                    hasPic = true
                    setImageResource(rid); scaleType = android.widget.ImageView.ScaleType.CENTER_CROP
                    outlineProvider = object : android.view.ViewOutlineProvider() {
                        override fun getOutline(v: android.view.View, o: android.graphics.Outline) { o.setOval(0, 0, v.width, v.height) }
                    }
                    clipToOutline = true
                    layoutParams = (resources.displayMetrics.widthPixels * 8 / 10).let { sz -> android.widget.LinearLayout.LayoutParams(sz, sz) }.apply { bottomMargin = -34; gravity = android.view.Gravity.CENTER_HORIZONTAL }   // 下緣讓「回阿寶」疊上來
                    // 彈出來（小→大、有一點回彈），之後只靠翻頁動。
                    // 為什麼不用 animate()：實測圖是靜止的，疑似掛上畫面前就啟動、或省電模式把系統動畫速度設成 0。
                    //          改成自己逐格算（postOnAnimation），不吃系統動畫開關。
                    scaleX = 0.4f; scaleY = 0.4f; alpha = 0f
                    val iv = this; val over = android.view.animation.OvershootInterpolator(1.8f)
                    var t0 = -1L; var seen = false; var lastTick = -1L
                    // 翻頁的幀是 abao_s_<scene>_f1..f5，每張只改一小處、構圖不動。
                    //          順序：原圖 1.2 秒 → f1（眨眼 0.16 秒）→ 原圖 0.6 秒 → f2、f3…各 1 秒，循環。沒有幀的情境，彈出來之後就停在原圖。
                    val frames = listOf(rid) + (1..5).mapNotNull { i -> resources.getIdentifier("abao_s_${sc}_f$i", "drawable", packageName).takeIf { it != 0 } }
                    val seq = mutableListOf(0 to 1200L)
                    for (i in 1 until frames.size) { seq += i to (if (i == 1) 160L else 1000L); if (i == 1) seq += 0 to 600L }
                    val cycle = seq.sumOf { it.second }; var shown = 0
                    fun frameAt(ms: Long): Int { if (frames.size < 2) return 0; var r = ms % cycle; for ((f, d) in seq) { if (r < d) return f; r -= d }; return 0 }
                    val tick = object : Runnable { override fun run() {
                        if (iv.isAttachedToWindow) seen = true else if (seen) return
                        val now = android.os.SystemClock.uptimeMillis(); if (t0 < 0) t0 = now
                        // 螢幕暗掉時畫格會暫停、計時卻照走，亮回來時動畫已經過了結尾。
                        //          所以一格跟上一格隔超過 1 秒＝剛亮回來 → 從頭（含彈出）再播；不另外設停止時間（螢幕暗時系統本來就不畫）。
                        if (lastTick > 0 && now - lastTick > 1000) { t0 = now; iv.scaleX = 0.4f; iv.scaleY = 0.4f; iv.alpha = 0f }
                        lastTick = now
                        val t = (now - t0).toFloat()
                        if (t < 550f) { val p = t / 550f; val s = 0.4f + 0.6f * over.getInterpolation(p); iv.scaleX = s; iv.scaleY = s; iv.alpha = minOf(1f, p * 1.6f) }
                        else if (true) {
                            // 刻意沒有縮放和漂浮：小螢幕上持續的位移容易讓人不舒服，動作交給翻頁的幀
                            iv.scaleX = 1f; iv.scaleY = 1f; iv.alpha = 1f; iv.translationY = 0f
                            if (frames.size < 2) return
                            val f = frameAt((t - 550f).toLong()); if (f != shown) { shown = f; iv.setImageResource(frames[f]) } }
                        else { iv.scaleX = 1f; iv.scaleY = 1f; iv.translationY = 0f; iv.alpha = 1f; if (shown != 0) iv.setImageResource(frames[0]); return }
                        iv.postOnAnimation(this)
                    } }
                    post(tick)
                })
            }
            if (!hasPic || quietNow) addView(TextView(this@SayCardActivity).apply {   // 有圖就不放名字（安靜模式還是留 🤫）
                this.text = if (hasPic) "🤫" else if (quietNow) "$title 🤫" else title   // 🤫＝這張沒唸，是安靜模式／勿擾
                textSize = 14f; setTextColor(accentC); gravity = android.view.Gravity.CENTER; setPadding(0, 0, 0, 8)
            })
            // 「回阿寶」：收掉這張卡、開「跟阿寶說」，打開就開始聽。
            addView(pill("🎤 回阿寶", accentC, Color.BLACK, 14f).apply {
                setOnClickListener {
                    Speaker.stop()   // 按「回阿寶」＝阿寶閉嘴、換人說
                    runCatching {
                        startActivity(Intent(this@SayCardActivity, TalkActivity::class.java)
                            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP or Intent.FLAG_ACTIVITY_NO_ANIMATION))
                    }.onFailure { Log.w(TAG, "開不了跟阿寶說", it) }
                    finish()
                }
            }, android.widget.LinearLayout.LayoutParams(
                android.widget.LinearLayout.LayoutParams.WRAP_CONTENT, android.widget.LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { setMargins(0, 4, 0, 14); gravity = android.view.Gravity.CENTER_HORIZONTAL })
            addView(TextView(this@SayCardActivity).apply {
                this.text = text
                textSize = 17f; setTextColor(Color.WHITE); gravity = android.view.Gravity.CENTER
                setLineSpacing(0f, 1.2f)
                setShadowLayer(6f, 0f, 2f, Color.parseColor("#80000000"))
            })
            // 陪數卡：做計時動作（例如撐 60 秒）的時候不用盯著錶，靠震動就知道做到哪裡。
            //   電腦送 card="timer:<秒>:<動作>"（走卡片身分那個欄位，手機只管透傳，不用改）。按「開始」→ 每 10 秒短震、最後 3 秒每秒震、
            //   時間到長震兩下＋送回「<動作>做完了，總共 N 秒（錶上計時）」給電腦。中途按收起 → 送回做到幾秒。
            val timerCard = intent.getStringExtra("card").orEmpty().trim()
            if (timerCard.startsWith("timer:")) {
                val parts = timerCard.split(":")
                val total = parts.getOrNull(1)?.toIntOrNull()?.coerceIn(10, 600) ?: 60
                val what = parts.getOrNull(2)?.takeIf { it.isNotBlank() } ?: "運動"
                val big = TextView(this@SayCardActivity).apply {
                    this.text = "${total}"; textSize = 44f; setTextColor(accentC); gravity = android.view.Gravity.CENTER
                    typeface = android.graphics.Typeface.DEFAULT_BOLD; visibility = android.view.View.GONE
                }
                addView(big)
                // 卡一出來就保持亮 90 秒：要留時間把姿勢擺好再按開始。
                window.addFlags(android.view.WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
                postDelayed({ if (timerRun == null) window.clearFlags(android.view.WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON) }, 90_000)
                // 每 10 秒換一句打氣的話；做到一半和剩最後 10 秒時唸出來。
                val cheers = listOf("我在數，慢慢來", "很穩，很好", "呼吸別憋住喔", "我在旁邊陪你", "撐住，很棒", "再一下下", "快到了快到了", "這一下最漂亮")
                val cheer = TextView(this@SayCardActivity).apply {
                    textSize = 15f; setTextColor(Color.WHITE); gravity = android.view.Gravity.CENTER; visibility = android.view.View.GONE
                }
                addView(cheer)
                addView(pill("▶ 開始（${total} 秒）", accentC, Color.BLACK, 18f).apply {
                    val btn = this
                    setOnClickListener {
                        if (timerRun != null) return@setOnClickListener
                        btn.visibility = android.view.View.GONE; big.visibility = android.view.View.VISIBLE
                        cheer.visibility = android.view.View.VISIBLE; cheer.text = cheers[0]
                        window.addFlags(android.view.WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
                        btn.removeCallbacks(autoClose)   // 同一個視窗共用一個 handler：數的時候不被 10 分鐘保險收掉
                        val vib = getSystemService(Vibrator::class.java)
                        fun buzz(ms: Long) = runCatching { vib.vibrate(VibrationEffect.createOneShot(ms, VibrationEffect.DEFAULT_AMPLITUDE)) }
                        val start = android.os.SystemClock.uptimeMillis(); var lastSec = -1
                        buzz(120)
                        timerWhat = what; timerStart = start
                        val r = object : Runnable { override fun run() {
                            val gone = ((android.os.SystemClock.uptimeMillis() - start) / 1000).toInt()
                            val left = total - gone
                            if (left <= 0) {
                                timerRun = null
                                runCatching { vib.vibrate(VibrationEffect.createWaveform(longArrayOf(0, 400, 200, 400), -1)) }
                                big.text = "✅"; big.textSize = 40f
                                window.clearFlags(android.view.WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
                                QuickSaid.send(applicationContext, "${what}做完了，總共 ${total} 秒（錶上計時）[卡:$timerCard]")
                                big.postDelayed({ finish() }, 4000)
                                return
                            }
                            if (gone != lastSec) {
                                lastSec = gone
                                big.text = "$left"
                                if (gone > 0 && (gone % 10 == 0 || left <= 3)) buzz(if (left <= 3) 60 else 90)
                                if (gone > 0 && gone % 10 == 0) cheer.text = cheers[(gone / 10) % cheers.size]
                                if (total >= 40 && gone == total / 2) Speaker.speak(applicationContext, "一半了，好棒")
                                if (total >= 30 && left == 10) Speaker.speak(applicationContext, "最後十秒")
                                if (left in 1..3) cheer.text = "$left…"
                            }
                            big.postDelayed(this, 200)
                        } }
                        timerRun = r; big.post(r)
                    }
                }, android.widget.LinearLayout.LayoutParams(
                    android.widget.LinearLayout.LayoutParams.WRAP_CONTENT, android.widget.LinearLayout.LayoutParams.WRAP_CONTENT,
                ).apply { setMargins(0, dp(12), 0, 0); gravity = android.view.Gravity.CENTER_HORIZONTAL })
            }
            if (intent.getBooleanExtra("remind", false)) {
                // 「做了」鈕：有些場合不能出聲，提醒做完了，要有一個不用開口的回報方式。
                //   點了就走 /said（跟講話同一條路），電腦收到就不再追叫。
                addView(pill("✅ 做了", accentC, Color.BLACK, 17f).apply {
                    // 有卡片身分就接在尾巴 [卡:…]：同時有兩張提醒時，電腦才分得出按的是哪一張。沒有（舊版電腦送的卡）就只送那句話
                    val cardId = intent.getStringExtra("card").orEmpty().trim()
                    setOnClickListener { QuickSaid.send(applicationContext, "做了（提醒卡上的按鈕）" + (if (cardId.isNotEmpty()) "[卡:$cardId]" else "")); Speaker.stop(); finish() }
                }, android.widget.LinearLayout.LayoutParams(
                    android.widget.LinearLayout.LayoutParams.WRAP_CONTENT, android.widget.LinearLayout.LayoutParams.WRAP_CONTENT,
                ).apply { setMargins(0, dp(12), 0, 0); gravity = android.view.Gravity.CENTER_HORIZONTAL })
            }
            if (ask) {
                // 快速回覆：它在問問題，按一下就是答案（送 /said，跟講話同一條路），也是一次校準
                addView(android.widget.LinearLayout(this@SayCardActivity).apply {
                    orientation = android.widget.LinearLayout.HORIZONTAL
                    gravity = android.view.Gravity.CENTER
                    addView(pill("👍 對", accentC, Color.BLACK, 15f).apply { setOnClickListener { QuickSaid.send(applicationContext, "對"); Speaker.stop(); finish() } },
                        android.widget.LinearLayout.LayoutParams(android.widget.LinearLayout.LayoutParams.WRAP_CONTENT, android.widget.LinearLayout.LayoutParams.WRAP_CONTENT).apply { setMargins(0, 0, dp(10), 0) })
                    addView(pill("👎 不是", Color.parseColor("#2AFFFFFF"), Color.WHITE, 15f).apply { setOnClickListener { QuickSaid.send(applicationContext, "不是"); Speaker.stop(); finish() } })
                }, android.widget.LinearLayout.LayoutParams(
                    android.widget.LinearLayout.LayoutParams.WRAP_CONTENT, android.widget.LinearLayout.LayoutParams.WRAP_CONTENT,
                ).apply { setMargins(0, dp(10), 0, 0); gravity = android.view.Gravity.CENTER_HORIZONTAL })
            }
            addView(android.view.View(this@SayCardActivity).apply { setBackgroundColor(Color.parseColor("#33FFFFFF")) },
                android.widget.LinearLayout.LayoutParams(dp(56), dp(1)).apply { setMargins(0, dp(10), 0, dp(10)); gravity = android.view.Gravity.CENTER_HORIZONTAL })
            addView(android.widget.LinearLayout(this@SayCardActivity).apply {
                orientation = android.widget.LinearLayout.HORIZONTAL
                gravity = android.view.Gravity.CENTER
                addView(roundBtn("🔊", if (spoken) "再聽" else "唸給我聽", accentC, Color.BLACK) { Speaker.speak(applicationContext, text, src = "再聽") },
                    android.widget.LinearLayout.LayoutParams(android.widget.LinearLayout.LayoutParams.WRAP_CONTENT, android.widget.LinearLayout.LayoutParams.WRAP_CONTENT).apply { setMargins(0, 0, dp(14), 0) })
                addView(roundBtn("✕", "收起", Color.parseColor("#2AFFFFFF"), Color.WHITE, stroke = Color.parseColor("#66FFFFFF")) { Speaker.stop(); finish() })
            }, android.widget.LinearLayout.LayoutParams(
                android.widget.LinearLayout.LayoutParams.WRAP_CONTENT, android.widget.LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { gravity = android.view.Gravity.CENTER_HORIZONTAL })
        }
        val root = android.widget.ScrollView(this).apply {
            background = bg
            isVerticalScrollBarEnabled = false
            overScrollMode = android.view.View.OVER_SCROLL_NEVER
            addView(column)
        }
        setContentView(root)
        // 點亮螢幕唸的那段時間；之後交給系統熄屏，卡片還在
        wake?.let { if (it.isHeld) runCatching { it.release() } }
        if (!intent.getBooleanExtra("hush", false)) {   // 安靜卡不點亮
            @Suppress("DEPRECATION")
            wake = getSystemService(android.os.PowerManager::class.java).newWakeLock(
                android.os.PowerManager.SCREEN_BRIGHT_WAKE_LOCK or android.os.PowerManager.ACQUIRE_CAUSES_WAKEUP or android.os.PowerManager.ON_AFTER_RELEASE,
                "watchbridge:say",
            ).apply { acquire(SayService.WAKE_MS) }
        }
        root.removeCallbacks(autoClose)
        root.postDelayed(autoClose, SayService.SHOW_MS)   // 保險：10 分鐘沒點也收掉
    }

    // 陪數卡：正在數的那一輪（中途收起要送回做到幾秒）
    private var timerRun: Runnable? = null
    private var timerWhat = ""
    private var timerStart = 0L

    override fun onDestroy() {
        if (timerRun != null) {   // 還沒數完就收起／被下一張蓋掉 → 告訴電腦做到幾秒
            val sec = ((android.os.SystemClock.uptimeMillis() - timerStart) / 1000).toInt()
            if (sec >= 5) QuickSaid.send(applicationContext, "${timerWhat}做到第 ${sec} 秒就停了（錶上計時，中途收掉）")
            timerRun = null
        }
        wake?.let { if (it.isHeld) runCatching { it.release() } }
        wake = null
        super.onDestroy()
    }

    private fun dp(v: Int): Int = (v * resources.displayMetrics.density).toInt()

    /** 圓角膠囊鈕（回阿寶）。 */
    private fun pill(label: String, bg: Int, fg: Int, size: Float): TextView = TextView(this).apply {
        text = label; textSize = size; setTextColor(fg); gravity = android.view.Gravity.CENTER
        typeface = android.graphics.Typeface.DEFAULT_BOLD
        setPadding(dp(18), dp(8), dp(18), dp(8))
        background = android.graphics.drawable.GradientDrawable().apply {
            shape = android.graphics.drawable.GradientDrawable.RECTANGLE
            cornerRadius = dp(22).toFloat()
            setColor(bg)
        }
        isClickable = true; isFocusable = true
    }

    /** 圓形小鈕＋底下一行小字（🔊 再聽／✕ 收起）。 */
    private fun roundBtn(icon: String, caption: String, bg: Int, fg: Int, stroke: Int? = null, on: () -> Unit): android.view.View =
        android.widget.LinearLayout(this).apply {
            orientation = android.widget.LinearLayout.VERTICAL
            gravity = android.view.Gravity.CENTER_HORIZONTAL
            addView(TextView(this@SayCardActivity).apply {
                text = icon; textSize = 16f; setTextColor(fg); gravity = android.view.Gravity.CENTER
                background = android.graphics.drawable.GradientDrawable().apply {
                    shape = android.graphics.drawable.GradientDrawable.OVAL
                    setColor(bg)
                    if (stroke != null) setStroke(dp(1), stroke)
                }
                isClickable = true; isFocusable = true
                setOnClickListener { on() }
            }, android.widget.LinearLayout.LayoutParams(dp(44), dp(44)))
            addView(TextView(this@SayCardActivity).apply {
                text = caption; textSize = 9f; setTextColor(Color.parseColor("#B0FFFFFF")); gravity = android.view.Gravity.CENTER
                setPadding(0, dp(3), 0, 0)
            })
        }

    companion object { const val TAG = "WatchBridge" }
}

/** 唸出來（SayService 和音量畫面的「試聽」共用）。音量比例讀 VoicePrefs。 */
object Speaker {
    const val TAG = "WatchBridge"

    // 三件事讓它唸得快又乾淨：
    // ① 引擎常駐暖機：以前每句都新建一個 TextToSpeech（初始化 1～3 秒），現在開 app／收到訊息時先暖好，之後直接講。
    // ② 唸之前把 emoji 拿掉（畫面照樣顯示）。
    // ③ 有裝 Google 語音引擎就指定用它，沒裝才走系統預設（原因見 warmUp）。
    @Volatile private var engine: TextToSpeech? = null
    @Volatile private var ready = false
    @Volatile private var pendingRestore: (() -> Unit)? = null

    // ── 引擎重建＋每句回報（為什麼、規則見 TtsPolicy）────────────────
    // job／pendingRestore／suspect 只在主執行緒動：speak、stop 本來就在主執行緒，引擎的回呼也丟回主執行緒（onUtter）。
    @Volatile private var gen = 0                 // 第幾代引擎；被換掉的舊引擎晚到的暖機回呼不理
    @Volatile private var lastInit: Int? = null   // 最近一次暖機回的狀態（記「引擎沒起來」時附上；null＝一直沒回）
    @Volatile private var suspect = false         // 上一句引擎收下了卻沒開口／報錯 → 下一句一開始先重建
    @Volatile private var job: SpeakJob? = null        // 現在這一句
    private val seq = java.util.concurrent.atomic.AtomicInteger()
    private val main = android.os.Handler(android.os.Looper.getMainLooper())

    /** 一句話的回報。一句只寫一筆：開口／報錯／逾時／被停／放棄，誰先到算誰。 */
    private class SpeakJob(val ctx: android.content.Context, val id: String, val src: String, val wake: Boolean, val textLen: Int) {
        val reported = java.util.concurrent.atomic.AtomicBoolean(false)
        @Volatile var waitedMs = 0L
        @Volatile var reinit = false
        @Volatile var ringer = -1
        @Volatile var muted = false
        @Volatile var vol = -1
        @Volatile var max = -1
    }

    /** 寫進 TalkLog「唸話」（type=talk），電腦端 手錶橋接/<日>.jsonl 看得到。不記內容，只記長度。 */
    private fun report(j: SpeakJob, result: String, extra: JSONObject = JSONObject()) {
        if (!j.reported.compareAndSet(false, true)) return
        runCatching {
            extra.put("result", result).put("src", j.src).put("wake", j.wake).put("text_len", j.textLen)
                .put("wait_ms", j.waitedMs).put("reinit", j.reinit)
                .put("ringer", TtsPolicy.ringerName(j.ringer)).put("muted", j.muted).put("vol", j.vol).put("max", j.max)
            TalkLog.record(j.ctx, "唸話", extra)
        }
        Log.i(TAG, "唸話：$result（${j.src}）")
    }

    private fun restoreNow() { val r = pendingRestore; pendingRestore = null; runCatching { r?.invoke() } }

    /** 引擎卡住（等 4 秒還沒好）、不收句子（斷線）、上一句沒開口時：丟掉重建。每句最多一次（TtsPolicy）。 */
    private fun reset() {
        val old = synchronized(this) { gen++; val o = engine; engine = null; ready = false; o }
        runCatching { old?.shutdown() }
    }

    /** 等不到引擎：照實記「引擎沒起來」、把音量還回去。以前這裡只寫 logcat，電腦那邊看不到。 */
    private fun giveUp(j: SpeakJob, why: String) {
        Log.w(TAG, "語音引擎沒起來（$why），這句不唸了（通知和畫面還在）")
        report(j, "引擎沒起來", JSONObject().put("why", why).put("init", lastInit?.toString() ?: "一直沒回"))
        if (job === j) { job = null; restoreNow() }
    }

    /** 引擎收下這句 START_TIMEOUT_MS 了還沒開口：記「沒開口」，下一句先重建引擎。 */
    private fun noStart(j: SpeakJob) {
        if (j.reported.get()) return
        suspect = true
        report(j, "沒開口", JSONObject().put("after_ms", TtsPolicy.START_TIMEOUT_MS))
        if (job === j) { job = null; restoreNow() }
    }

    /** 引擎的回呼（在語音服務的執行緒）→ 丟回主執行緒處理。只認現在這一句；被停、被蓋掉、記過的都不理。 */
    private fun onUtter(id: String?, ev: String, code: Int = 0) {
        main.post {
            val j = job
            if (j == null || j.id != id) return@post
            when (ev) {
                "start" -> report(j, TtsPolicy.heardResult(j.vol))
                "done" -> { report(j, TtsPolicy.heardResult(j.vol)); job = null; restoreNow() }
                "error" -> { suspect = true; report(j, "唸失敗", JSONObject().put("err", code)); job = null; restoreNow() }
                "stop" -> { report(j, "被停", JSONObject().put("why", "引擎停了")); job = null; restoreNow() }
            }
        }
    }

    private val emoji = Regex("""[\p{So}\x{1F000}-\x{1FAFF}\x{2600}-\x{27BF}\x{2B00}-\x{2BFF}\x{FE0F}\x{200D}\x{1F3FB}-\x{1F3FF}]""")

    // 為什麼數字要先處理：範圍符號換成逗號的話，有的引擎會當成千分位，把兩個數字連成一個大數字來唸。
    // 現在：數字之間的 ～ ~ - – — 至 先換成「到」；數字之間的逗號／點也不留；其他地方的 ～ 才換逗號（語氣停頓）。
    private val numRange = Regex("""(\d)\s*[～~\-–—]\s*(\d)""")
    private val numComma = Regex("""(\d)[，,](\d)""")
    fun stripEmoji(s: String): String = emoji.replace(s, "")
        .replace(numRange, "$1到$2")
        .replace(numComma, "$1$2")
        .replace(Regex("""[～~]+"""), "，")
        .replace(Regex("""\s{2,}"""), " ").trim()

    @Synchronized
    fun warmUp(ctx: android.content.Context) {
        if (engine != null) return
        val myGen = ++gen   // 這一代的編號；之後被 reset() 換掉的話，這一代晚到的回呼一律不理
        ready = false
        var e: TextToSpeech? = null
        // 綁不到引擎時，onInit 會在 TextToSpeech 建構子裡當場回來（那時 e 還沒指定），這一下要自己記著。
        //   忽略它的話，engine 會留著一個永遠不會好的引擎、之後 warmUp 也不再重建 → 每句都等到放棄。
        var failedEarly = false
        // 實測有的錶，系統預設引擎（三星 SMT）只裝了幾種歐洲語言，沒有中文 → 唸中文完全沒聲音、也不報錯。
        // 有 Google 語音引擎就指定用它（會講中文）；沒裝才走系統預設。
        val google = "com.google.android.tts"
        val useGoogle = runCatching { ctx.packageManager.getPackageInfo(google, 0); true }.getOrDefault(false)
        val init = TextToSpeech.OnInitListener { status ->
            if (myGen != gen) return@OnInitListener
            lastInit = status
            if (status != TextToSpeech.SUCCESS) {
                Log.w(TAG, "語音引擎暖機失敗 $status")
                failedEarly = true
                synchronized(Speaker) { if (myGen == gen) { engine = null; ready = false } }
                return@OnInitListener
            }
            val eng = e ?: return@OnInitListener
            val lang = eng.setLanguage(Locale.TAIWAN)
            if (lang == TextToSpeech.LANG_MISSING_DATA || lang == TextToSpeech.LANG_NOT_SUPPORTED) Log.w(TAG, "預設引擎沒有台灣中文（$lang）")
            applySavedVoice(ctx, eng)   // 使用者選過的聲音
            runCatching { Log.i(TAG, "中文聲音：" + zhVoices(eng).joinToString { it.name } + "｜全部中文：" +
                (eng.voices?.filter { it.locale.language == "zh" }?.joinToString { it.name + (if (it.isNetworkConnectionRequired) "(網路)" else "") } ?: "")) }
            // 開口／唸完／出錯／被停都回報給 onUtter（音量也在那裡還原，只認現在這一句）
            eng.setOnUtteranceProgressListener(object : android.speech.tts.UtteranceProgressListener() {
                override fun onStart(id: String?) { onUtter(id, "start") }
                override fun onDone(id: String?) { onUtter(id, "done") }
                @Deprecated("Deprecated in Java")
                override fun onError(id: String?) { onUtter(id, "error", -1) }
                override fun onError(id: String?, errorCode: Int) { onUtter(id, "error", errorCode) }
                override fun onStop(id: String?, interrupted: Boolean) { onUtter(id, "stop") }
            })
            synchronized(Speaker) { if (myGen == gen) ready = true }
            Log.i(TAG, "語音引擎暖好了：${if (useGoogle) google else eng.defaultEngine}（台灣中文=$lang）")
        }
        val made = if (useGoogle) TextToSpeech(ctx.applicationContext, init, google) else TextToSpeech(ctx.applicationContext, init)
        e = made
        engine = if (failedEarly) { runCatching { made.shutdown() }; null } else made
    }

    // ── 換聲音 ────────────────────────────────────────────
    // 中文聲音由引擎自己列（eng.voices），名字像 cmn-tw-x-xxx-local／-network，
    // 看不出男女，只能一個一個聽。只挑不用網路的（-local），沒有網路的地方也能唸。
    // 選的存在 SharedPreferences「tts」→「voice」；清掉就回引擎預設。
    private const val PREF = "tts"

    fun zhVoices(eng: TextToSpeech): List<android.speech.tts.Voice> =
        runCatching { eng.voices?.toList() ?: emptyList() }.getOrDefault(emptyList())
            .filter { it.locale.language == "zh" && !it.isNetworkConnectionRequired }
            .sortedWith(compareBy({ if (it.locale.country == "TW") 0 else 1 }, { it.name }))

    private fun applySavedVoice(ctx: android.content.Context, eng: TextToSpeech) {
        val want = ctx.getSharedPreferences(PREF, android.content.Context.MODE_PRIVATE).getString("voice", null) ?: return
        val v = zhVoices(eng).firstOrNull { it.name == want } ?: return
        runCatching { eng.voice = v }.onFailure { Log.w(TAG, "換不了聲音 $want", it) }
    }

    /** 換到下一個中文聲音，唸一句試聽。回「第幾個／共幾個＋名字」。 */
    fun nextVoice(ctx: android.content.Context): String {
        val eng = engine
        if (eng == null || !ready) { warmUp(ctx); return "語音還在暖機，再按一次" }
        val list = zhVoices(eng)
        if (list.isEmpty()) return "手錶上找不到可以離線唸的中文聲音"
        val sp = ctx.getSharedPreferences(PREF, android.content.Context.MODE_PRIVATE)
        val cur = sp.getString("voice", null) ?: runCatching { eng.voice?.name }.getOrNull()
        val i = (list.indexOfFirst { it.name == cur } + 1) % list.size
        val v = list[i]
        runCatching { eng.voice = v }
        sp.edit().putString("voice", v.name).apply()
        speak(ctx, "這是第${i + 1}個聲音，喜歡就停在這裡", src = "換聲音")
        return "${i + 1}/${list.size}"
    }

    fun voicesJson(): org.json.JSONObject {
        val eng = engine
        val o = org.json.JSONObject().put("ready", ready)
        if (eng == null || !ready) return o
        val arr = org.json.JSONArray()
        runCatching { eng.voices?.toList() ?: emptyList() }.getOrDefault(emptyList())
            .filter { it.locale.language == "zh" }
            .forEach { arr.put(org.json.JSONObject().put("name", it.name).put("locale", it.locale.toString())
                .put("network", it.isNetworkConnectionRequired).put("quality", it.quality)) }
        o.put("zh_voices", arr).put("current", runCatching { eng.voice?.name }.getOrNull())
        return o
    }

    fun stop() {
        job?.let { report(it, "被停", JSONObject().put("why", "按停")) }   // 已經開口的那句早就記「唸了」，不會重記
        job = null
        runCatching { engine?.stop() }
        restoreNow()
    }

    /**
     * 唸一句。主執行緒呼叫（SayService 丟到主執行緒、按鈕本來就在主執行緒）。
     * src：誰叫的（say＝阿寶傳來的話、再聽、試聽、換聲音），wake：是不是要叫醒人的那種。兩個都只用來回報，不改唸法。
     */
    fun speak(applicationContext: android.content.Context, text: String, src: String = "按鈕", wake: Boolean = false) {
        val ctx = applicationContext.applicationContext ?: applicationContext
        val j = SpeakJob(ctx, "abao-say-" + seq.incrementAndGet(), src, wake, text.length)
        val clean = stripEmoji(text)
        if (clean.isBlank()) { report(j, "只給字", JSONObject().put("why", "只有表情符號")); return }   // 沒字可唸：上一句照舊，不動它
        job?.let { report(it, "被停", JSONObject().put("why", "下一句蓋掉")) }   // 上一句還沒開口就被這句蓋掉（開口過的不會重記）
        job = j
        // 上一句拉高的音量先還回去，再讀「原本的音量」。
        //   先讀再還的話：上一句還在唸時來了新的一句，會把拉高的音量當成原本的，唸完就一直停在高音量。
        restoreNow()
        val am = ctx.getSystemService(android.media.AudioManager::class.java)
        val stream = android.media.AudioManager.STREAM_ALARM   // 錶上最響的那條
        val prevVol = runCatching { am.getStreamVolume(stream) }.getOrDefault(-1)
        val maxVol = runCatching { am.getStreamMaxVolume(stream) }.getOrDefault(0)
        if (prevVol >= 0 && maxVol > 0) {
            runCatching { am.setStreamVolume(stream, (maxVol * VoicePrefs.get(ctx)).toInt().coerceIn(1, maxVol), 0) }
                .onFailure { Log.w(TAG, "調不了音量（勿擾？），照原音量唸", it) }
        }
        val restore: () -> Unit = { if (prevVol >= 0) runCatching { am.setStreamVolume(stream, prevVol, 0) } }
        pendingRestore = restore   // 唸完／出錯／被停／放棄都從這裡還原（restoreNow）
        // 開口前把音軌的實際狀態記下來，跟這句的回報一起寫（叫醒跟平常唸話走同一條音軌）。
        //   只是記錄，不改唸法；鈴聲模式不拿來判斷有沒有聲音（震動模式照樣唸得出來，見 TtsPolicy 的「已查證為誤判」）。
        j.ringer = runCatching { am.ringerMode }.getOrDefault(-1)
        j.muted = runCatching { am.isStreamMute(stream) }.getOrDefault(false)
        j.vol = runCatching { am.getStreamVolume(stream) }.getOrDefault(-1)
        j.max = maxVol
        val params = Bundle().apply {
            putFloat(TextToSpeech.Engine.KEY_PARAM_VOLUME, 1.0f)
            putInt(TextToSpeech.Engine.KEY_PARAM_STREAM, android.media.AudioManager.STREAM_ALARM)
        }
        if (suspect) {   // 上一句引擎收下了卻沒開口／報錯：這句先換新引擎（算這句唯一的那次重建）
            suspect = false; j.reinit = true
            Log.w(TAG, "上一句語音引擎沒開口或出錯，這句先重建引擎")
            reset()
        }
        if (engine == null) warmUp(ctx)
        // 為什麼不是「4 秒內沒暖好就放棄」：那樣引擎壞了也不會換，之後每句都沒聲音，要重開機才好。
        // 最多等 8 秒；4 秒還沒好、或引擎不收這句（斷線）→ 丟掉重建一次；還是不行就照實記「引擎沒起來」。見 TtsPolicy。
        val started = System.currentTimeMillis()
        lateinit var tick: Runnable
        tick = Runnable {
            if (job !== j) return@Runnable   // 按停了／下一句來了：那邊已經記過、音量也還了
            j.waitedMs = System.currentTimeMillis() - started
            val eng = engine
            var step = TtsPolicy.engineStep(eng != null && ready, j.waitedMs, j.reinit)
            var why = "${TtsPolicy.GIVE_UP_MS / 1000} 秒沒暖好"
            if (step == TtsPolicy.Step.SPEAK && eng != null) {
                val r = runCatching { eng.speak(clean, TextToSpeech.QUEUE_FLUSH, params, j.id) }.getOrDefault(TextToSpeech.ERROR)
                if (r == TextToSpeech.SUCCESS) {
                    main.postDelayed({ noStart(j) }, TtsPolicy.START_TIMEOUT_MS)   // 收下了；等它真的開口（onStart）才記「唸了」
                    return@Runnable
                }
                Log.w(TAG, "語音引擎不收這句（$r），多半是跟語音服務斷線了")
                why = "引擎不收（$r）"
                step = TtsPolicy.onSpeakError(j.reinit)
            }
            when (step) {
                TtsPolicy.Step.REINIT -> {
                    j.reinit = true
                    Log.w(TAG, "語音引擎 ${j.waitedMs} ms 還沒好（或不收），丟掉重建一次")
                    reset(); warmUp(ctx)
                    main.postDelayed(tick, TtsPolicy.TICK_MS)
                }
                TtsPolicy.Step.GIVE_UP -> giveUp(j, why)
                else -> main.postDelayed(tick, TtsPolicy.TICK_MS)
            }
        }
        tick.run()
    }
}
