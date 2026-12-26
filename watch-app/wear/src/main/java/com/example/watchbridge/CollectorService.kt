package com.example.watchbridge

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.os.BatteryManager
import android.os.Build
import android.os.IBinder
import android.util.Log
import androidx.health.services.client.HealthServices
import androidx.health.services.client.MeasureCallback
import androidx.health.services.client.data.Availability
import androidx.health.services.client.data.DataPointContainer
import androidx.health.services.client.data.DataType
import androidx.health.services.client.data.DataTypeAvailability
import androidx.health.services.client.data.DeltaDataType
import org.json.JSONObject
import java.io.File
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/**
 * 長駐收集服務。這支只保證一件事：**戴著就一直收，而且不會掉。**
 *
 * 為什麼非做不可：
 *     第一版把感測器掛在 Activity 上。手錶螢幕一暗，系統就把 Activity 凍結，
 *     **App 還活著（pidof 有值）但一筆資料都不送**。
 *     等於「戴著就會收」這件事根本是假的，只有盯著錶面時才在收。
 *
 * 為什麼要自己寫檔，不用 logcat：
 *     logcat 是除錯用的環形緩衝區，幾 MB 就滿，滿了從頭蓋掉；
 *     而手錶有好幾 GB 的空間，一天的資料才十幾 MB。**資料本來就不該放在除錯通道裡。**
 *     這一改的真正意義是：**連線不穩從「災難」變成「小麻煩」** —— 斷線只是晚一點搬回電腦，資料不會消失。
 *
 * 為什麼要記電量和充電狀態：
 *     光看「不在手上」會誤判。兩個訊號合起來才分得出：
 *         不在手上 ＋ 充電中   → 拿下來充電，正常
 *         不在手上 ＋ 沒在充電 → 脫了放在旁邊 ← 這個才要注意
 *
 * ⚠️ 急不急不在這裡判斷，判讀在電腦端（bridge/triage.py）。
 *    警報（AlarmOverlay）目前只有演練入口，沒有任何判斷會自動叫它。
 */
class CollectorService : Service() {

    private val measureClient by lazy { HealthServices.getClient(this).measureClient }
    private val samsung by lazy { SamsungSensors(this) }
    private val motion by lazy { MotionSampler(this, hz = 5) }
    private val env by lazy { EnvSampler(this) }   // 環境光＋氣壓

    private lateinit var out: File
    private var hrCount = 0

    // 心率降頻用的狀態。詳細理由寫在 onDataReceived 裡。
    private var lastHrBpm = 0
    private var lastHrAt = 0L
    private var lastHrCount = 0

    /**
     * 開機的那個瞬間（epoch 毫秒）。
     *
     * Health Services 的樣本帶的是「開機後經過多久」，要加上這個才變成真實時間。
     * 用 `elapsedRealtime()` 反推：現在的牆鐘時間 − 開機到現在的時間。
     *
     * ⚠ 算一次就好，**不要每次用都重算**：牆鐘會被網路校時、會被使用者改，
     * 每次重算的話，同一個樣本在不同時候會算出不同的時間。
     */
    private val bootMs =
        System.currentTimeMillis() - android.os.SystemClock.elapsedRealtime()
    /**
     * 錶在不在手上 —— **三態，不是布林**。
     *
     * ⚠ 第一版是 `private var onBody = true`，兩個問題：
     *
     *   一、**預設 true = 零證據就宣稱戴著。** 服務剛啟動、第一個
     *       availability 事件還沒到之前，它一律說「在手上」。
     *
     *   二、**`ACQUIRING`（還在找訊號）被算成在手上。**
     *       而實測三天，ACQUIRING 出現的次數比 AVAILABLE 還多。
     *
     * 為什麼這件事很嚴重：離腕放在充電座上的錶，動作量比睡著的人還靜
     * （實測 219 分鐘，95.9% 低於任何合理門檻）。
     * 所以**「在不在手上」是所有身體判斷的唯一前置閘門**，
     * 而那個閘門本來預設開著。
     *
     * 三態的意義：**「不知道」永遠不能當成「在手上」。**
     * 下游看到 unknown 一律回「說不準」，不是回「正常」。
     */
    private var onBody: String = ONBODY_UNKNOWN

    /** 最後一次收到 availability 的時刻。太久沒更新就退回「不知道」。 */
    private var onBodyAt = 0L

    /** 最後一次量到有效脈搏。**跟 availability 完全獨立的一條證據。** */
    private var lastPulseAt = 0L

    /**
     * 最後一次皮膚溫度，以及**溫差**（皮膚 − 錶身）。
     *
     * 第三條獨立證據。前兩條在下面那個洞裡（見 wearState）會互相矛盾，
     * 而**矛盾的時候需要的是第三票，不是把其中一票調大聲。**
     */
    private var lastTempAt = 0L
    private var lastTempDelta = 0.0
    /** 最近一次量到的數值，給 Diag status 用（NaN＝還沒有）。只回「幾秒前量過」不夠用，問的人要的是數值本身。 */
    private var lastSkinC = Double.NaN
    private var lastMotion = Double.NaN
    private var lastMotionAt = 0L

    /** 上次因為「脈搏回來了」踢三星感測器的時刻。用來限制踢的頻率。 */
    private var lastKickAt = 0L

    /** 上次主動去要一筆體溫的時刻。 */
    private var lastTempAskAt = 0L

    /**
     * 戴錶的人**自己說**脫錶的時刻（手腕上按「脫錶」那一顆）。
     *
     * **這是唯一一條不是感測器給的證據，而它比任何感測器都可靠。**
     * 感測器只能看到「有沒有脈搏」，看不到「正打算脫下來」。
     */
    @Volatile private var userOffAt = 0L
    private val offPrefs by lazy {
        getSharedPreferences("collector_off_wrist", Context.MODE_PRIVATE)
    }

    private fun persistUserOffAt(markedAt: Long) {
        userOffAt = markedAt
        if (!offPrefs.edit().putLong("user_off_at", markedAt).commit()) {
            Log.e(TAG, "脫錶標記未能持久化；本次服務仍保留記憶體標記")
        }
    }

    private fun expireUserOffAt(now: Long) {
        if (userOffAt > 0 && UserOffPolicy.restore(userOffAt, now) == 0L) {
            userOffAt = 0L
            offPrefs.edit().remove("user_off_at").apply()
            Log.i(TAG, "舊脫錶標記已過期；後續回到感測器證據，無證據就 unknown")
        }
    }

    /**
     * 最後一次還在充電的時刻。**用來把「剛下充電座」那段的溫度否決票關掉。**
     *
     * 充電會把錶身加熱，拿下來戴上之後，溫差是強烈負值卻其實戴著 ——
     * 而「剛充完電就戴上」正是每天最常做的動作。見 AFTER_CHARGE_BLIND_MS。
     */
    private var lastChargingAt = 0L

    /**
     * 佩戴狀態 —— **把幾條互相獨立的證據合起來看**，不是單一感測器的回報。
     *
     * ## 為什麼要融合
     *
     * 「裝置怎麼說」跟「到底有沒有戴」是兩個變數，混成一個就會往兩邊錯：
     *
     *   預設 true                    → 零證據就宣稱戴著
     *   availability 過期就 unknown  → 實測一天有 83.8% 變成「不知道」，判斷層等於沒有
     *   用脈搏**覆蓋** availability  → 兩個變數又被混成一個，事後分不出是誰說的
     *
     * availability 沒有新消息，可能只是狀態一直沒變。它過期的時候要改問別的證據，不是直接判成不知道。
     * 所以三條證據各自獨立記錄，融合在這裡發生，而且**結論帶來源**：
     *
     * | 回傳 | 意思 | 什麼時候 |
     * |---|---|---|
     * | `on` | 裝置**主動說**在手上 | availability = AVAILABLE 且沒過期 |
     * | `off` | 裝置**主動說**不在手上 | availability = OFF_BODY 且沒過期（例外見下面） |
     * | `inferred_on` | 裝置沒在講話，**但脈搏還在** | availability 過期／不確定，但近期有有效心跳 |
     * | `unknown` | 既沒人講話，也沒有生命跡象 | 兩邊都沒有 |
     *
     * ⚠️ **`inferred_on` 比 `on` 弱，下游要分得出來。**
     *    它的意思是「這支錶在某個活人身上」，不保證是**誰**、也不保證貼合良好。
     *    但它遠比 `unknown` 強 —— 脈搏是物理事實，不是推論。
     */
    private fun wearState(charging: Boolean): String {
        val now = System.currentTimeMillis()
        expireUserOffAt(now)
        val availFresh = onBodyAt > 0 && now - onBodyAt <= ONBODY_STALE_MS
        val pulseFresh = lastPulseAt > 0 && now - lastPulseAt <= PULSE_FRESH_MS

        // ★ 人親口說脫錶，而且之後沒有新的脈搏 → 就是沒戴。**最高優先。**
        //   （比 charging 還前面嗎？不 —— 充電是物理事實，兩者不會衝突；
        //     放在 charging 後面只是因為充電那條更便宜。）
        // 只用十二小時過期，不因單一脈搏永久清掉標記：離腕 PPG 可能是假訊號。
        val userSaysOff = UserOffPolicy.isExplicitlyOff(userOffAt, lastPulseAt, now)
        if (charging) lastChargingAt = now
        // 剛下充電座那段，錶身還是熱的 → 溫度的否決票不算數。
        val tempPoisoned = lastChargingAt > 0 && now - lastChargingAt <= AFTER_CHARGE_BLIND_MS

        return when {
            // ⚠ **在充電座上就是沒戴，這件事不需要推論。**
            //
            //   實測某一整天：272 筆 unknown 裡有 237 筆（87%）是
            //   **錶充飽了還躺在充電座上** —— availability 早就過期、脈搏當然也沒有，
            //   於是融合出來的結論是「不知道有沒有戴」。
            //
            //   但充電這件事是**電路上的物理事實**，比任何感測器都硬：
            //   一支接著充電線的錶不可能在手腕上。
            //   放這一條之後，那天的盲區從 19.5% 掉到 2.5%。
            //
            //   為什麼這很重要：要評「這套系統到底看不看得見」時，看的就是盲區有多少，
            //   而 19.5% 那個數字**幾乎全部是這一個可以直接消掉的原因**。
            //   不分開的話，會拿一個錯的數字去下結論。
            charging -> ONBODY_OFF
            userSaysOff -> ONBODY_OFF        // ★ 人講的話，不用再猜

            // ⚠⚠ 這裡不能只寫一行 `availFresh && onBody == OFF -> OFF`，
            //    那一行會讓手錶在人**戴回去之後，最多聾一個小時**。
            //
            //    洞是這樣看到的：錶脫下來放桌上，幾分鐘後戴回去，
            //    心率很快就恢復了（status=1，貨真價實的脈搏），
            //    **但 on_body 過了八分鐘還在說「沒戴」。**
            //
            //    去翻 availability 的事件史才看懂：
            //      UNAVAILABLE_DEVICE_OFF_BODY   ← 脫下來，正確
            //      ACQUIRING                     ← 戴回去，它只說「我在讀」
            //      （然後就沒有了 —— **AVAILABLE 一直沒來**）
            //
            //    整天 34 個 availability 事件裡，AVAILABLE 只出現 4 次，
            //    而且每一次前面都是 UNAVAILABLE→ACQUIRING→AVAILABLE 這個**重啟**的形狀。
            //    **AVAILABLE 是「感測器重新掛好了」的意思，不是「戴上了」的意思。**
            //
            //    後果有多嚴重：ONBODY_STALE_MS 是一小時，所以在那一小時裡
            //    **所有以 on_body 當閘門的判斷全部關著** —— 警報不會響、
            //    戴著的時間少算、triage 一律回「說不準」。
            //    人戴著錶、心跳正常在跳，而系統認為手腕上沒有人。
            //
            //    為什麼不能只用「脈搏回來了」就翻案：拿九天的紀錄重放過，
            //    那樣會翻掉四萬多筆，其中 **5.2% 被溫度打臉**（錶壓在東西上
            //    也會吐出漂亮的假脈搏，status 一樣是 1）。
            //    所以要第三票。
            availFresh && onBody == ONBODY_OFF -> {
                val offAge = now - onBodyAt
                // **這一拍脈搏是不是在它說「我離開了」之後才出現的。**
                // 不用門檻，用因果順序 —— 桌上的錶不會生出新的有效脈搏。
                val pulseAfterOff = lastPulseAt > onBodyAt
                val tempFresh = lastTempAt > 0 && now - lastTempAt <= TEMP_FRESH_MS
                // ⚠ **溫度是「否決票」，不是「必要票」。**
                //
                //   第一版要求溫差 > +0.15 才肯翻案，裝上去當天就看到它失效：
                //   錶戴上三分鐘就有心率了（status=1，真的），
                //   **但溫度還停在戴上之前的那一批，差一點點過不了門檻。**
                //   系統整整十分鐘說沒戴，直到 AVAILABLE 自己補發。
                //
                //   查了才知道根本原因：**皮膚溫度本來就很稀疏。**
                //   九天的紀錄，戴著時的批次空檔中位數是 **485~3127 秒（8~52 分鐘）**，
                //   90 百分位大多是一小時。要求「10 分鐘內的新鮮溫度」等於
                //   **大部分時候根本沒有票可以投** —— 重放九天，65.7% 的情況溫度是空的。
                //
                //   那要不要乾脆讓脈搏自己說了算？先去問資料會不會出事：
                //   九天裡「on_body=off 但有看似有效的心率」有五萬多筆，
                //   **沒有一筆到 120**（拿來當警報門檻的那條線）。
                //   所以誤判成 inferred_on 不會製造假警報，最多讓戴錶時數多算一點。
                //
                //   而反過來的錯 —— 戴著卻被判成沒戴 —— **會讓警報整段關掉**。
                //   兩種錯的代價差太多了，所以：
                //
                //       溫度說「明顯沒戴」→ 否決，維持 off
                //       溫度沒話說         → 相信脈搏
                //
                //   ⚠ 這裡**故意**保留「錶壓在東西上吐假脈搏」那型的風險：
                //     代價已經量過了，那種假脈搏碰不到警報。
                //     如果哪天看到 off-body 的假脈搏破 120，這一條要立刻重新檢討。
                when {
                    // 剛講的話要信。裝置說「我離開手腕了」的那一刻，它是對的。
                    offAge <= ONBODY_OFF_TRUST_MS -> ONBODY_OFF
                    // 溫度否決票：溫差明顯是負的，那就真的不在手上。
                    // ⚠ 但剛下充電座那 15 分鐘不算 —— 那時候錶身是熱的，
                    //   溫差會強烈負值**卻其實戴著**（見 AFTER_CHARGE_BLIND_MS）。
                    pulseAfterOff && tempFresh && !tempPoisoned &&
                        lastTempDelta < DELTA_OFF -> ONBODY_OFF
                    // 有新脈搏、溫度沒有反對 → 當成戴著（inferred_on 本來就比 on 弱）
                    pulseAfterOff -> ONBODY_INFERRED_ON
                    else -> ONBODY_OFF
                }
            }
            availFresh && onBody == ONBODY_ON -> ONBODY_ON
            pulseFresh -> ONBODY_INFERRED_ON                    // 沒人講話但脈搏在
            else -> ONBODY_UNKNOWN
        }
    }

    /**
     * 這個結論怎麼來的。**分析時要能分辨「不知道」的三種原因** ——
     * 「從來沒知道過」跟「知道過但過期了」的資訊量差很多。
     */
    private fun wearWhy(charging: Boolean): String {
        val now = System.currentTimeMillis()
        val availAge = if (onBodyAt > 0) (now - onBodyAt) / 1000 else -1
        val pulseAge = if (lastPulseAt > 0) (now - lastPulseAt) / 1000 else -1
        val userOff = if (userOffAt > 0) (now - userOffAt) / 1000 else -1
        return "avail=$onBody(${availAge}s) pulse=${pulseAge}s chg=$charging 人說脫錶=${userOff}s"
    }

    private val iso = SimpleDateFormat("yyyy-MM-dd'T'HH:mm:ss.SSS", Locale.US)
    private val day = SimpleDateFormat("yyyy-MM-dd", Locale.US)

    /**
     * 感測器看門狗 —— **三星的心率停了，要有人去踢它。**
     *
     * ## 為什麼不能掛在狀態轉換上（第一版當場撞到的死結）
     *
     * 第一版把那一腳寫在「收到脈搏而系統還說沒戴」的地方，看起來很合理。
     * 裝到錶上之後才發現它**永遠不會執行**：
     *
     * ```
     * 三星判定沒戴 → 停送心率 → 收不到脈搏 → 踢不出去 → 三星永遠不知道要恢復
     *      ↑                                                    │
     *      └────────────────────────────────────────────────────┘
     * ```
     *
     * **觸發條件裡不能包含「那個壞掉的東西本身」**：檢查的工具，不能依賴被檢查的對象。
     *
     * 所以改成掛在**動作窗口**上 —— 不管判斷成有戴還是沒戴，加速度計每分鐘都會進來一次，
     * 它是這支程式裡最接近「心跳訊號」的東西。
     * （加速度計一樣是三星 SDK 給的，SDK 整條停掉時這裡也會停。那種由 sdkGuardTick 的獨立計時器管。）
     *
     * ## 踢的節奏
     *
     * | 情況 | 多久踢一次 | 為什麼 |
     * |---|---|---|
     * | 充電中 | 不踢 | 在充電座上沒有脈搏是正常的，不是故障 |
     * | 裝置明確說沒戴 | 20 分鐘 | 多半真的放在桌上，慢慢確認就好 |
     * | 其他（含 ACQUIRING／unknown）| 15 分鐘 | **這才是危險區** —— 可能戴著而我們瞎著（為什麼不更密，見 SENSOR_DEAD_MS） |
     */
    private fun sensorWatchdog() {
        val now = System.currentTimeMillis()
        samsung.sweepTempNow(now)          // 逾時保險：卡住的隨選請求要收掉
        if (hardPending) return            // 徹底重連斷開的那幾秒，不要去踢一個正在重連的東西
        val (_, charging) = battery()
        if (charging) { acqStreak = 0; motionPeak = 0.0; return }   // 充電中不算「卡在 ACQUIRING」，重新數

        // ── 溫度太舊就主動去要一筆 ──────────────
        //
        //   佩戴判斷需要溫度當否決票，但連續型那條是**一批一批**送的，
        //   實測空檔中位數 8~52 分鐘 —— 決策要用的時候常常沒有。
        //   錶支援 SKIN_TEMPERATURE_ON_DEMAND 的話，就不要等，直接去要。
        //
        //   ⚠ 只在「有脈搏、代表可能戴著」的時候要 ——
        //     錶放在抽屜裡的時候去量體溫，只是白白耗電。
        val tempAge = if (lastTempAt > 0) now - lastTempAt else Long.MAX_VALUE
        val pulseAlive = lastPulseAt > 0 && now - lastPulseAt <= PULSE_FRESH_MS
        if (pulseAlive && tempAge > TEMP_ASK_AFTER_MS &&
            now - lastTempAskAt > TEMP_ASK_COOLDOWN_MS
        ) {
            lastTempAskAt = now
            val sent = samsung.requestTempNow()
            val ageTxt = if (lastTempAt == 0L) "從來沒有過" else "${tempAge / 60000} 分鐘沒更新"
            Log.i(TAG, "溫度$ageTxt —— 主動要一筆（送出=$sent）")
        }
        val pulseAge = if (lastPulseAt > 0) now - lastPulseAt else Long.MAX_VALUE
        val confidentlyOff = onBody == ONBODY_OFF && now - onBodyAt <= ONBODY_STALE_MS
        // 系統心率斷 10 分鐘 → 自己從綠光 PPG 算（現在預設關，見 PpgHrPolicy）。
        // 這一分鐘剛開 PPG 就不要同時踢三星（restartTrackers）—— 第一次實測兩件事撞在同一毫秒，量出來的品質很差。
        if (ppgFallback(now, pulseAge, confidentlyOff)) return
        if (pulseAge <= SENSOR_DEAD_MS) return
        val cooldown = if (confidentlyOff) KICK_COOLDOWN_OFF_MS else KICK_COOLDOWN_MS
        if (now - lastKickAt < cooldown) return
        lastKickAt = now

        // ── 脫錶不重掛、連 4 踢都卡著就徹底重連（判斷全在 HrRefreshPolicy，純函式有測試）──
        //   「脫錶中重掛會卡死」是推測、沒有證實 → 兩件事各記各的事件，才分得出誰有用。
        //   **先**算別的感測器（皮膚溫度＋溫差＋動作，不靠心率）說不說戴著；它說戴著就不算脫錶 ——
        //   Health Services 卡死時會自己冒假的 OFF_BODY、佩戴融合判斷的 off 也會多停最多一小時，那兩個都是壞掉的那條說的話（見 isOffBody）。
        val motionAge = if (lastMotionAt > 0) now - lastMotionAt else Long.MAX_VALUE
        val worn = HrRefreshPolicy.wornByOtherSensors(
            lastSkinC, if (lastTempAt > 0) lastTempDelta else Double.NaN, tempAge, motionAge, motionPeak)
        val wearOff = wearState(false) == ONBODY_OFF          // 走到這裡一定沒在充電
        val availAge = if (lastAvailAt > 0) now - lastAvailAt else Long.MAX_VALUE
        val offBody = HrRefreshPolicy.isOffBody(lastAvailRaw, availAge, wearOff, worn)
        acqStreak = HrRefreshPolicy.nextAcqStreak(acqStreak, lastAvailRaw, false, offBody, false, worn)
        val sinceHard = if (lastHardAt > 0) now - lastHardAt else Long.MAX_VALUE
        when (HrRefreshPolicy.decideHard(acqStreak, worn, offBody, false, sinceHard, hardTriesEpisode, hardGaveUpLogged)) {
            HrRefreshPolicy.HardAct.RECONNECT -> { startHardReconnect(pulseAge, "watchdog"); return }   // 這一踢由徹底重連取代
            HrRefreshPolicy.HardAct.GIVE_UP -> {
                hardGaveUpLogged = true
                Log.w(TAG, "❤ 徹底重連試了 $hardTriesEpisode 次心率都沒回來 —— 不再自動試。等人：在錶上點開 App／強制停止再點開，或重開錶")
                write("hr_hard_reconnect") { put("phase", "gave_up"); put("tries", hardTriesEpisode); put("acq_kicks", acqStreak) }
            }
            HrRefreshPolicy.HardAct.NONE -> Unit
        }
        if (acqStreak == 0) motionPeak = 0.0                 // 不是「卡著」的這一段 → 動作最大值重新算
        val (logSkip, skipLogged) = HrRefreshPolicy.offBodySkipLog(offBody, offBodySkipLogged)
        offBodySkipLogged = skipLogged
        if (logSkip) {
            Log.i(TAG, "看門狗：脫錶中（avail=$lastAvailRaw，佩戴判斷 off=$wearOff，皮溫與動作也沒說戴著）—— 不重掛 Health Services 心率（這段只記這一筆）")
            write("hr_rereg_skip_offbody") {
                put("avail_raw", lastAvailRaw); put("wear_off", wearOff); put("worn", worn)
                put("avail_age_s", if (availAge == Long.MAX_VALUE) -1 else availAge / 1000)
                put("pulse_age_s", if (pulseAge == Long.MAX_VALUE) -1 else pulseAge / 1000)
            }
        }

        val ageTxt = if (pulseAge == Long.MAX_VALUE) "從來沒有過" else "${pulseAge / 1000}秒"
        Log.i(TAG, "看門狗：心率斷了 $ageTxt（avail=$onBody）—— 踢三星感測器")
        write("sensor_kick") {
            put("pulse_age_s", if (pulseAge == Long.MAX_VALUE) -1 else pulseAge / 1000)
            put("avail", onBody)
            put("avail_raw", lastAvailRaw); put("acq_kicks", acqStreak)   // 電腦看得到「連第幾踢還卡著」
            put("worn", worn); put("off_body", offBody)                   // 脫錶判斷的兩個輸入，事後才對得起來
        }
        // ⚠ 三星這條脫錶時照踢：戴回去時 Health Services 常只發 ACQUIRING 不發 AVAILABLE，
        //   onBody 會停在 off 最多一小時，三星的皮膚溫度／心跳間隔要靠這一腳才回得來。
        runCatching { samsung.restartTrackers() }
            .onFailure { Log.e(TAG, "踢失敗：$it") }
        refreshHr("watchdog", offBody)   // Health Services 那條也要重掛，不只三星；脫錶時不掛
    }

    // ── 心率卡著的「徹底重連」（同一個行程裡，不殺行程）────────────
    //   比 restart_collector 徹底：Health Services 拆掉後**空一段**才掛回去，三星整條 disconnectService 再重新 connect。
    //   ⚠ 最壞不只是「沒幫上忙、其他資料斷幾秒」：
    //     三星斷開後要是連不回來，皮膚溫度／心跳間隔／動作整段停；看門狗、AdbKeeper（自動開回無線偵錯）、走路判斷、每週體重提醒
    //     都掛在三星的動作窗口上（onRecord 的 motion），會一起停。sdkGuardTick 補連最多 2 次，放棄後不再自動做任何事
    //     （資料流停擺的保護也先停）。救回來的路：電腦經藍牙下 restart_collector（資料流停了會改成 rebind）、adb_on 開回無線偵錯；
    //     或在錶上點開 App／重開錶。電腦端目前沒有程式讀 hr_hard_reconnect／sdk_status —— 第一次在資料裡看到它，要人去看。
    //   這條路平常不會跑到 → 裝好後先在人醒著時用 adb 演練一次（ACTION_HR_HARD_DRILL，見 recControl）。
    //   全程只寫資料（hr_hard_reconnect），不出聲、不震、不發通知。
    //   by：watchdog（看門狗自動）／drill（adb 演練）。
    private fun startHardReconnect(pulseAge: Long, by: String) {
        val now = System.currentTimeMillis()
        hardPending = true; hardAwaitHr = true
        lastHardAt = now; hardTriesEpisode++; hardTotal++
        lastReregAt = now
        val kicks = acqStreak
        val peak = motionPeak
        acqStreak = 0; motionPeak = 0.0
        Log.w(TAG, "❤ 徹底重連（$by）：心率連 $kicks 踢都卡著、皮膚溫度與動作說戴著（演練不看這些）—— 這段第 $hardTriesEpisode 次")
        write("hr_hard_reconnect") {
            put("phase", "start"); put("by", by); put("n", hardTriesEpisode); put("acq_kicks", kicks)
            put("pulse_age_s", if (pulseAge == Long.MAX_VALUE) -1 else pulseAge / 1000)
            put("skin_c", if (lastSkinC.isNaN()) JSONObject.NULL else Math.round(lastSkinC * 100) / 100.0)
            put("delta_c", Math.round(lastTempDelta * 100) / 100.0)
            put("motion_peak", Math.round(peak * 10) / 10.0)
        }
        // 這裡是在三星自己的資料回呼裡（動作窗口 → 看門狗）：不要在回呼裡拆三星，丟到主執行緒做。
        sdkGuard.post(hardStep1)
    }

    private val hardStep1 = Runnable {
        // 斷開那幾秒不讓 CPU 睡（逾時自動放）：計時器是 uptime，CPU 睡著的話「等 5 秒」會變成不知道多久
        runCatching {
            hardWake = getSystemService(android.os.PowerManager::class.java)
                .newWakeLock(android.os.PowerManager.PARTIAL_WAKE_LOCK, "watchbridge:hrhard")
                .apply { acquire(HrRefreshPolicy.HARD_PAUSE_MS + 15_000L) }
        }
        // ① Health Services：整個拆掉（一般重掛是拆了馬上掛回去，這裡要空一段）
        runCatching { measureClient.unregisterMeasureCallbackAsync(DataType.HEART_RATE_BPM, callback) }
            .onFailure { Log.e(TAG, "徹底重連：拆 Health Services 失敗", it) }
        // ② 三星：解掉全部 tracker＋disconnectService（stop 不清 sink，等一下 rebind 用同一個 sink 重新 start）
        runCatching { samsung.stop() }.onFailure { Log.e(TAG, "徹底重連：斷三星失敗", it) }
        // ③ 等幾秒再連
        sdkGuard.postDelayed(hardStep2, HrRefreshPolicy.HARD_PAUSE_MS)
    }

    private val hardStep2 = Runnable {
        val hs = runCatching { measureClient.registerMeasureCallback(DataType.HEART_RATE_BPM, callback); "registered" }
            .getOrElse { "failed: ${it.toString().take(120)}" }
        val sdk = runCatching { samsung.rebind() }.getOrElse { "rebind_failed: ${it.toString().take(120)}" }
        val now = System.currentTimeMillis()
        hardReconnectAt = now; hardSdkRetries = 0; hardSdkRetryAt = 0L
        lastReregAt = now; lastKickAt = now     // 剛連上，看門狗下一腳至少再等一個冷卻
        hardPending = false
        releaseHardWake()
        Log.i(TAG, "❤ 徹底重連：重新連上（Health Services=$hs，三星=$sdk）")
        write("hr_hard_reconnect") { put("phase", "reconnect"); put("n", hardTriesEpisode); put("hs", hs); put("sdk", sdk) }
    }

    private fun releaseHardWake() {
        runCatching { hardWake?.takeIf { it.isHeld }?.release() }
        hardWake = null
    }

    // ── PPG 備援心率（系統的心率那層壞了，但原始綠光 ppg_multi_25hz 還活著的時候用；現在預設關，見 PpgHrPolicy）──
    //   觸發與節奏在 PpgHrPolicy（純函式有測試）：系統心率斷 ≥10 分鐘、不在充電、沒有明確脫錶 → 每 10 分鐘量 30 秒。
    //   算法在 PpgHr。算出來寫 type=hr＋src="ppg"（下游照讀 bpm；要分來源看 src），沒算出來寫 ppg_try 說原因。
    //   ⚠ 刻意**不**更新 lastPulseAt：那個代表「系統心率活著」，更新了備援就會自己停掉、看門狗也不再踢系統那條。
    private var lastPpgTryAt = 0L
    private var lastPpgAt = 0L
    private var lastPpgBpm = 0
    private var lastPpgQ = 0.0
    private var ppgTries = 0
    private var ppgOks = 0
    private var lastPpgResult = ""
    private var ppgWake: android.os.PowerManager.WakeLock? = null

    /** 回 true＝這一分鐘開始量了（呼叫端這分鐘就別再踢三星）。 */
    private fun ppgFallback(now: Long, pulseAge: Long, confidentlyOff: Boolean): Boolean {
        val since = if (lastPpgTryAt > 0) now - lastPpgTryAt else Long.MAX_VALUE
        if (!PpgHrPolicy.shouldTry(pulseAge, since, false, confidentlyOff, samsung.ppgSupported)) return false
        lastPpgTryAt = now
        return startPpg("fallback")
    }

    /**
     * 真正開始量（備援和 adb 手動共用）。why＝fallback／adb。
     * 手動那條（am broadcast -a com.example.watchbridge.PPG_NOW）不管系統心率活不活都量 ——
     * 心率活著的時候反而最好用：同一支錶、同一段時間的系統 bpm 就是標準答案（存成 ref_hr）。
     */
    private fun startPpg(why: String): Boolean {
        ppgMotionAtStart = lastMotion
        ppgWhy = why
        synchronized(ppgRef) { ppgRef.clear() }
        ppgTries++
        // 量的那 30 秒不讓 CPU 睡（逾時自動放，最多 WINDOW_S+15 秒）；量完就放
        runCatching {
            ppgWake = getSystemService(android.os.PowerManager::class.java)
                .newWakeLock(android.os.PowerManager.PARTIAL_WAKE_LOCK, "watchbridge:ppghr")
                .apply { acquire((PpgHrPolicy.WINDOW_S + 15) * 1000L) }
        }
        val r = samsung.startPpgWindow(PpgHrPolicy.WINDOW_S) { ts, vs, bad -> ppgActive = false; onPpgWindow(ts, vs, bad) }
        lastPpgResult = r
        if (r != "started") {
            releasePpgWake()
            write("ppg_try") { put("ok", false); put("why", r); put("trigger", why) }
            return false
        }
        ppgActive = true
        return true
    }

    private var ppgMotionAtStart = Double.NaN
    private var ppgWhy = ""
    @Volatile private var ppgActive = false
    /** PPG 量的那 30 秒裡，Health Services 每一筆系統心率（標準答案） */
    private val ppgRef = ArrayList<Int>()

    /** 原始波形留在錶上 files/ppg_raw/（ASCII 路徑，adb run-as 拉得回來），只留最新 60 個，拿來離線調算法。 */
    private fun savePpgRaw(ts: LongArray, vs: DoubleArray, e: PpgHr.Est?) {
        runCatching {
            if (ts.isEmpty()) return
            val dir = File(filesDir, "ppg_raw").apply { mkdirs() }
            val name = java.text.SimpleDateFormat("yyyyMMdd_HHmmss", java.util.Locale.US).format(java.util.Date(ts.first())) +
                "_q" + (if (e != null) Math.round(e.quality * 100) else 0) + ".json"
            val o = JSONObject().put("t0", ts.first())
                .put("dt", org.json.JSONArray().apply { ts.forEach { put(it - ts.first()) } })
                .put("v", org.json.JSONArray().apply { vs.forEach { put(it.toLong()) } })
                .put("q", e?.quality ?: JSONObject.NULL).put("bpm_guess", e?.bpm ?: JSONObject.NULL)
                .put("motion", if (ppgMotionAtStart.isNaN()) JSONObject.NULL else ppgMotionAtStart)
                .put("trigger", ppgWhy)
                .put("ref_hr", org.json.JSONArray().apply { synchronized(ppgRef) { ppgRef.forEach { put(it) } } })
            File(dir, name).writeText(o.toString())
            dir.listFiles()?.sortedByDescending { it.name }?.drop(60)?.forEach { it.delete() }
        }.onFailure { Log.w(TAG, "PPG 原始波形存不了：$it") }
    }

    private fun releasePpgWake() {
        runCatching { ppgWake?.takeIf { it.isHeld }?.release() }
        ppgWake = null
    }

    private fun onPpgWindow(ts: LongArray, vs: DoubleArray, bad: Int) {
        releasePpgWake()
        val e = runCatching { PpgHr.estimate(ts, vs) }.getOrNull()
        savePpgRaw(ts, vs, e)
        if (e != null && e.ok) {
            val bpm = Math.round(e.bpm).toInt()
            ppgOks++; lastPpgAt = System.currentTimeMillis(); lastPpgBpm = bpm; lastPpgQ = e.quality
            lastPpgResult = "ok"
            Log.i(TAG, "🫀 PPG 備援心率 $bpm bpm（q=${"%.2f".format(e.quality)}，${ts.size} 筆）")
            // adb 手動量的是測試，寫 ppg_test，不混進真正的 hr（下游不一定看 src）
            write(if (ppgWhy == "adb") "ppg_test" else "hr") {
                put("bpm", bpm)
                put("src", "ppg")
                synchronized(ppgRef) { if (ppgRef.isNotEmpty()) put("ref_hr_median", ppgRef.sorted()[ppgRef.size / 2]) }
                put("q", Math.round(e.quality * 100) / 100.0)
                put("sensor_t", ts.last())
                put("win_s", Math.round(e.seconds * 10) / 10.0)
                put("n", ts.size)
                if (bad > 0) put("bad_status", bad)
            }
        } else {
            lastPpgResult = if (e == null) "too_few_samples" else "low_quality"
            Log.i(TAG, "🫀 PPG 備援沒算出來：$lastPpgResult（${ts.size} 筆，q=${e?.quality}）")
            write("ppg_try") {
                put("ok", false); put("why", lastPpgResult); put("n", ts.size)
                if (!ppgMotionAtStart.isNaN()) put("motion", ppgMotionAtStart)   // 低品質是不是因為在動
                if (e != null) { put("q", Math.round(e.quality * 100) / 100.0); put("bpm_guess", Math.round(e.bpm)) }
                if (bad > 0) put("bad_status", bad)
            }
        }
    }

    // ── 心率重掛＋權限檢查（判斷在 HrRefreshPolicy，純函式有測試）─────────
    private var lastReregAt = 0L
    private var permReported: List<String>? = null
    private var permReportAt = 0L

    // ── 脫錶不重掛＋卡在 ACQUIRING 就徹底重連（判斷在 HrRefreshPolicy，純函式有測試）──
    /** Health Services 最後一句 availability 的短代號（HrRefreshPolicy.AVAIL_*）；"" ＝這個行程還沒聽過。 */
    @Volatile private var lastAvailRaw = ""
    /** 那一句是什麼時候說的（OFF_BODY 滿一小時就不算數，見 HrRefreshPolicy.isOffBody）。 */
    @Volatile private var lastAvailAt = 0L
    /** 看門狗連第幾踢時還卡著（ACQUIRING，或戴著時的 OFF_BODY；心率回來、脫錶、充電都歸零）。 */
    private var acqStreak = 0
    /** 這一段（上次歸零以來）每分鐘動作量的最大值：放桌上的錶每分鐘都一樣小，戴著睡也會翻身。 */
    private var motionPeak = 0.0
    /** 這一段脫錶已經記過 hr_rereg_skip_offbody 了（同一段只記第一筆）。 */
    private var offBodySkipLogged = false
    private var lastHardAt = 0L
    /** 這一段「心率一直沒回來」做過幾次徹底重連（心率回來才歸零；上限 HrRefreshPolicy.HARD_MAX_PER_EPISODE）。 */
    private var hardTriesEpisode = 0
    private var hardGaveUpLogged = false
    private var hardTotal = 0
    @Volatile private var hardPending = false
    @Volatile private var hardAwaitHr = false
    /** 徹底重連第二步（重新連上）的時刻；> 0 時 sdkGuardTick 在看三星有沒有回來。 */
    private var hardReconnectAt = 0L
    private var hardSdkRetries = 0
    private var hardSdkRetryAt = 0L
    /**
     * 徹底重連後三星補連放棄了。動作一回來就清掉。
     * 放棄期間：資料流停擺的保護不踢（不然每 5 分鐘無上限）、遠端 restart_collector 改成 rebind。
     */
    @Volatile private var hardSdkGaveUp = false
    private var hardWake: android.os.PowerManager.WakeLock? = null

    /** 查心率要的四個權限；缺的清單變了、或還缺而且滿一小時，就寫一筆 perm_missing（ok=true 代表補回來了）。 */
    fun checkPerms(): List<String> {
        val granted = HrRefreshPolicy.NEEDED.associateWith {
            checkSelfPermission(it) == android.content.pm.PackageManager.PERMISSION_GRANTED
        }
        val miss = HrRefreshPolicy.missing(granted)
        val now = System.currentTimeMillis()
        if (HrRefreshPolicy.shouldReportPerms(miss, permReported, permReportAt, now)) {
            permReportAt = now
            write("perm_missing") { put("missing", org.json.JSONArray(miss)); put("ok", miss.isEmpty()) }
            Log.w(TAG, "心率權限：" + if (miss.isEmpty()) "都補回來了" else "缺 $miss")
        }
        permReported = miss
        return miss
    }

    /**
     * 把 Health Services 的 HEART_RATE_BPM 掛號拆掉重掛（只在 onCreate 掛一次的話，權限／三星設定變了也接不回來）。
     * why：remote＝電腦下 restart_collector；open＝有人打開 App；watchdog＝看門狗；stall＝三星資料流停擺。要不要掛看 HrRefreshPolicy。
     * offBody：只有看門狗會帶；脫錶時看門狗不重掛（跳過的紀錄由 sensorWatchdog 記 hr_rereg_skip_offbody）。
     */
    fun refreshHr(why: String, offBody: Boolean = false): String {
        if (hardPending) return "hard_reconnect_in_progress"   // 徹底重連空檔中，別插一腳（會變成重複掛號）
        val now = System.currentTimeMillis()
        val hrAge = if (lastHrAt > 0) now - lastHrAt else Long.MAX_VALUE
        val since = if (lastReregAt > 0) now - lastReregAt else Long.MAX_VALUE
        val miss = checkPerms()
        if (!HrRefreshPolicy.shouldReregister(why, hrAge, since, offBody)) {
            return if (why == "watchdog" && offBody) "hr_skip_offbody" else "hr_fresh_or_too_soon"
        }
        lastReregAt = now
        write("hr_rereg") {
            put("why", why); put("hr_age_s", if (hrAge == Long.MAX_VALUE) -1 else hrAge / 1000)
            put("missing", org.json.JSONArray(miss))
        }
        Log.i(TAG, "重掛 Health Services 心率（$why）")
        return runCatching {
            val f = measureClient.unregisterMeasureCallbackAsync(DataType.HEART_RATE_BPM, callback)
            f.addListener({
                runCatching { measureClient.registerMeasureCallback(DataType.HEART_RATE_BPM, callback) }
                    .onFailure { Log.e(TAG, "重掛心率失敗", it); write("hr_rereg") { put("why", why); put("error", it.toString().take(120)) } }
            }, mainExecutor)
            "hr_reregistered"
        }.getOrElse { "hr_rereg_failed: $it" }
    }

    // ── 遠端診斷（Diag.kt 呼叫）──────────────────────
    /** 佩戴融合判斷＋心率新鮮度，給電腦經手機問。只讀。 */
    fun diagSnapshot(): JSONObject {
        val now = System.currentTimeMillis()
        val (pct, charging) = battery()
        fun age(t: Long) = if (t > 0) (now - t) / 1000 else -1
        return JSONObject()
            .put("wear", wearState(charging)).put("wear_why", wearWhy(charging))
            .put("battery", pct).put("charging", charging)
            .put("hr_bpm", lastHrBpm).put("hr_age_s", age(lastHrAt))
            .put("pulse_age_s", age(lastPulseAt)).put("temp_age_s", age(lastTempAt))
            .put("last_kick_age_s", age(lastKickAt)).put("hr_count", hrCount)
            // 數值本身（JSONObject.put 遇 NaN 會丟例外 → 沒有就放 null）
            .put("skin_c", if (lastSkinC.isNaN()) JSONObject.NULL else Math.round(lastSkinC * 100) / 100.0)
            .put("skin_age_s", age(lastTempAt))
            .put("motion", if (lastMotion.isNaN()) JSONObject.NULL else lastMotion)
            .put("motion_age_s", age(lastMotionAt))
            // 三星 SDK 連線與停擺重掛、PPG 備援有沒有開
            .put("sdk_connected", samsung.connected).put("sdk_rebinds", sdkRebinds)
            .put("stall_kicks", stallKicks).put("ppg_enabled", PpgHrPolicy.ENABLED)
            // 計步器＋忘了帶手機
            .put("step_total", stepTotal).put("step_age_s", age(stepAt))
            .put("step_perm", stepPermitted()).put("step_registered", stepRegistered).put("step_stalls", stepStalls)
            .put("walk_streak", walkStreak)
            .put("phone_nearby", phoneNearby ?: JSONObject.NULL)
            .put("phone_away_s", if (phoneAwaySince > 0) (now - phoneAwaySince) / 1000 else 0)
            .put("phone_alerts", phoneAlerts)
            // Wi-Fi 卡住
            .put("wifi_seen_age_s", age(wifiSeenAt)).put("wifi_cycles", wifiCycles)
            .put("wifi_notified", wifiNotified).put("wifi_stuck_episodes", wifiStuckEpisodes)
            .put("ppg_supported", samsung.ppgSupported)
            .put("ppg_bpm", lastPpgBpm).put("ppg_q", Math.round(lastPpgQ * 100) / 100.0)
            .put("ppg_age_s", age(lastPpgAt)).put("ppg_try_age_s", age(lastPpgTryAt))
            .put("ppg_tries", ppgTries).put("ppg_oks", ppgOks).put("ppg_last", lastPpgResult)
            // 心率卡死的看門狗（脫錶不重掛、徹底重連）
            .put("hr_avail_raw", lastAvailRaw).put("hr_acq_kicks", acqStreak)
            .put("hr_hard_total", hardTotal).put("hr_hard_episode", hardTriesEpisode)
            .put("hr_hard_last_age_s", age(lastHardAt)).put("hr_hard_pending", hardPending)
            .put("hr_hard_gave_up", hardGaveUpLogged).put("hr_offbody_skip", offBodySkipLogged)
            .put("motion_peak", Math.round(motionPeak * 10) / 10.0)
            // Health Services 那句話幾秒前說的（OFF_BODY 滿 3600 秒就不算脫錶）、三星補連是不是放棄了（放棄＝要人下 restart_collector）
            //   ⚠ 三星有沒有活著看 motion_age_s，不要看 sdk_connected（斷線時不會清掉，連上過就一直是 true）
            .put("hr_avail_age_s", age(lastAvailAt)).put("hr_hard_sdk_gave_up", hardSdkGaveUp)
    }

    /**
     * 遠端 send_now：立刻送一輪（同 SendAlarm 鬧鐘那條，只是不用等 10 分鐘）。
     * 自己 startService 給自己：服務本來就在前景，不會被背景限制擋；真正的傳送仍走 onStartCommand 那條（有 sending 鎖，不會重疊）。
     */
    fun sendNow(): String {
        if (sending.get()) return "already_sending"
        return runCatching {
            startService(Intent(this, CollectorService::class.java).setAction(SendAlarm.ACTION)); "sent"
        }.getOrElse { "start_failed: $it" }
    }

    /**
     * 遠端「重啟收集」：不停前景服務（背景重開會被系統擋），只重掛三星感測器，跟看門狗踢一腳同一招。
     * 三星資料流（動作）停了 ≥5 分鐘、或徹底重連後補連放棄了 → 改成 rebind（斷線重連，SdkRebindPolicy.remoteKickRebinds）。
     *   restartTrackers 救不了斷掉的連線（connected 斷線時不會清掉，它只會對沒連上的服務 startWanted）；
     *   hard_restart 手機還沒放行 → 這是電腦經藍牙救三星唯一的路。rebind 丟到主執行緒做（跟 sdkGuardTick、徹底重連同一條）。
     */
    fun kickSensors(): String {
        val now = System.currentTimeMillis()
        lastKickAt = now
        // 動作從沒進來過就從三星啟動那一刻算；服務還在 onCreate（sdkStartAt 還沒設）就當成剛開始，不 rebind
        val streamAge = when {
            lastMotionAt > 0 -> now - lastMotionAt
            sdkStartAt > 0 -> now - sdkStartAt
            else -> 0L
        }
        val rebind = !hardPending && SdkRebindPolicy.remoteKickRebinds(streamAge, hardSdkGaveUp)
        write("sensor_kick") {
            put("by", "remote_diag"); put("avail", onBody)
            put("stream_age_s", streamAge / 1000); put("sdk_rebind", rebind)
        }
        val k = when {
            hardPending -> "hard_reconnect_in_progress"   // 徹底重連的第二步會自己 rebind，不疊
            rebind -> { sdkGuard.post { remoteRebind(streamAge) }; "rebind_posted" }
            else -> runCatching { samsung.restartTrackers(); "kicked" }.getOrElse { "kick_failed: $it" }
        }
        return "$k+${refreshHr("remote")}"   // 連 Health Services 心率一起重掛
    }

    /** 遠端 restart_collector 遇到三星資料流停了 → 斷線重連（主執行緒）。結果寫 sdk_rebind by=remote_diag。 */
    private fun remoteRebind(streamAge: Long) {
        val r = runCatching { samsung.rebind() }.getOrElse { "rebind_failed: ${it.toString().take(120)}" }
        // 徹底重連的補連還在觀察中 → 自動的下一次 rebind 從現在起再等 3 分鐘，不跟人下的這次擠在一起
        if (hardReconnectAt > 0) hardSdkRetryAt = System.currentTimeMillis()
        Log.w(TAG, "🔌 遠端 restart_collector：三星資料流 ${streamAge / 1000} 秒沒進來（補連放棄=$hardSdkGaveUp）—— 改成重 bind：$r")
        write("sdk_rebind") {
            put("by", "remote_diag"); put("stream_age_s", streamAge / 1000)
            put("after_hard_gave_up", hardSdkGaveUp); put("result", r)
        }
    }

    /**
     * 等於「強制停止再打開」的重啟 —— **只給診斷指令 hard_restart（人或電腦決定），絕不自動叫。**
     *
     * 實測某次心率卡死，唯一救得回來的是在錶上手動「強制停止→再點開」；重開錶、restart_collector 都沒用。
     * 為什麼不做成看門狗自動做：背景自己重啟前景服務在 Android 12+ 有限制，叫不回來的話**所有收集都停**。
     *
     * 做法（不用 force-stop：它會把排好的鬧鐘一起清掉，而鬧鐘正是叫回來的路）：
     *   ① 排一個 HARD_RESTART_ALARM_MS 後的精確鬧鐘，PendingIntent 直接開本服務（精確鬧鐘響時系統允許背景開前景服務）
     *   ② 記一筆 hr_hard_restart、把寫檔緩衝寫進去
     *   ③ HARD_RESTART_KILL_MS 後（讓 Diag 先把回覆送出去）收乾淨感測器 → 結束行程
     *   回來的路有三條：①的鬧鐘、START_STICKY、每 10 分鐘的 SendAlarm。回來時 onStartCommand 記 hr_hard_restart phase=back。
     * ⚠ 有些系統版本只在前景才給心率：背景叫回來的服務如果心率還是不來，要在錶上點開 App 一次。
     * ⚠ 「保持 Wi-Fi」**一樣會斷**：它是這個行程裡 WifiKeeper 用 requestNetwork＋NetworkCallback 撐著的，行程一結束系統就收回 →
     *   錶只要藍牙連著手機就關 Wi-Fi → Wi-Fi 一斷，系統就把無線偵錯關掉。
     *   Wi-Fi 要等服務被叫回來、onCreate 跑 WifiKeeper.restore 才接回；無線偵錯要等三星動作窗口恢復、AdbKeeper.ensure 才自動開回
     *   （或電腦經藍牙下 adb_on）。叫不回來的話，兩個都斷到有人點開 App。
     *   所以只能經藍牙遙控下、測的時候不要靠 Wi-Fi adb；事後看 status 的 keep_wifi_holding、adb_wifi_enabled、wifi_ip。
     */
    fun hardRestart(): String {
        val alarm = scheduleRestart(this, HARD_RESTART_ALARM_MS)
        val now = System.currentTimeMillis()
        write("hr_hard_restart") {
            put("phase", "kill"); put("by", "diag"); put("exact_alarm", alarm)
            put("pulse_age_s", if (lastPulseAt > 0) (now - lastPulseAt) / 1000 else -1)
            put("avail_raw", lastAvailRaw)
        }
        JsonlBuffer.flush()
        Log.w(TAG, "♻ hard_restart：${HARD_RESTART_KILL_MS / 1000} 秒後結束行程，${HARD_RESTART_ALARM_MS / 1000} 秒的鬧鐘叫回來（精確=$alarm）")
        // 到結束行程前不讓 CPU 睡（計時器是 uptime）；行程結束時自然放掉
        runCatching {
            getSystemService(android.os.PowerManager::class.java)
                .newWakeLock(android.os.PowerManager.PARTIAL_WAKE_LOCK, "watchbridge:hardrestart")
                .acquire(HARD_RESTART_KILL_MS + 5_000L)
        }
        sdkGuard.postDelayed({
            runCatching { measureClient.unregisterMeasureCallbackAsync(DataType.HEART_RATE_BPM, callback) }
            runCatching { samsung.stop() }
            JsonlBuffer.flush()
            android.os.Process.killProcess(android.os.Process.myPid())
        }, HARD_RESTART_KILL_MS)
        return if (alarm) "restarting" else "restarting_inexact_alarm"
    }

    // ── 電池 ────────────────────────────────────────────────────
    // 用黏性廣播讀當下狀態就夠，不用註冊接收器一直被叫醒。
    /** 探針進度一句話送回畫面。畫面沒開也沒關係，廣播沒人收就算了。 */
    private fun probeSay(text: String) {
        sendBroadcast(Intent(ProbeActivity.STATUS).apply { setPackage(packageName); putExtra("text", text) })
    }

    /**
     * 體組成要身高、體重、年齡、性別才算得出來（SDK 的 TrackerUserProfile）。
     * 數值來自錶上的 SharedPreferences（用 PROBE_PROFILE 廣播設），沒設就用**隨便挑的通用預設值**：
     * 探針只看 SDK 回不回資料，不看算得準不準；自己的數值只存在錶上，不寫進資料檔。
     * gender：三星文件 0＝女 1＝男。
     */
    private fun biaProfile(): com.samsung.android.service.health.tracking.data.TrackerUserProfile {
        val sp = getSharedPreferences("probe_profile", Context.MODE_PRIVATE)
        return com.samsung.android.service.health.tracking.data.TrackerUserProfile.Builder()
            .setHeight(sp.getFloat("height", 170f))
            .setWeight(sp.getFloat("weight", 65f))
            .setGender(sp.getInt("gender", 1))
            .setAge(sp.getInt("age", 30))
            .build()
    }

    private fun battery(): Pair<Int, Boolean> {
        val i = registerReceiver(null, IntentFilter(Intent.ACTION_BATTERY_CHANGED))
            ?: return -1 to false
        val level = i.getIntExtra(BatteryManager.EXTRA_LEVEL, -1)
        val scale = i.getIntExtra(BatteryManager.EXTRA_SCALE, 100)
        val status = i.getIntExtra(BatteryManager.EXTRA_STATUS, -1)
        val charging = status == BatteryManager.BATTERY_STATUS_CHARGING ||
                status == BatteryManager.BATTERY_STATUS_FULL
        return (if (level < 0) -1 else level * 100 / scale) to charging
    }

    // ── 寫檔 ────────────────────────────────────────────────────
    /**
     * 一行一筆 JSON。真正寫進檔案由 JsonlBuffer 攢著做（15 秒或 16 KB 一次），
     * 送資料之前、服務停之前都會先寫完。為什麼、代價是什麼，見 JsonlBuffer。
     */
    private fun write(type: String, body: JSONObject.() -> Unit) {
        val (level, charging) = battery()
        val o = JSONObject().apply {
            put("t", iso.format(Date()))
            put("type", type)
            put("batt", level)
            put("charging", charging)
            // ⚠ 這裡送出的是三態字串（on / off / unknown），不再是 true/false。
            //   下游**必須**把 unknown 當成「不知道」，不能當成 false 也不能當成 true。
            val wear = wearState(charging)
            put("on_body", wear)
            // 不是明確的 on/off 就把來源帶上 —— 分析時要看得出這個結論怎麼來的。
            if (wear != ONBODY_ON && wear != ONBODY_OFF) put("on_body_why", wearWhy(charging))
            body()
        }
        try {
            val f = File(out, "${day.format(Date())}.jsonl")
            JsonlBuffer.append(f, o.toString())   // 攢著每 15 秒寫一次，不再一分鐘開關檔 70 次
        } catch (e: Exception) {
            Log.e(TAG, "寫檔失敗", e)
        }
    }

    // ── Health Services 即時心率 ────────────────────────────────
    private val callback = object : MeasureCallback {
        override fun onAvailabilityChanged(
            dataType: DeltaDataType<*, *>, availability: Availability
        ) {
            // 這裡是「在不在手上」最可靠的來源 —— 裝置**主動說**的，
            // 不是我們從「資料沒了」猜出來的。
            // （看到資料斷了就猜「應該在充電」，結果那只是取樣間隔。
            //   **沒有資料，不是一種資料。**）
            val wasOff = onBody == ONBODY_OFF
            // ⚠ ACQUIRING 不算「在手上」—— 它的意思是「我還不知道」。
            //   把「還不知道」算成「在手上」，等於用零證據打開所有身體判斷的閘門。
            // ⚠ 但也不能把它當成 unknown。實測一天的分佈是：
            //       ACQUIRING 25 次、OFF_BODY 24 次、**AVAILABLE 只有 5 次**
            //   如果 ACQUIRING 一律當「不知道」，系統會有大半時間什麼都不能判 ——
            //   那不是謹慎，是把自己弄瞎。
            //
            //   想清楚語意：**ACQUIRING 的意思是「我正在重新讀」，不是「我忘了」。**
            //   它是狀態轉換中的過渡，不是對既有知識的否定。
            //   所以 ACQUIRING **沿用上一個已知狀態**，而不是清空。
            //
            //   安全性由 ONBODY_STALE_MS 那道時限守著：ACQUIRING 卡超過一小時
            //   沒有變成 AVAILABLE 或 OFF_BODY，wearState() 照樣會退回 unknown。
            //   **過渡可以沿用，卡住不行。**
            when (availability) {
                DataTypeAvailability.AVAILABLE -> {
                    onBody = ONBODY_ON; onBodyAt = System.currentTimeMillis()
                }
                DataTypeAvailability.UNAVAILABLE_DEVICE_OFF_BODY -> {
                    onBody = ONBODY_OFF; onBodyAt = System.currentTimeMillis()
                }
                DataTypeAvailability.ACQUIRING -> {
                    // 沿用舊值，但**不更新時間戳** —— 這樣過期時鐘會繼續走，
                    // 一直 ACQUIRING 下去終究會過期成 unknown。
                }
                else -> {
                    onBody = ONBODY_UNKNOWN; onBodyAt = System.currentTimeMillis()
                }
            }
            // 記下「最後一句原文」。onBody 遇到 ACQUIRING 會沿用舊值，看不出現在是不是卡在 ACQUIRING。
            lastAvailRaw = when (availability) {
                DataTypeAvailability.AVAILABLE -> HrRefreshPolicy.AVAIL_AVAILABLE
                DataTypeAvailability.ACQUIRING -> HrRefreshPolicy.AVAIL_ACQUIRING
                DataTypeAvailability.UNAVAILABLE_DEVICE_OFF_BODY -> HrRefreshPolicy.AVAIL_OFF_BODY
                else -> HrRefreshPolicy.AVAIL_UNAVAILABLE
            }
            lastAvailAt = System.currentTimeMillis()   // OFF_BODY 滿一小時就不算脫錶（isOffBody）
            write("availability") { put("state", availability.toString()) }
            Log.i(TAG, "availability=$availability")

            // 從「沒戴」回到「戴上」：三星那條不會自己恢復，要踢它一下。
            // 不踢的話心率會回來、但皮膚溫度和 IBI 整晚都是空的（實測過）。
            if (wasOff && onBody == ONBODY_ON) {
                Log.i(TAG, "戴回來了，重新掛三星的感測器")
                samsung.restartTrackers()
            }
        }

        override fun onDataReceived(data: DataPointContainer) {
            for (p in data.getData(DataType.HEART_RATE_BPM)) {
                hrCount++
                val bpm = p.value.toInt()
                if (ppgActive && bpm > 0) synchronized(ppgRef) { ppgRef += bpm }   // PPG 對照用的標準答案
                if (bpm <= 0) continue          // 沒讀到的時候會給 0，別讓它污染基準

                // ⚠ 量到有效心跳 = **錶一定在某個人的手腕上**。
                //
                //   這是比 availability 更硬的證據 —— availability 是三星的推論，
                //   脈搏是物理事實。
                //
                //   為什麼非加不可：availability **只在狀態改變時才發**，
                //   穩定戴著好幾小時完全不會有事件。只靠它再加一條過期規則，
                //   就會把那些時段全部判成 unknown ——
                //   實測結果：**一天 845 分鐘裡有 708 分鐘（83.8%）是「不知道」**，
                //   而 triage 對 unknown 一律回「說不準」→ 判斷層等於沒有。
                //
                //   零證據就宣稱戴著是錯的，但把「有脈搏」也說成不知道，一樣是把自己弄瞎。
                // ⚠ 這裡**不覆蓋 availability**（第一版是直接覆蓋，那是錯的）：
                //   裝置沒說過「在手上」就是沒說過，不能替它補一句。
                //   所以脈搏獨立記在自己的變數裡，融合在 wearState() 裡做。
                lastPulseAt = System.currentTimeMillis()
                // 心率回來＝這一段卡死結束 → 計數全部歸零；剛做過徹底重連就記一筆「有用」（只記一次）
                if (hardAwaitHr) {
                    hardAwaitHr = false
                    val afterS = (lastPulseAt - lastHardAt) / 1000
                    write("hr_hard_reconnect") { put("phase", "recovered"); put("n", hardTriesEpisode); put("after_s", afterS) }
                    Log.i(TAG, "❤ 徹底重連後心率回來了（${afterS} 秒）")
                }
                acqStreak = 0; motionPeak = 0.0
                hardTriesEpisode = 0; hardGaveUpLogged = false; offBodySkipLogged = false

                // 踢感測器的邏輯不在這裡，在 sensorWatchdog()，
                // 由每分鐘的動作窗口驅動 —— 原因見那個函式上面的說明（**放這裡會死結**）。

                // ⚠ 修過的**資料損失** bug：時間要用樣本自己的。
                //
                //   第一版是 `val now = System.currentTimeMillis()` —— 牆上的時鐘。
                //   **Health Services 是整批送資料的**：一次 onDataReceived 可能帶進
                //   兩百多筆、橫跨十分鐘的樣本，而它們是在**同一毫秒**被交到手上的。
                //   用牆上的時鐘判斷「距離上次多久」，整批只有第一筆通得過，
                //   **其餘兩百多筆全部被丟掉** —— 十分鐘的心率被壓成一個點。
                //
                //   實測跑 19.6 分鐘：只寫出兩筆，間隔十分鐘，中間略過了 527 筆；
                //   而且第二筆是靠「跳動」規則才寫出來的 ——
                //   **「每分鐘一筆」那條十分鐘內一次都沒觸發。**
                //
                //   而且時間戳也是錯的：整批都會被蓋上「送達時間」，
                //   不是「量到的時間」。分析時看到的心率會集中在幾個尖峰上，
                //   中間一片空白 —— 看起來像感測器壞了。
                //
                //   這跟皮膚溫度那個坑是同一種病（修法是 p.timestamp）。
                //   **凡是感測器資料，時間一律用樣本自己的，不要用寫入的那一刻。**
                val sampleMs = bootMs + p.timeDurationFromBoot.toMillis()
                val now = sampleMs

                // ⚠ 為什麼要降頻：**這一型原本佔全部資料的 39.2%，而且是重複的** ——
                //     三星 SDK 那條 `hr_ibi` 的紀錄裡本來就帶著 hr 欄位。
                //     兩者來源不同（Health Services vs 三星），留著互相對照有價值，
                //     但**不需要一秒一次**。
                //
                //     省下來的不是硬碟，**是藍牙要搬的量**。
                //     少四成 = 每次醒來追得更快 = 資料更不容易落後。
                //
                // ⚠ 但**不可以**做成單純的「每分鐘寫一筆」。
                //     那樣會把兩筆之間的變化整段抹掉 —— 而那正好是警報唯一的依據。
                //     心率突然衝高再掉回來，如果剛好落在間隔裡，
                //     檔案裡會看起來一整分鐘都很平靜。
                //     **對一個要判斷「人是不是出事了」的系統，這是不能接受的。**
                //
                //     所以規則是兩條：
                //       · 平常     —— 每分鐘一筆（基線用）
                //       · 一有跳動 —— 立刻寫，最快五秒一筆（事件用）
                //     最壞情況（劇烈運動）約每分鐘 12 筆，仍比原本的 60 筆少八成。
                val jumped = lastHrBpm > 0 &&
                        kotlin.math.abs(bpm - lastHrBpm) >= HR_JUMP_BPM &&
                        now - lastHrAt >= HR_JUMP_MIN_GAP_MS
                if (now - lastHrAt >= HR_EVERY_MS || jumped) {
                    // skipped 記下這一筆代表吃掉了幾個原始樣本 ——
                    // 分析時才分得出「感測器停了」和「只是我降頻了」。
                    val skipped = hrCount - lastHrCount - 1
                    write("hr") {
                        put("bpm", bpm)
                        put("skipped", skipped.coerceAtLeast(0))
                        // 樣本自己的時間。跟三星那條的 sensor_t 同名同義 ——
                        // **分析時一律用這個，不要用外層的 t**（那是寫入時間）。
                        put("sensor_t", sampleMs)
                        if (jumped) put("jump", true)
                    }
                    lastHrBpm = bpm; lastHrAt = now; lastHrCount = hrCount
                }
            }
        }
    }

    override fun onCreate() {
        super.onCreate()
        val savedUserOffAt = offPrefs.getLong("user_off_at", 0L)
        userOffAt = UserOffPolicy.restore(savedUserOffAt, System.currentTimeMillis())
        if (savedUserOffAt != userOffAt) {
            offPrefs.edit().remove("user_off_at").apply()
        }
        out = File(filesDir, "生理資料").apply { mkdirs() }
        startForeground(NOTIF_ID, notification())
        live = this
        // 「📶 保持 Wi-Fi」記住狀態——裝新版／重開機後 BootReceiver 叫起本服務，這裡照上次的選擇恢復。
        runCatching { WifiKeeper.restore(this) }.onFailure { Log.w(TAG, "保持Wi-Fi 恢復失敗：$it") }

        // 這裡本來抓了一個 PARTIAL_WAKE_LOCK。**已經拿掉。**
        //
        // 拿掉的理由：WakeLock 是土法煉鋼，在手錶上很耗電，而且實測沒有解決問題。
        // 正解是 OngoingActivity + CATEGORY_WORKOUT（見 notification()）——
        // 那是 Wear OS 給健康量測 app 的正式管道，
        // 系統認得它，就不會在螢幕暗掉時把服務凍住。
        //
        // 做法的來源：GitHub 上 KAIST iclab 的 GalaxyWatch-PPG-Logger。

        // 版本要讀真的，不要寫死：寫死過一次，裝了新版還一直報舊的，讓人以為沒裝上
        val ver = runCatching { packageManager.getPackageInfo(packageName, 0).versionName }.getOrNull() ?: "?"
        write("service_start") { put("version", ver) }

        runCatching {
            measureClient.registerMeasureCallback(DataType.HEART_RATE_BPM, callback)
        }.onFailure { Log.e(TAG, "Health Services 註冊失敗", it) }
        lastReregAt = System.currentTimeMillis()
        checkPerms()   // 權限缺了要大聲記（perm_missing），不能無聲歸零

        // ⚠ 順序很重要：onRecord 一定要在 samsung.start() **之前**設好。
        //
        //   實測踩到：三星 SDK 的連線回呼跑在**背景執行緒**上，
        //   會跟 onCreate 的後續程式碼賽跑。原本 onRecord 設在 start() 後面十幾行，
        //   結果 onConnectionSuccess 先跑到 —— 那時候 onRecord 還是 null，
        //   那一筆 sdk_status **就這樣掉了**，而且沒有任何跡象。
        //
        //   諷刺的是，加那筆記錄的目的正是「不要讓東西安靜消失」。
        SamsungSensors.onRecord = { type, json ->
            write(type) {
                json(this)
                if (type == "motion") {   // 計步器（-1＝從沒收到過事件）
                    put("step_total", stepTotal)
                    put("step_age_s", if (stepAt > 0) (System.currentTimeMillis() - stepAt) / 1000 else -1)
                }
            }
            // 動作窗口是**唯一在任何狀態下都會持續進來的東西** —— 拿它當心跳。
            if (type == "motion") {
                // 記最近動作量給 status（出錯不能拖垮收集）
                runCatching {
                    val o = JSONObject().also { json(it) }
                    if (o.has("activity")) {
                        lastMotion = o.optDouble("activity"); lastMotionAt = System.currentTimeMillis()
                        if (!lastMotion.isNaN() && lastMotion > motionPeak) motionPeak = lastMotion   // 這一段動作最大值（判「戴著」用）
                        // 補連放棄之後三星又回來了（有人下了 restart_collector、點開 App…）→ 回到原本的停擺保護。只記一次。
                        if (hardSdkGaveUp) {
                            hardSdkGaveUp = false
                            Log.i(TAG, "❤ 三星補連放棄之後，動作又回來了")
                            write("hr_hard_reconnect") { put("phase", "sdk_back_after_give_up") }
                        }
                    }
                    // 走路判斷 → 計步器停擺看門狗＋忘了帶手機
                    walkTick(o.optDouble("activity", Double.NaN), o.optDouble("still_ratio", Double.NaN))
                }
                sensorWatchdog()
                // 無線偵錯被系統關掉就開回來（只在「保持 Wi-Fi」開著、或充電中修復時）。出錯不能拖垮收集。
                runCatching { AdbKeeper.ensure(this@CollectorService) }
                // 每週體重提醒。內部自己吃掉所有例外 —— 提醒壞掉不能拖垮收集。
                每週體重.檢查(this@CollectorService, lastPulseAt)
            }
        }
        // 探針進度 → 廣播給 ProbeActivity 顯示。
        SamsungSensors.probeStatus = { text -> probeSay(text) }
        // ⚠ 跟 onRecord 一樣，一定要在 samsung.start() **之前**設好。
        SamsungSensors.onTemp = { skin, air ->
            lastTempAt = System.currentTimeMillis()
            lastTempDelta = (skin - air).toDouble()
            lastSkinC = skin.toDouble()
        }

        // 三星那層獨立跑，它連不上也不能拖累已經驗證可用的即時心率。
        samsung.start { line -> Log.i(TAG, "samsung: $line") }
        runCatching { registerSteps() }   // 自己聽計步器：錶面步數停在 0 的時候，要分得出是誰壞
        sdkStartAt = System.currentTimeMillis()
        sdkGuard.postDelayed(sdkGuardTick, 60_000L)   // 獨立計時器，不靠動作窗口（見 SdkRebindPolicy）

        // 環境光＋氣壓，每分鐘一行 env。不用多要權限；批次交付（見 EnvSampler 檔頭）。
        env.start { w ->
            write("env") {
                put("hpa", (w.hpaMed * 100).toInt() / 100.0)
                put("hpa_min", (w.hpaMin * 100).toInt() / 100.0)
                put("hpa_max", (w.hpaMax * 100).toInt() / 100.0)
                put("hpa_n", w.hpaN)
                put("lux", (w.lux * 10).toInt() / 10.0)
                put("lux_min", (w.luxMin * 10).toInt() / 10.0)
                put("lux_max", (w.luxMax * 10).toInt() / 10.0)
                put("lux_n", w.luxN)
            }
        }

        // ⚠ 停用：MotionSampler（SensorManager 5 Hz）已經撤回。
        //   理由見 SamsungSensors.kt 裡的長註解 —— 簡短版：
        //   人不動的時候 CPU 睡，交付被節流，安靜時每分鐘只剩 34 筆取樣。
        //   **檔案留著不刪**，因為那段踩坑紀錄比程式碼本身值錢。
        if (false) motion.start { w, hz ->
            write("motion") {
                put("samples", w.samples)
                put("activity", (w.activity * 100).toInt() / 100.0)
                put("peak", (w.peak * 100).toInt() / 100.0)
                put("still_ratio", (w.stillRatio * 1000).toInt() / 1000.0)
                put("hz", hz)
                put("mv", MotionSampler.METRIC_VERSION)
                // ⚠ 這個旗標比動作量本身重要。
                //   取樣不足時動作量會被灌大，而數字看起來完全正常 ——
                //   有一整晚的睡眠資料就是這樣不能用的。
                //   下游看到 trust=false **一律當作「這一分鐘不知道」**，
                //   不要拿去算基線、不要拿去判睡眠、不要拿去校門檻。
                put("trust", w.samples >= MotionSampler.MIN_TRUSTWORTHY_SAMPLES)
            }
        }
        registerReceiver(
            recControl,
            IntentFilter().apply {
                addAction(FallRecorder.ACTION_START)
                addAction(FallRecorder.ACTION_STOP)
                addAction(MarkActivity.ACTION)     // 手腕上按的「記一筆」
                addAction(ProbeActivity.ACTION)    // 🧪 感測器測試（心電、體脂的探針）
                addAction(ProbeActivity.PROFILE)   // BIA 身高體重，只存錶上，不進資料檔
                addAction(Buzzer.ACTION)           // 震動測試（不用重編就能換節奏）
                addAction(Siren.ACTION)            // 警報聲測試（同上，音色要由耳朵決定）
                addAction(AlarmActivity.ACTION)    // 整套警報演練（畫面＋聲音＋震動）
                addAction(PpgHrPolicy.ACTION_NOW)  // adb 手動量一次 PPG（收原始波形調算法）
                addAction(ACTION_HR_HARD_DRILL)    // adb 演練心率「徹底重連」
            },
            Context.RECEIVER_EXPORTED,   // 要讓 adb 的廣播進得來
        )

        // ⚠ 傳送**不能**跑在計時器自己的執行緒上。
        // 實測：一次卡死的 await 就讓整條執行緒停擺，
        // 之後再也沒有任何傳送 —— 而且 App 還活著、前景服務還正常，
        // 完全看不出來。
        //
        // ⚠ 也**不能**用 java.util.Timer 排程：它在 Doze 底下會被凍住，
        //   實測 25 分鐘沒送過一次，醒來時三次擠在同一秒補齊。
        //
        // 現在：系統鬧鐘叫一聲（休眠底下照樣會響，見 SendAlarm 的檔頭）→ onStartCommand 另開一條背景執行緒送。
        // 就算某一次卡住，下一次的鬧鐘照樣會來。
        SendAlarm.schedule(this)

        Log.i(TAG, "收集服務啟動，寫到 ${out.absolutePath}")
    }

    // ── 跌倒測試的遙控 ──────────────────────────────────────────
    // 用廣播控制：被測的人只要專心做動作，什麼都不用按，
    // 從電腦這邊開始／停止就好。
    private val recorder by lazy { FallRecorder(this) }
    private val recControl = object : BroadcastReceiver() {
        override fun onReceive(c: Context?, i: Intent?) {
            when (i?.action) {
                // 標記直接寫進當天的資料檔，跟心率走同一條管線到手機。
                // **不另外開一條路** —— 少一條路就少一個會壞的地方，
                // 而且它自動享有既有的補送與斷點續傳。
                // 震動測試。**刻意做成廣播可觸發** —— 節奏最後要由戴的人的手腕決定，
                // 每換一個數字就重編一次 APK 的話，這件事根本試不完。
                Buzzer.ACTION -> {
                    val pat = i.getStringExtra("pattern") ?: "burst"
                    val ok = Buzzer.buzz(this@CollectorService, pat)
                    Log.i(TAG, "震動測試 $pat → ${if (ok) "送出" else "失敗"}")
                }
                // 警報聲測試。跟震動一樣做成廣播可觸發 ——
                // 音色、音量、聽不聽得見**只有耳朵能判斷**，
                // 每改一個參數就重編一次 APK 的話這件事試不完。
                // 整套警報演練。**這條路一定要留著** —— 警報是這個系統
                // 唯一「平常永遠不會執行到」的路徑，不定期演練的話，
                // 它會在真的需要的那一天才第一次被執行。
                AlarmActivity.ACTION -> {
                    if (i.getBooleanExtra("stop", false)) {
                        AlarmOverlay.hide(this@CollectorService)
                    } else if (i.getIntExtra("after", 0) > 0) {
                        // ⚠ 延遲觸發，**這是唯一能測到「螢幕全黑」情境的方法**。
                        //
                        //   手錶一睡著，adb 就斷線，
                        //   所以沒辦法「等它睡著再用 adb 觸發」——
                        //   **連線這個動作本身就會把它叫醒。**
                        //
                        //   而「螢幕全黑時的第一次警報」正是真實情境
                        //   （半夜倒下的時候，錶一定是黑的），
                        //   也正是實測抓到過問題的那一種。
                        //   測不到的情境 ＝ 沒有被驗證過的情境。
                        val secs = i.getIntExtra("after", 0)
                        Log.i(TAG, "警報演練：${secs} 秒後觸發（讓螢幕先睡著）")
                        android.os.Handler(android.os.Looper.getMainLooper()).postDelayed(
                            { AlarmOverlay.show(this@CollectorService) },
                            secs * 1000L,
                        )
                    } else {
                        Log.i(TAG, "警報演練：開畫面")
                        // ⚠ 用覆蓋視窗，**不要**改回 startActivity 或全螢幕通知。
                        //   那兩條在實測的錶上都是 BAL_BLOCK，而且是安靜失敗的。
                        //   證據寫在 AlarmOverlay 的檔頭。
                        // 備援通知由 AlarmOverlay 在**失敗時**自己發，這裡不要另外發 ——
                        // 成功時多發一則，就等於多一個要關的東西。
                        AlarmOverlay.show(this@CollectorService)
                    }
                }
                // 心率「徹底重連」的演練 —— 跟上面警報演練同一個道理：平常不會跑到的路，要先在人醒著時跑一次，
                //   不然第一次跑會是自動觸發，多半在人睡著、心率卡死的時候。
                //   adb shell am broadcast -a com.example.watchbridge.HR_HARD_DRILL
                //   做一次、不看看門狗的條件；上一次還在做就不疊。只寫資料流（hr_hard_reconnect by=drill），不出聲、不震。
                //   會佔掉「2 小時一次」的間隔（之後 2 小時內看門狗不會自動做）；心率一回來，這段的次數就歸零。
                ACTION_HR_HARD_DRILL -> {
                    if (hardPending) {
                        Log.i(TAG, "徹底重連演練：上一次還在做，這次不疊")
                    } else {
                        val now = System.currentTimeMillis()
                        startHardReconnect(if (lastPulseAt > 0) now - lastPulseAt else Long.MAX_VALUE, "drill")
                    }
                }
                Siren.ACTION -> {
                    if (i.getBooleanExtra("stop", false)) {
                        Siren.stop(); Log.i(TAG, "警報聲：停")
                    } else {
                        val secs = i.getIntExtra("secs", 15).coerceIn(1, 90)   // 測試入口的秒數也要有上限，警報一定要會停
                        val audible = Siren.start(this@CollectorService, secs)
                        Log.i(TAG, "警報聲測試 ${secs}s → ${if (audible) "有聲" else "⚠ 被靜音，人聽不到"}")
                    }
                }
                MarkActivity.ACTION -> {
                    val tag = i.getStringExtra("tag") ?: "other"

                    // ★ **人說脫錶，那就是脫錶。人的話比感測器大。**
                    //
                    //   這一顆按鈕的全部價值在這裡 —— 不是為了事後分析好看，
                    //   是為了**當下就把那 76.6% 的模糊地帶關掉**（見 MarkActivity）。
                    //
                    //   「裝置說沒戴、但 PPG 還在吐脈搏」那一格，程式永遠猜不準，
                    //   佩戴判斷的那些門檻全都是在猜它。
                    //
                    //   ⚠ 為什麼是覆蓋而不是「參考」：
                    //     按這顆的時候，錶還在手上（要按才按得到），
                    //     所以**接下來那幾秒的脈搏是真的**，但意義是「正在脫」。
                    //     如果只當參考，脈搏會繼續把狀態撐在 inferred_on，這顆就白按了。
                    //
                    //   ⚠ 怎麼解除：不需要再按一次「戴上」。
                    //     `wearState()` 裡的規則是「脫錶標記之後才出現的脈搏 → 戴回來了」，
                    //     跟 availability 那條同一個形狀 —— **用因果順序，不用門檻。**
                    if (tag == "off_wrist") {
                        onBody = ONBODY_OFF
                        onBodyAt = System.currentTimeMillis()
                        persistUserOffAt(onBodyAt)
                        Log.i(TAG, "有人按了脫錶 —— 佩戴狀態直接設成 off，不再靠脈搏猜")
                    }
                    val label = i.getStringExtra("label") ?: tag
                    write("mark") { put("tag", tag); put("label", label) }
                    Log.i(TAG, "記一筆：$label")
                }
                PpgHrPolicy.ACTION_NOW -> {
                    // PPG 會弄崩廠商感測驅動，手動也關（見 PpgHrPolicy.ENABLED）
                    val ok = if (PpgHrPolicy.ENABLED && samsung.ppgSupported) startPpg("adb") else false
                    Log.i(TAG, "🫀 手動量 PPG：${if (ok) "開始" else "沒開（supported=${samsung.ppgSupported}，$lastPpgResult）"}")
                }
                // ECG／BIA 探針。畫面只送廣播，追蹤器由這裡手上的 samsung 開 ——
                // 感測器只能有一個主人。結果走 write() 同一個 jsonl。
                ProbeActivity.ACTION -> {
                    val kind = i.getStringExtra("kind") ?: "ecg"
                    val profile = if (kind == "bia") biaProfile() else null
                    val msg = samsung.startProbe(kind, profile)
                    Log.i(TAG, "探針 $kind：$msg")
                    probeSay(msg)
                }
                ProbeActivity.PROFILE -> {
                    // 身高體重只進錶上的 SharedPreferences。不帶的欄位保留原值。
                    val sp = getSharedPreferences("probe_profile", Context.MODE_PRIVATE).edit()
                    if (i.hasExtra("height")) sp.putFloat("height", i.getFloatExtra("height", 0f))
                    if (i.hasExtra("weight")) sp.putFloat("weight", i.getFloatExtra("weight", 0f))
                    if (i.hasExtra("gender")) sp.putInt("gender", i.getIntExtra("gender", 0))
                    if (i.hasExtra("age")) sp.putInt("age", i.getIntExtra("age", 0))
                    sp.apply()
                    write("bia_probe") { put("event", "profile_set") }   // 只記「設過了」，不記數值
                    Log.i(TAG, "BIA 身高體重已存到錶上")
                }
                FallRecorder.ACTION_START -> {
                    val tag = i.getStringExtra("tag") ?: "test"
                    // motion=true：錄動作畫面送來的（50 Hz、三軌、motion_rec/、抓 wakelock）
                    val f = if (i.getBooleanExtra("motion", false)) recorder.startMotion(tag)
                            else recorder.start(tag)
                    Log.i(TAG, "▶ 錄影開始：$f")
                }
                FallRecorder.ACTION_STOP -> Log.i(TAG, "■ 錄影停止，${recorder.stop()} 筆")
            }
        }
    }

    // ── 定期把資料送去手機 ──────────────────────────────────────
    // 十分鐘一次（SendAlarm 的鬧鐘）。刻意不做「一有資料就送」——藍牙傳輸有固定成本，
    // 攢一批再送比較省電，而且 DataClient 本來就會排隊重送，晚幾分鐘沒有任何損失。
    // 真正在送的是 onStartCommand 裡那條背景執行緒；下面這兩個是舊寫法留下來的，現在沒有用到。
    private val sender by lazy { WearSender(this) }
    private val sendPool = java.util.concurrent.Executors.newSingleThreadExecutor()

    /** 只允許一條傳送執行緒。鬧鐘連續響兩次也不會兩邊搶同一個 offset。 */
    private val sending = java.util.concurrent.atomic.AtomicBoolean(false)

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        // ⚠ 每次被叫都重排一次鬧鐘。實測：連裝好幾版之後，**待觸發清單裡沒有 SEND_NOW 鬧鐘**，
        //   手錶一個多小時沒送資料，也沒有任何錯誤訊息。Android 每次更新套件都會清掉
        //   這個 App 的鬧鐘，onCreate 那一次排程又不知道哪次沒排成。
        //   同一個 PendingIntent（FLAG_UPDATE_CURRENT）是冪等的，
        //   多排不會多響，少排會整條管路安靜死掉。
        SendAlarm.schedule(this)
        // 鬧鐘來敲門 → 在**背景執行緒**上送。
        //
        // ⚠ 為什麼是這裡而不是在 SendAlarm 裡直接送：
        //     BroadcastReceiver.onReceive 跑在主執行緒，而 Tasks.await() 禁止在主執行緒呼叫，
        //     會丟 IllegalStateException: Must not be called on the main application thread。
        //     那個失敗**不會推進 offset**，所以資料會永遠送不出去，
        //     而 app 表面上完全正常 —— 比它要修的那個 bug 更嚴重。
        //
        //     前景服務沒有 goAsync 那種十秒時限，這裡送最安全。
        Log.i(TAG, "onStartCommand action=${intent?.action}")
        // hard_restart 排的鬧鐘把服務叫回來了 → 記一筆，電腦看得到「殺掉之後真的有回來」
        if (intent?.action == ACTION_RESTARTED) write("hr_hard_restart") { put("phase", "back") }
        if (intent?.action == SendAlarm.ACTION) {
            if (sending.compareAndSet(false, true)) {
                Thread {
                    try {
                        val sender = WearSender(this)
                        var total = 0
                        // 一次醒來多送幾塊。回 0 就停 ——
                        // 可能是送完了，也可能是手機不在（背壓），兩種都不該硬撐。
                        for (i in 0 until SEND_CHUNKS_PER_WAKE) {
                            val n = runCatching { sender.sendOnce() }.getOrDefault(0)
                            if (n == 0) break
                            total += n
                        }
                        Log.i(TAG, "傳送輪結束，總共 $total bytes")

                        // ★ 順便把錄音也送走（同一條藍牙，見 AudioSender）。
                        //
                        //   跟在生理資料後面，是因為**生理資料優先** ——
                        //   錄音晚幾分鐘到沒關係，心率晚到會影響警報。
                        //
                        //   ⚠ 包在自己的 runCatching 裡：錄音那條炸掉**不可以**
                        //     拖垮生理資料的傳送。這跟看門狗那條「摘要算爆了不可以
                        //     拖垮看門狗」是同一條規矩。
                        val audio = runCatching { AudioSender(this).sendOnce() }
                            .onFailure { Log.e(TAG, "錄音傳送出錯（不影響生理資料）", it) }
                            .getOrDefault(0)
                        if (audio > 0) Log.i(TAG, "另外送出 $audio 個錄音檔")
                    } catch (e: Exception) {
                        Log.e(TAG, "傳送出錯", e)
                    } finally {
                        sending.set(false)
                    }
                }.apply { isDaemon = true }.start()
            } else {
                Log.i(TAG, "上一輪還在送，這次跳過")
            }
        }
        // 被系統殺掉要自己回來 —— 這支的全部意義就是「不能停」
        return START_STICKY
    }

    // ── 三星 SDK 啟動卡住就自己重新連線（判斷在 SdkRebindPolicy，純函式有測試）──
    private var sdkStartAt = 0L
    private var sdkRebindAt = 0L
    private var sdkRebinds = 0
    private val sdkGuard = android.os.Handler(android.os.Looper.getMainLooper())
    private val sdkGuardTick: Runnable = object : Runnable {
        override fun run() {
            val now = System.currentTimeMillis()
            val connected = samsung.connected
            val since = if (sdkRebindAt > 0) now - sdkRebindAt else Long.MAX_VALUE
            if (SdkRebindPolicy.shouldRebind(connected, now - sdkStartAt, since, sdkRebinds)) {
                sdkRebinds++; sdkRebindAt = now
                val r = samsung.rebind()
                Log.w(TAG, "🔌 三星 SDK ${(now - sdkStartAt) / 1000} 秒還沒連上 —— 重 bind 第 $sdkRebinds 次：$r")
                write("sdk_rebind") { put("try", sdkRebinds); put("since_start_s", (now - sdkStartAt) / 1000); put("result", r) }
            }
            if (connected && sdkRebinds > 0 && !sdkRebindOkWritten) {
                sdkRebindOkWritten = true
                write("sdk_rebind") { put("ok", true); put("tries", sdkRebinds) }
            }
            // 資料流停擺就重掛（廠商驅動崩潰後追蹤器不會自己回來）
            val streamAge = now - (if (lastMotionAt > 0) lastMotionAt else sdkStartAt)
            val sinceStall = if (lastStallKickAt > 0) now - lastStallKickAt else Long.MAX_VALUE
            // 徹底重連的空檔、之後看三星回不回來的那幾分鐘、補連放棄之後，都不踢
            //   （那段由下面「最多 2 次」的補連負責；這裡對斷掉的服務 restartTrackers 沒用，又會每 5 分鐘無上限重掛 Health Services）
            val hardBusy = hardPending || hardReconnectAt > 0L || hardSdkGaveUp
            if (SdkRebindPolicy.shouldKickStall(connected, streamAge, sinceStall, hardBusy)) {
                lastStallKickAt = now; stallKicks++
                Log.w(TAG, "🔌 三星資料流 ${streamAge / 1000} 秒沒進來（驅動可能崩過）—— 重掛感測器")
                write("sdk_stall") { put("stream_age_s", streamAge / 1000); put("kick", stallKicks) }
                runCatching { samsung.restartTrackers() }.onFailure { Log.e(TAG, "重掛失敗：$it") }
                refreshHr("stall")
            }
            // 徹底重連之後三星資料流（動作）沒回來 → 再補連，最多 2 次、每次隔 3 分鐘，之後放棄記一筆。
            //   放在這支獨立計時器上：看門狗本身靠三星的動作窗口在跳，三星沒回來它也不會跳。
            //   上面那條 shouldRebind 救不到這種：SamsungSensors.connected 是「曾經連上」，斷線時不會清掉。
            if (hardReconnectAt > 0 && !hardPending) {
                val sinceRetry = if (hardSdkRetryAt > 0) now - hardSdkRetryAt else Long.MAX_VALUE
                when (HrRefreshPolicy.checkSdkAfterHard(now - hardReconnectAt, lastMotionAt > hardReconnectAt, hardSdkRetries, sinceRetry)) {
                    HrRefreshPolicy.SdkCheck.BACK -> {
                        // 記一筆「三星回來了」—— 這條路平常不會跑到，要看得到它真的接回來
                        write("hr_hard_reconnect") {
                            put("phase", "sdk_back"); put("after_s", (lastMotionAt - hardReconnectAt) / 1000); put("retries", hardSdkRetries)
                        }
                        hardReconnectAt = 0L
                    }
                    HrRefreshPolicy.SdkCheck.RETRY -> {
                        hardSdkRetries++; hardSdkRetryAt = now
                        val r = runCatching { samsung.rebind() }.getOrElse { "rebind_failed: ${it.toString().take(120)}" }
                        Log.w(TAG, "❤ 徹底重連後三星動作 ${(now - hardReconnectAt) / 1000} 秒沒回來 —— 再 rebind 第 $hardSdkRetries 次：$r")
                        write("hr_hard_reconnect") { put("phase", "sdk_retry"); put("n", hardSdkRetries); put("sdk", r) }
                    }
                    HrRefreshPolicy.SdkCheck.GIVE_UP -> {
                        hardReconnectAt = 0L
                        hardSdkGaveUp = true   // 資料流停擺的保護也先停；遠端 restart_collector 改成 rebind
                        Log.e(TAG, "❤ 徹底重連後三星一直沒回來（補連 $hardSdkRetries 次）—— 不再自動試（sdk_stall 也停）。" +
                            "等人：電腦經藍牙下 restart_collector（會重 bind 三星）、adb_on 開回無線偵錯；或在錶上點開 App／重開錶")
                        write("hr_hard_reconnect") { put("phase", "sdk_gave_up"); put("retries", hardSdkRetries) }
                    }
                    HrRefreshPolicy.SdkCheck.WAIT -> Unit
                }
            }
            runCatching { wifiStuckTick(now) }   // Wi-Fi 開著卻掃不到
            sdkGuard.postDelayed(this, 60_000L)   // 要一直看：連上就停的話，之後停擺就沒人管
        }
    }
    private var sdkRebindOkWritten = false
    private var lastStallKickAt = 0L
    private var stallKicks = 0

    // ── 計步器＋走路＋忘了帶手機（判斷在 WalkPolicy，純函式有測試）──────────
    //   ① 計步器停擺：走路時動作和心率都有，系統的步數卻一直是 0。
    //      我們自己聽 TYPE_STEP_COUNTER：連續 5 分鐘像走路卻一步都沒動 → step_stall＋重註冊（30 分鐘最多一次）。
    //   ② 忘了帶手機：戴著、在走路、手機藍牙斷 ≥2 分鐘、錶沒連 Wi-Fi → 強震＋「📱 手機沒帶？」，同次斷線只一次。
    private val sensorMgr by lazy { getSystemService(android.hardware.SensorManager::class.java) }
    private var stepTotal = -1L
    private var stepAt = 0L
    private var stepAtStreakStart = -1L
    private var walkStreak = 0
    private val recentWalk = ArrayDeque<Boolean>()
    private var lastStepReregAt = 0L
    private var stepStalls = 0
    private var stepRegistered = false
    private var phoneNearby: Boolean? = null
    private var phoneAwaySince = 0L
    private var phoneAlerted = false
    private var phoneAlerts = 0

    private val stepListener = object : android.hardware.SensorEventListener {
        override fun onSensorChanged(e: android.hardware.SensorEvent) {
            stepTotal = e.values[0].toLong(); stepAt = System.currentTimeMillis()
        }
        override fun onAccuracyChanged(s: android.hardware.Sensor?, a: Int) = Unit
    }

    private fun stepSensor() = sensorMgr.getDefaultSensor(android.hardware.Sensor.TYPE_STEP_COUNTER)
    private fun stepPermitted() =
        checkSelfPermission(android.Manifest.permission.ACTIVITY_RECOGNITION) == android.content.pm.PackageManager.PERMISSION_GRANTED

    private fun registerSteps(): Boolean {
        val s = stepSensor() ?: run { Log.w(TAG, "🚶 這支錶沒有 TYPE_STEP_COUNTER"); return false }
        stepRegistered = sensorMgr.registerListener(stepListener, s, android.hardware.SensorManager.SENSOR_DELAY_NORMAL)
        Log.i(TAG, "🚶 計步器註冊=${stepRegistered}（權限=${stepPermitted()}）")
        return stepRegistered
    }

    private fun walkTick(activity: Double, still: Double) {
        val now = System.currentTimeMillis()
        val walking = WalkPolicy.isWalkingMinute(activity, still)
        recentWalk.addLast(walking); while (recentWalk.size > 3) recentWalk.removeFirst()
        if (walking) { if (walkStreak == 0) stepAtStreakStart = stepTotal; walkStreak++ } else walkStreak = 0
        val delta = if (stepAtStreakStart < 0 || stepTotal < 0) 0L else stepTotal - stepAtStreakStart
        val stall = WalkPolicy.isStepStall(walkStreak, delta, stepSensor() != null, stepPermitted())
        val since = if (lastStepReregAt > 0) now - lastStepReregAt else Long.MAX_VALUE
        if (WalkPolicy.shouldReregister(stall, since)) {
            lastStepReregAt = now; stepStalls++
            Log.w(TAG, "🚶 走了 $walkStreak 分鐘計步器沒動（step_total=$stepTotal）—— 重註冊")
            write("step_stall") {
                put("walk_min", walkStreak); put("step_total", stepTotal)
                put("step_age_s", if (stepAt > 0) (now - stepAt) / 1000 else -1); put("n", stepStalls)
            }
            runCatching { sensorMgr.unregisterListener(stepListener) }
            runCatching { registerSteps() }
        }
        runCatching { phoneLeftCheck() }
    }

    // ── Wi-Fi 卡住（判斷在 WifiStuckPolicy，純函式有測試）──
    private var wifiSeenAt = 0L
    private var wifiCycles = 0
    private var wifiLastCycleAt = 0L
    private var wifiNotified = false
    private var wifiStuckEpisodes = 0

    private fun wifiStuckTick(now: Long) {
        if (onWifi()) {
            if (wifiCycles > 0 || wifiNotified) write("wifi_stuck") { put("ok", true); put("cycles", wifiCycles); put("notified", wifiNotified) }
            wifiSeenAt = now; wifiCycles = 0; wifiNotified = false; wifiLastCycleAt = 0L
            return
        }
        val radioOn = runCatching { getSystemService(android.net.wifi.WifiManager::class.java).isWifiEnabled }.getOrDefault(false)
        val noWifiFor = now - (if (wifiSeenAt > 0) wifiSeenAt else sdkStartAt)
        val stuck = WifiStuckPolicy.isStuck(radioOn, WifiKeeper.remembered(this), false, noWifiFor)
        val (_, charging) = battery()
        val since = if (wifiLastCycleAt > 0) now - wifiLastCycleAt else Long.MAX_VALUE
        when (WifiStuckPolicy.decide(stuck, charging, wifiCycles, since, wifiNotified)) {
            WifiStuckPolicy.Act.CYCLE -> {
                if (wifiCycles == 0) wifiStuckEpisodes++
                wifiCycles++; wifiLastCycleAt = now
                Log.w(TAG, "📶 Wi-Fi 開著卻 ${noWifiFor / 60000} 分鐘沒連上 —— 放掉再要（第 $wifiCycles 次）")
                write("wifi_stuck") { put("act", "cycle"); put("n", wifiCycles); put("no_wifi_min", noWifiFor / 60000) }
                WifiKeeper.pauseForBluetooth(this, WifiStuckPolicy.CYCLE_PAUSE_MS)
            }
            WifiStuckPolicy.Act.NOTIFY -> {
                if (wifiCycles == 0) wifiStuckEpisodes++
                wifiNotified = true
                Log.w(TAG, "📶 Wi-Fi ${noWifiFor / 60000} 分鐘沒連上（充電中＝${charging}）—— 發一則安靜的通知")
                write("wifi_stuck") { put("act", "notify"); put("charging", charging); put("no_wifi_min", noWifiFor / 60000) }
                notifyWifiStuck(noWifiFor)
            }
            WifiStuckPolicy.Act.NONE -> Unit
        }
    }

    private fun notifyWifiStuck(noWifiFor: Long) = runCatching {
        val nm = getSystemService(NotificationManager::class.java)
        // 安靜：IMPORTANCE_LOW＝不響、不震、不跳出來。放著充電時最常發生，那時人多半在睡，不能吵醒。
        nm.createNotificationChannel(NotificationChannel("wifi_stuck", "Wi-Fi 卡住", NotificationManager.IMPORTANCE_LOW))
        val open = PendingIntent.getActivity(this, 7106,
            Intent(android.provider.Settings.ACTION_WIFI_SETTINGS).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK),
            PendingIntent.FLAG_IMMUTABLE)
        nm.notify(7106, androidx.core.app.NotificationCompat.Builder(this, "wifi_stuck")
            .setSmallIcon(R.drawable.ic_bridge)
            .setContentTitle("📶 Wi-Fi 好像卡住了")
            .setContentText("錶 ${noWifiFor / 60000} 分鐘沒連上 Wi-Fi。如果這裡平常連得到，把 Wi-Fi 關掉再打開。")
            .setStyle(androidx.core.app.NotificationCompat.BigTextStyle()
                .bigText("錶 ${noWifiFor / 60000} 分鐘沒連上 Wi-Fi。如果這裡平常連得到，把 Wi-Fi 關掉再打開一次，多半就會好。點這裡直接到 Wi-Fi 設定。"))
            .setContentIntent(open).setAutoCancel(true).setSilent(true).build())
    }

    private fun onWifi(): Boolean = runCatching {
        val cm = getSystemService(android.net.ConnectivityManager::class.java)
        cm.allNetworks.any { n ->
            cm.getNetworkCapabilities(n)?.hasTransport(android.net.NetworkCapabilities.TRANSPORT_WIFI) == true
        }
    }.getOrDefault(false)

    private fun phoneLeftCheck() {
        // isNearby＝藍牙直連。LTE 版的錶走雲端也可能顯示「連著」→ 只認 nearby。
        com.google.android.gms.wearable.Wearable.getNodeClient(this).connectedNodes.addOnSuccessListener { nodes ->
            val now = System.currentTimeMillis()
            val near = nodes.any { it.isNearby }
            phoneNearby = near
            if (near) { phoneAwaySince = 0L; phoneAlerted = false; return@addOnSuccessListener }
            if (phoneAwaySince == 0L) phoneAwaySince = now
            val (_, charging) = battery()
            val worn = wearState(charging) != ONBODY_OFF
            val away = now - phoneAwaySince
            if (WalkPolicy.shouldAlertPhoneLeft(away, recentWalk.count { it }, onWifi(), worn, charging, phoneAlerted)) {
                phoneAlerted = true; phoneAlerts++
                alertPhoneLeft(away)
            }
        }
    }

    private fun alertPhoneLeft(awayMs: Long) {
        Log.w(TAG, "📱 手機沒帶？藍牙斷了 ${awayMs / 1000} 秒、在走路、沒連 Wi-Fi")
        write("phone_left") { put("away_s", awayMs / 1000); put("walk3", recentWalk.count { it }) }
        runCatching {   // 強震，走鬧鐘類別（勿擾不擋，見 Buzzer）
            Buzzer.vibrate(getSystemService(android.os.Vibrator::class.java),
                android.os.VibrationEffect.createWaveform(SayPolicy.WAKE_PATTERN, -1), alarm = true)
        }
        runCatching {   // 跟「阿寶說」同一張卡；wake=true 讓安靜模式也照樣亮
            startActivity(Intent(this, SayCardActivity::class.java)
                .putExtra("text", "📱 手機沒帶？\n錶跟手機斷線 ${awayMs / 60000} 分鐘了")
                .putExtra("spoken", false).putExtra("ask", false).putExtra("wake", true)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP))
        }.onFailure { Log.w(TAG, "📱 卡片開不了", it) }
    }

    override fun onDestroy() {
        super.onDestroy()
        runCatching { sensorMgr.unregisterListener(stepListener) }
        sdkGuard.removeCallbacksAndMessages(null)   // 也會取消還沒做的徹底重連第二步
        releaseHardWake()
        if (live === this) live = null
        write("service_stop") { put("hr_count", hrCount) }
        JsonlBuffer.flush()   // 服務停之前把攢著的寫完
        runCatching {
            measureClient.unregisterMeasureCallbackAsync(DataType.HEART_RATE_BPM, callback)
        }
        samsung.stop()
        motion.stop()
        env.stop()
        SamsungSensors.onRecord = null
        SamsungSensors.onTemp = null
        SamsungSensors.probeStatus = null
        runCatching { unregisterReceiver(recControl) }
        recorder.stop()
        runCatching { sendPool.shutdownNow() }
    }

    override fun onBind(intent: Intent?): IBinder? = null

    // ── 常駐通知 ────────────────────────────────────────────────
    // 這個不是裝飾。系統就是看到它才知道「這個 app 在做正事」，
    // 才不會在螢幕暗掉時把它凍結。拿掉它整支服務就失去意義。
    private fun notification(): Notification {
        val nm = getSystemService(NotificationManager::class.java)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            nm.createNotificationChannel(
                NotificationChannel(CHANNEL, "生理資料收集",
                    NotificationManager.IMPORTANCE_LOW)
            )
        }
        val tap = PendingIntent.getActivity(
            // 錶面下方那顆「進行中」圖示：點一下就「跟阿寶說」，等於錶面上直接叫阿寶的按鈕。拿不掉：拿掉系統會凍住收集。
            this, 0, Intent(this, TalkActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK),
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )

        val builder = androidx.core.app.NotificationCompat.Builder(this, CHANNEL)
            .setContentTitle("阿寶在收資料")
            .setContentText("心率、皮膚溫度、心跳間隔")
            .setSmallIcon(R.drawable.ic_talk)
            .setContentIntent(tap)
            .setOngoing(true)
            // ★ 這一行是關鍵。Wear OS 看到 CATEGORY_WORKOUT 才知道
            //   「這是健康量測，別在螢幕暗掉時凍結它」。
            //   一般的通知沒有這個待遇（實測：光是前景服務會被凍）。
            .setCategory(androidx.core.app.NotificationCompat.CATEGORY_WORKOUT)
            .setPriority(androidx.core.app.NotificationCompat.PRIORITY_LOW)

        // 再向系統註冊成「進行中的活動」——這是 Wear OS 專屬的東西，
        // 讓它出現在錶面上，也讓系統把它當成使用者正在進行的事。
        androidx.wear.ongoing.OngoingActivity.Builder(this, NOTIF_ID, builder)
            // 圖示用小腳印（ic_blank），錶面上已經有麥克風按鈕的話才不會撞在一起。
            // 要換成紫色麥克風：改回 R.drawable.ic_talk。
            .setStaticIcon(R.drawable.ic_blank)
            .setTouchIntent(tap)
            .setStatus(
                androidx.wear.ongoing.Status.Builder()
                    .addTemplate("收集生理資料中").build()
            )
            .build()
            .apply(this)

        return builder.build()
    }

    companion object {
        /** 正在跑的那一個（Diag.kt 讀狀態用）；沒在跑＝null。 */
        @Volatile var live: CollectorService? = null

        /** 一次醒來最多送幾塊。4 × 180 KB ≈ 720 KB，藍牙吃得消。 */
        private const val SEND_CHUNKS_PER_WAKE = 4

        /** 平常多久記一筆心率。 */
        private const val HR_EVERY_MS = 60_000L
        /** 跟上一筆差幾下就算「有事」，立刻記。靜息時分鐘間的正常起伏約 2–5 下。 */
        private const val HR_JUMP_BPM = 10
        /** 就算一直在跳，也最快五秒一筆 —— 免得運動時又變回一秒一筆。 */
        private const val HR_JUMP_MIN_GAP_MS = 5_000L

        const val TAG = "WatchBridge"

        const val ONBODY_ON = "on"
        const val ONBODY_OFF = "off"
        const val ONBODY_UNKNOWN = "unknown"

        /** 裝置沒在講話，但脈搏還在 —— **比 unknown 強得多，比 on 弱**。 */
        const val ONBODY_INFERRED_ON = "inferred_on"

        /**
         * 脈搏多久內算「還在」。
         *
         * 第一版是 5 分鐘。但人睡著之後，三星會自己把量測間隔拉長（實測一晚：中位將近 6 分鐘、
         * **最長 19.9 分鐘**，超過 5 分鐘的佔 59%），5 分鐘的窗口有一大半時間不成立 →
         * 掉回 unknown，而夜裡正是最需要判斷的時段。
         *
         * 25 分鐘 ≈ 實測最大間隔 20 分鐘 × 1.25 的餘裕。
         * 代價是「脫下來之後最多還會撐 25 分鐘才轉 unknown」——
         * 可以接受，因為真的脫下來時 availability 會主動發 OFF_BODY 事件，
         * 那條路比脈搏更快。
         *
         * ⚠️ 這個數字只用**一支錶、一個晚上**校過，換人、換錶要重新量一次，不要直接沿用。
         */
        const val PULSE_FRESH_MS = 25 * 60_000L

        /**
         * 「在不在手上」的判斷多久算過期。
         *
         * availability 事件是狀態改變時才送，不是定期送 ——
         * 所以久沒更新有兩種可能：狀態真的沒變，或者**那條通道死了**。
         * 分不出來的時候要說「不知道」，不能沿用一個很舊的判斷。
         *
         * 為什麼是一小時，不是 15 分鐘：穩定戴著好幾小時不會有任何事件，
         * 15 分鐘的時鐘一走完就宣告 unknown，實測 83.8% 的一天都變成「不知道」。
         * 脈搏現在另外獨立算（見 wearState），所以會掉到 unknown 的真正意思是：
         * **一小時內沒有狀態變化、近期也完全量不到脈搏** —— 那才真的該說不知道。
         */
        const val ONBODY_STALE_MS = 60 * 60_000L

        /**
         * availability 說「沒戴」之後，**無條件相信它多久**。
         *
         * 之所以不是 ONBODY_STALE_MS 那個一小時：實測發現 OFF_BODY 會準時發，
         * 但**戴回來時對應的 AVAILABLE 不會發**（只發 ACQUIRING）。
         * 一小時的信任期等於「脫下來一次就聾一小時」。
         */
        const val ONBODY_OFF_TRUST_MS = 3 * 60_000L

        /**
         * 心率斷多久算「感測器死了」。
         *
         * ## ⚠ 為什麼是 15 分鐘，不是 4 分鐘
         *
         * 第一版寫「三星正常是每秒一筆，斷 4 分鐘一定不對」——**那句話是錯的。**
         * 三星確實在有互動時每秒一筆，但安靜下來之後會退回**每 10 分鐘量一次**。
         *
         * 九天資料的空檔分佈，每一天都長一樣：
         * ```
         *   中位數     1~4 秒
         *   90 百分位  58~391 秒
         *   99 百分位  **585~610 秒**   ← 每一天都卡在 600 秒
         * ```
         * **600 秒不是故障，是三星的省電量測週期。**
         *
         * 用 4 分鐘當門檻的後果，有一次兩個半小時全都記了下來：
         * 踢了 18 次，而**每一次「斷掉的秒數 + 踢完再等的秒數」都在 600 秒上下**：
         * ```
         *   斷 253 + 等 170 = 423
         *   斷 254 + 等 343 = 597
         *   斷 554 + 等  47 = 601
         *   斷 561 + 等  44 = 605      中位數 589 秒
         * ```
         * **踢不踢，心率都在第 10 分鐘回來。那 18 次全是白踢。**
         * 代價是耗電從平常的每小時 2.4~3.4% 變成 **7.1%** —— 續航從 30~40 小時掉到 14 小時。
         *
         * 這是「把正常行為當成故障」的教科書案例：
         * **下門檻之前，要先量那件事本來長什麼樣子。**
         *
         * 15 分鐘 = 自然週期 600 秒 + 一半的餘裕。重裝後感測器真的死掉那種
         * （實測遇過：完全沒有資料、而且 pulse_age=-1 代表根本沒醒過）照樣抓得到。
         */
        const val SENSOR_DEAD_MS = 15 * 60_000L

        /**
         * 一般情況下兩次踢之間的間隔。
         * 也不要設太密：真的死掉的話 15 分鐘踢一次夠了，
         * **踢得密不會讓它活過來，只會讓電更快沒。**
         */
        const val KICK_COOLDOWN_MS = 15 * 60_000L

        /**
         * 溫度多久沒更新就主動去要一筆。
         * 設 5 分鐘：比 CONTINUOUS 的自然間隔（中位 8~52 分）短，
         * 但又不會在它剛送完一批之後馬上又去吵它。
         */
        const val TEMP_ASK_AFTER_MS = 5 * 60_000L

        /**
         * 兩次主動要溫度之間至少隔多久。
         * ⚠ 隨選型會霸佔感測器（血氧那次把連續型全餓死，見 SamsungSensors），
         * 所以寧可少要幾次。
         */
        const val TEMP_ASK_COOLDOWN_MS = 5 * 60_000L

        /** 裝置明確說沒戴時的間隔 —— 多半真的沒戴，不用一直踢。 */
        const val KICK_COOLDOWN_OFF_MS = 20 * 60_000L

        /**
         * 溫度多久之內算數。
         *
         * 為什麼是 45 分鐘，不是 10 分鐘：量過之後才知道，戴著時的批次空檔中位數 8~52 分鐘、
         * 90 百分位約一小時，10 分鐘的窗只涵蓋得到少數情況。
         *
         * 45 分鐘會用到比較舊的溫度，但它現在只當**否決票** ——
         * 而「45 分鐘前明顯不在手上」本身就是很強的證據，不會因為舊而變假。
         */
        const val TEMP_FRESH_MS = 45 * 60_000L

        /**
         * 溫差門檻。**主訊號是溫差，不是絕對皮膚溫。**
         *
         * 絕對皮膚溫整天跟著環境跑，待在冷氣很強的地方，戴著錶也會低到像沒戴。
         * 溫差不太跟著跑，因為環境同時影響皮膚感測器跟錶身，會互相抵銷。
         * （現在的判斷沒有用到它：溫度從「必要票」改成「否決票」了，見 wearState。留著當參考。）
         */
        const val DELTA_WORN = 0.15

        /**
         * 溫差低到這個程度就是**明確不在手上** —— 這是否決票的門檻。
         *
         * ## ⚠ 為什麼放到 -1.5 這麼寬
         *
         * 第一版是 -0.3。而「剛充完電就戴上」的時候，錶身是熱的、手腕還沒把皮膚感測器暖起來，
         * 溫差是很大的負值 —— 舊規則會說「沒戴」，人明明戴著。
         * **那正是每天最常做的動作**，而溫度規則在那個時刻是反的。
         *
         * 拿九天的紀錄比過兩個門檻：
         * ```
         *   -0.3：誤殺戴著的 0.90%   抓到沒戴的 37.0%
         *   -1.5：誤殺戴著的 0.09%   抓到沒戴的 33.1%   ← 誤殺少十倍，只少抓 4 個百分點
         * ```
         * **兩種錯的代價不對稱**（誤判沒戴 = 警報關掉），所以選 -1.5。
         *
         * ⚠ 另外注意：確定沒戴的時候，溫差的中位數其實也是小小的正值 ——
         *   **溫度本來就只在尾巴那一段有鑑別力**，它是否決票不是必要票，原因就是這個。
         */
        const val DELTA_OFF = -1.5

        /**
         * 離開充電座之後多久之內，**不採信溫度的否決票**。
         *
         * 充電會把錶身加熱，而手腕要十幾分鐘才把皮膚感測器暖回來。
         * 這段期間溫差是**強烈負值卻戴著**，
         * 拿它去否決，等於在最常戴上錶的時刻把系統弄瞎。實測大約 15 分鐘，溫差才轉正。
         */
        const val AFTER_CHARGE_BLIND_MS = 15 * 60_000L
        private const val CHANNEL = "collector"
        private const val NOTIF_ID = 1

        fun start(ctx: Context) {
            ctx.startForegroundService(Intent(ctx, CollectorService::class.java))
        }

        /** adb 演練心率「徹底重連」（見 recControl 與 startHardReconnect）。 */
        const val ACTION_HR_HARD_DRILL = "com.example.watchbridge.HR_HARD_DRILL"

        // ── Diag hard_restart 用 ──
        const val ACTION_RESTARTED = "com.example.watchbridge.HARD_RESTARTED"
        private const val RESTART_REQ = 7120
        /** 先讓 Diag 把回覆送出去，再結束行程。 */
        const val HARD_RESTART_KILL_MS = 3_000L
        /** 鬧鐘在結束行程**之後**才響，確保響的時候叫起來的是新行程。 */
        const val HARD_RESTART_ALARM_MS = 8_000L

        /**
         * 排一個鬧鐘把本服務叫回來（PendingIntent 直接開前景服務）。
         * 有精確鬧鐘權限（Manifest 有 SCHEDULE_EXACT_ALARM／USE_EXACT_ALARM）就用精確的 —— 精確鬧鐘響時系統允許背景開前景服務；
         * 沒有就退回 setAndAllowWhileIdle（可能晚到，也可能被背景限制擋；那時靠 START_STICKY 與 SendAlarm）。
         * 回 true＝排上了精確鬧鐘。
         */
        fun scheduleRestart(ctx: Context, delayMs: Long): Boolean = runCatching {
            val am = ctx.getSystemService(android.app.AlarmManager::class.java)
            val pi = PendingIntent.getForegroundService(
                ctx, RESTART_REQ,
                Intent(ctx, CollectorService::class.java).setAction(ACTION_RESTARTED),
                PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE,
            )
            val at = System.currentTimeMillis() + delayMs
            if (Build.VERSION.SDK_INT < Build.VERSION_CODES.S || am.canScheduleExactAlarms()) {
                am.setExactAndAllowWhileIdle(android.app.AlarmManager.RTC_WAKEUP, at, pi)
                true
            } else {
                am.setAndAllowWhileIdle(android.app.AlarmManager.RTC_WAKEUP, at, pi)
                false
            }
        }.getOrElse { Log.e(TAG, "hard_restart 排不了鬧鐘", it); false }
    }
}

/**
 * 寫檔緩衝。以前每一筆紀錄都「開檔→寫一行→關檔」，一分鐘 70 多次（心率、心跳間隔一筆一筆來）。
 * 現在攢著，15 秒或 16 KB 寫一次；傳送（WearSender.sendOnce）與服務停止前一定先 flush，送出去的永遠是完整的。
 * 代價：app 被殺的那一刻最多丟 15 秒資料；換到的是少幾千次 flash 寫入與 CPU 喚醒。
 */
object JsonlBuffer {
    private val buf = StringBuilder()
    private var file: java.io.File? = null
    private val h = android.os.Handler(android.os.Looper.getMainLooper())
    private val tick = Runnable { flush() }
    private var pending = false   // 計時器排了就不再重設（每筆都重設的話，心率一兩秒一筆，永遠等不到 15 秒）

    @Synchronized
    fun append(f: java.io.File, line: String) {
        if (file != null && file != f) flushLocked()   // 跨日換檔：先把前一天的寫完
        file = f
        buf.append(line).append(10.toChar())
        if (buf.length > 16_000) flushLocked()
        else if (!pending) { pending = true; h.postDelayed(tick, 15_000) }
    }

    @Synchronized
    fun flush() = flushLocked()

    private fun flushLocked() {
        pending = false; h.removeCallbacks(tick)
        val f = file ?: return
        if (buf.isEmpty()) return
        runCatching { f.appendText(buf.toString()) }.onFailure { android.util.Log.e("WatchBridge", "緩衝寫檔失敗", it) }
        buf.setLength(0)
    }
}
