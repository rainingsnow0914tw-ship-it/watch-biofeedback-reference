package com.example.watchbridge.phone

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.util.Log
import com.google.android.gms.location.ActivityTransition
import com.google.android.gms.location.ActivityTransitionResult

/**
 * 活動辨識的收件匣：Google Play 服務在「靜止變走路」「上了車」這類**轉換**發生時，才送一次 intent 過來。
 * 這裡只把它翻成一行 {kind:"activity", state:"walking"} 寫進手機情境紀錄，判斷交給電腦端；不通知、不震。
 */
class ActivityReceiver : BroadcastReceiver() {
    override fun onReceive(ctx: Context, intent: Intent) {
        if (!ActivityTransitionResult.hasResult(intent)) return
        val res = ActivityTransitionResult.extractResult(intent) ?: return
        for (ev in res.transitionEvents) {
            val name = PhoneContext.activityName(ev.activityType)
            val enter = ev.transitionType == ActivityTransition.ACTIVITY_TRANSITION_ENTER
            Log.i("WatchBridgePhone", "活動：" + (if (enter) "進入 " else "離開 ") + name)
            PhoneContext.onActivity(ctx.applicationContext, name, enter)
        }
    }
}
