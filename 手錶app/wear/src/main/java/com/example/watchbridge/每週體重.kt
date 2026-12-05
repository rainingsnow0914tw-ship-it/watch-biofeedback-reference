package com.example.watchbridge

import android.app.NotificationChannel
import android.app.NotificationManager
import android.content.Context
import android.os.VibrationAttributes
import android.os.VibrationEffect
import android.os.Vibrator
import android.util.Log
import androidx.core.app.NotificationCompat
import java.util.Calendar


object 每週體重 {

    private const val TAG = "每週體重"
    private const val PREFS = "weekly_weight"
    private const val CHANNEL = "gentle_reminders"

    
    private const val 戴上多久MS = 20 * 60 * 1000L
    /** 脈搏斷多久算「脫下來了」，戴上的計時要重來。 */
    private const val 斷線算脫下MS = 5 * 60 * 1000L

    
    private val 量體重的日子 = setOf(Calendar.MONDAY, Calendar.TUESDAY)

    
    private const val 最早 = 9
    private const val 最晚 = 22

    private fun 這週(now: Long): Int = Calendar.getInstance().run {
        timeInMillis = now
        // ⚠ 用 weekYear 不用 YEAR：12/31 可能屬於「明年第 1 週」，
        //   用 YEAR 會算成「今年第 1 週」＝跟一月初撞號，吃掉一次提醒。
        // ✅ 週一、週二一定同週：不管 firstDayOfWeek 是週日（zh_TW 預設）還是週一，
        //    這兩天都落在同一個 WEEK_OF_YEAR，所以「週二補提醒」不會變成第二次。
        weekYear * 100 + get(Calendar.WEEK_OF_YEAR)
    }

    /**
     * 每分鐘被收集器呼叫一次。**任何例外都在這裡吃掉** ——
     * 提醒壞掉，絕對不能拖垮資料收集。
     */
    fun 檢查(ctx: Context, lastPulseAt: Long, now: Long = System.currentTimeMillis()) {
        runCatching {
            val p = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE)

            // ① 追蹤「連續戴著」從什麼時候開始
            val 戴著 = lastPulseAt > 0 && now - lastPulseAt <= 斷線算脫下MS
            var 起點 = p.getLong("worn_since", 0L)
            if (!戴著) {
                if (起點 != 0L) p.edit().putLong("worn_since", 0L).apply()
                return
            }
            if (起點 == 0L) {
                起點 = now
                p.edit().putLong("worn_since", now).apply()
            }

            // ② 條件：週一或週二、白天、戴滿 20 分鐘、這週還沒提醒也還沒量
            val cal = Calendar.getInstance().apply { timeInMillis = now }
            if (cal.get(Calendar.DAY_OF_WEEK) !in 量體重的日子) return
            val 時 = cal.get(Calendar.HOUR_OF_DAY)
            if (時 < 最早 || 時 >= 最晚) return
            if (now - 起點 < 戴上多久MS) return
            if (p.getInt("done_week", 0) == 這週(now)) return

            // ③ 提醒 —— 先記下來再震，避免同一分鐘被叫兩次而震兩次
            p.edit().putInt("done_week", 這週(now)).apply()
            點兩下(ctx)
            通知(ctx)
            Log.i(TAG, "體重提醒已送出（週${cal.get(Calendar.DAY_OF_WEEK)}、${時} 點）")
        }.onFailure { Log.w(TAG, "提醒檢查失敗（不影響收集）：${it.message}") }
    }

    
    fun 記下已量(ctx: Context) {
        runCatching {
            ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit()
                .putInt("done_week", 這週(System.currentTimeMillis())).apply()
        }
    }

    /**
     * 輕輕點兩下。刻意跟警報每一個面向都不一樣：
     * 強度（約一半）、長度（短）、類別（NOTIFICATION 不是 ALARM）。
     */
    private fun 點兩下(ctx: Context) {
        val v = ctx.getSystemService(Vibrator::class.java) ?: return
        if (!v.hasVibrator()) return
        val timings = longArrayOf(0, 90, 140, 90)
        val amps = intArrayOf(0, 120, 0, 120)
        val effect = if (v.hasAmplitudeControl())
            VibrationEffect.createWaveform(timings, amps, -1)
        else VibrationEffect.createWaveform(timings, -1)
        v.vibrate(
            effect,
            VibrationAttributes.createForUsage(VibrationAttributes.USAGE_NOTIFICATION)
        )
    }

    
    private fun 通知(ctx: Context) {
        val nm = ctx.getSystemService(NotificationManager::class.java) ?: return
        nm.createNotificationChannel(
            NotificationChannel(CHANNEL, "溫和提醒", NotificationManager.IMPORTANCE_DEFAULT)
                .apply {
                    description = "運動、體重之類的小提醒。跟警報完全分開。"
                    enableVibration(false)   // 震動我們自己來，不要疊兩次
                }
        )
        nm.notify(
            4201,
            NotificationCompat.Builder(ctx, CHANNEL)
                .setSmallIcon(android.R.drawable.ic_dialog_info)
                .setContentTitle("⚖️ 這週量一次體重")
                .setContentText("上完廁所、吃東西前量一次，量完按「體重」或錄音告訴阿寶")
                .setAutoCancel(true)
                .build()
        )
    }

    
    fun 測試(ctx: Context) {
        runCatching { 點兩下(ctx); 通知(ctx) }
            .onFailure { Log.w(TAG, "測試失敗：${it.message}") }
    }
}

/** `adb shell am broadcast -a com.example.watchbridge.TEST_WEIGHT -p com.example.watchbridge` */
class 體重提醒測試 : android.content.BroadcastReceiver() {
    override fun onReceive(ctx: Context, intent: android.content.Intent) {
        每週體重.測試(ctx)
    }
}
