package com.example.watchbridge.phone

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.util.Log
import com.google.android.gms.location.ActivityTransition
import com.google.android.gms.location.ActivityTransitionResult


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
