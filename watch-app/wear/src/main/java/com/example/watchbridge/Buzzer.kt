package com.example.watchbridge

import android.content.Context
import android.media.AudioAttributes
import android.os.Build
import android.os.VibrationAttributes
import android.os.VibrationEffect
import android.os.Vibrator
import android.util.Log

/**
 * 震動 —— 警報最可靠的輸出通道（錶常常是靜音的）。
 *
 * 獨立成一支，是為了讓它**可以被單獨觸發、單獨驗證**，不必經過任何畫面（廣播 ACTION 就能測）。
 * 三個踩過的坑，每一個都會讓警報變成啞的：
 *   一、manifest 忘了宣告 VIBRATE，而呼叫包在 runCatching 裡 —— 安靜地失敗，程式照樣說「已震動」。
 *   二、測試走的路跟真的不一樣：用廣播測，繞過了呼叫震動的那個畫面，所以「測過了」是假的。
 *   三、強度用了預設值。DEFAULT_AMPLITUDE 是「有東西來了」的觸覺提示，不是「現在必須醒過來」。
 *
 * ## 節奏參考的是醫療警報標準
 * IEC 60601-1-8（醫療電氣設備的警報）：高優先級是 10 個等長脈衝、3-2-3-2 分組，之後接一段較長的間隔。
 * 不對稱的分組在知覺上比等間隔更「急」，而且數得出來；它也刻意跟任何日常提示音都不像。
 *
 * ⚠️ **但那個標準是給「聲音」訂的，不是給震動。** 實際的毫秒數標準要付費才查得到，觸覺的門檻也跟聽覺不同，
 *    所以下面的數字**是照那個節奏結構推的，不是照標準抄的** —— 最後要由戴的人的手決定。
 */
object Buzzer {

    const val ACTION = "com.example.watchbridge.VIBE"

    /** 警報一律用最大強度。這不是提示音，是要把人叫起來。 */
    private const val MAX = 255

    /**
     * 可以試的節奏。每一組是（時間陣列，強度陣列）。
     * 時間是 [停, 震, 停, 震, …]，強度對應每一段（0 = 停）。
     */
    val PATTERNS: Map<String, Pair<LongArray, IntArray>> = mapOf(

        // ── ★ T-3：國際火警疏散訊號 ★ ───────────────────────
        //
        // 一般鈴聲再大聲，聽的人也只會覺得「有人的手機在響」；要讓旁邊的人停下來看，
        // 得用大家從小就學過「聽到要動作」的那個節奏。
        //
        // 規格（ISO 8201 / NFPA 72 / ANSI S3.41）：
        //     0.5 秒響　0.5 秒停　×3　→　停 1.5 秒　→　重複
        //
        // 為什麼一定要用這個而不是自己編：
        //   · 這個節奏在法規上**專屬於火警疏散**，不准拿來當別的提示音 ——
        //     所以沒有人會把它誤認成一般通知
        //   · 全世界的人從小被訓練成聽到它就要動作
        //   · 「三下 + 長停」的分組讓人數得出來（第一版每一下都太短，連在一起，數不出是幾下）
        //
        // 這裡放三個循環（約 13 秒）。真正的火警規定至少響 180 秒，
        // 但那是階梯層要決定的事，不是這一支。
        "t3" to (
            longArrayOf(
                0,
                500, 500, 500, 500, 500,   // 嘟 嘟 嘟
                1500,                       // 長停
                500, 500, 500, 500, 500,
                1500,
                500, 500, 500, 500, 500,
                1500,
            ) to intArrayOf(
                0,
                MAX, 0, MAX, 0, MAX,
                0,
                MAX, 0, MAX, 0, MAX,
                0,
                MAX, 0, MAX, 0, MAX,
                0,
            )
        ),

        // ── 基準：一下很長的 ─────────────────────────────────
        // 一下最長的震動：用來確認這支錶「最大強度到底有多強」，不是最終節奏。
        "long" to (longArrayOf(0, 2000) to intArrayOf(0, MAX)),

        // ── IEC 60601-1-8 高優先級：3-2-3-2 ──────────────────
        // 噠噠噠（停）噠噠　　（長停）　噠噠噠（停）噠噠
        // 這是醫療設備「立即危及生命」等級的節奏。
        "medical_high" to (
            longArrayOf(
                0,
                200, 100, 200, 100, 200,   // 噠噠噠
                350,                        // 組內停頓
                200, 100, 200,              // 噠噠
                800,                        // 兩組之間
                200, 100, 200, 100, 200,
                350,
                200, 100, 200,
            ) to intArrayOf(
                0,
                MAX, 0, MAX, 0, MAX,
                0,
                MAX, 0, MAX,
                0,
                MAX, 0, MAX, 0, MAX,
                0,
                MAX, 0, MAX,
            )
        ),

        // ── 救護車那種：長—短交替、越來越急 ────────────────
        // 它的特徵是**變化**而不是重複 —— 人對「一直在變的東西」比對「規律的東西」更難忽略。
        "siren" to (
            longArrayOf(
                0,
                900, 200, 600, 200, 400, 150, 300, 150, 250, 150, 250, 150, 250,
            ) to intArrayOf(
                0,
                MAX, 0, MAX, 0, MAX, 0, MAX, 0, MAX, 0, MAX, 0, MAX,
            )
        ),

        // ── 三下，長而分明 ───────────────────────────────────
        // 震三下，但每一下拉長到數得出來。第一版 60 毫秒 × 3，太短了，數不出是幾下。
        "triple_long" to (
            longArrayOf(0, 700, 400, 700, 400, 700) to
                intArrayOf(0, MAX, 0, MAX, 0, MAX)
        ),

        // ── ★ 目前警報用的：急促的短連發 ★ ─────────────────
        // 4 下 → 停 → 5 下 → 停，兩輪。
        //
        // 特徵是**急促的短連發**，不是一下長的。
        // 「嘟」很短、間隔更短，所以聽起來（摸起來）像機關槍而不是像敲門。
        // 這跟 IEC 60601-1-8 的 3-2 分組是同一個道理：
        // **不規則的分組讓人數得出來、而且像「有事」不像「有通知」。**
        "burst" to (
            longArrayOf(
                0,
                120, 80, 120, 80, 120, 80, 120,       // 嘟嘟嘟嘟（4）
                600,                                   // 暫停一下
                120, 80, 120, 80, 120, 80, 120, 80, 120,  // 嘟嘟嘟嘟嘟（5）
                600,
                120, 80, 120, 80, 120, 80, 120,
                600,
                120, 80, 120, 80, 120, 80, 120, 80, 120,
            ) to intArrayOf(
                0,
                MAX, 0, MAX, 0, MAX, 0, MAX,
                0,
                MAX, 0, MAX, 0, MAX, 0, MAX, 0, MAX,
                0,
                MAX, 0, MAX, 0, MAX, 0, MAX,
                0,
                MAX, 0, MAX, 0, MAX, 0, MAX, 0, MAX,
            )
        ),

        // 同上但每一下更長 —— 如果 120 毫秒還是太輕微就試這個
        "burst_strong" to (
            longArrayOf(
                0,
                250, 120, 250, 120, 250, 120, 250,
                700,
                250, 120, 250, 120, 250, 120, 250, 120, 250,
                700,
                250, 120, 250, 120, 250, 120, 250,
            ) to intArrayOf(
                0,
                MAX, 0, MAX, 0, MAX, 0, MAX,
                0,
                MAX, 0, MAX, 0, MAX, 0, MAX, 0, MAX,
                0,
                MAX, 0, MAX, 0, MAX, 0, MAX,
            )
        ),

        // ── 對照組：原本記一筆用的那個短震 ───────────────────
        // 留著是為了直接比出預設強度有多弱。
        "tick" to (longArrayOf(0, 60) to intArrayOf(0, VibrationEffect.DEFAULT_AMPLITUDE)),
    )

    /** 震一個節奏。回傳有沒有真的送出去。 */
    fun buzz(ctx: Context, pattern: String): Boolean {
        val (timings, amps) = PATTERNS[pattern] ?: PATTERNS["medical_high"]!!
        return runCatching {
            val v = ctx.getSystemService(Vibrator::class.java)
            if (!v.hasVibrator()) {
                Log.e(TAG, "這台裝置沒有震動器"); return false
            }
            // ⚠ 有沒有強度控制要問裝置，不要假設。
            //   沒有的話 createWaveform 帶 amplitudes 會被忽略或丟例外，
            //   那就退回只帶時間的版本（系統會用預設強度）。
            val effect = if (v.hasAmplitudeControl()) {
                VibrationEffect.createWaveform(timings, amps, -1)
            } else {
                Log.w(TAG, "這台錶沒有強度控制，只能用預設強度")
                VibrationEffect.createWaveform(timings, -1)
            }
            // ⚠ 一定要帶 USAGE_ALARM。
            //
            //   不帶的話系統把它歸成 **TOUCH（點按回饋）** ——
            //   那是所有震動類別裡強度最低的一級，設計用途是「按鈕有反應」，
            //   不是「現在必須醒過來」。
            //
            //   實測時振幅已經是 255（硬體支援 AMPLITUDE_CONTROL），戴著的感覺卻還是普通：
            //   卡住的是**類別**不是數值，系統日誌寫著 `mUsage=TOUCH`。
            //
            //   USAGE_ALARM 另外兩個好處：
            //     · 走鬧鐘的強度設定（通常比觸覺回饋高一級）
            //     · 勿擾模式底下不會被靜音（鬧鐘本來就該吵醒人）
            vibrate(v, effect, alarm = true)
            Log.i(TAG, "震動 $pattern（${timings.size} 段，USAGE_ALARM，強度控制=${v.hasAmplitudeControl()}）")
            true
        }.onFailure { Log.e(TAG, "震不出來（$pattern）", it) }.getOrDefault(false)
    }

    /**
     * 帶著用途去震：alarm＝鬧鐘等級（要叫醒人），不然就是一般通知。整個 App 只有這裡碰系統的那兩種寫法。
     *
     * 為什麼要兩條路：VibrationAttributes 這種寫法 Android 13（API 33）才有，而這個 App 寫明 Android 11 就能裝。
     * 舊系統的錶一呼叫就丟例外，外面的 runCatching 又把它吞掉，結果是該叫醒人的時候完全不震，也沒有錯誤訊息。
     * 舊系統改走 AudioAttributes，意思一樣。⚠ 這條路編得過，還沒有在 Android 13 以前的錶上試過。
     */
    @Suppress("DEPRECATION")
    fun vibrate(v: Vibrator, effect: VibrationEffect, alarm: Boolean) {
        if (Build.VERSION.SDK_INT >= 33) {
            v.vibrate(effect, VibrationAttributes.createForUsage(
                if (alarm) VibrationAttributes.USAGE_ALARM else VibrationAttributes.USAGE_NOTIFICATION))
        } else {
            v.vibrate(effect, AudioAttributes.Builder()
                .setUsage(if (alarm) AudioAttributes.USAGE_ALARM else AudioAttributes.USAGE_NOTIFICATION).build())
        }
    }

    fun stop(ctx: Context) {
        runCatching { ctx.getSystemService(Vibrator::class.java).cancel() }
    }

    const val TAG = "WatchBridge"
}
