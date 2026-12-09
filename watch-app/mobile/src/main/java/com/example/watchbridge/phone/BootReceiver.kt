package com.example.watchbridge.phone

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.util.Log


class BootReceiver : BroadcastReceiver() {

    override fun onReceive(ctx: Context, intent: Intent) {
        val act = intent.action ?: return
        if (act != Intent.ACTION_BOOT_COMPLETED &&
            act != Intent.ACTION_MY_PACKAGE_REPLACED
        ) return

        Log.i(TAG, "收到 $act，重新啟動收集服務")
        runCatching {
            // 一定要用 startForegroundService —— 開機當下 app 不在前景，
            // 用 startService 會被 Android 8 以上直接擋掉。
            ctx.startForegroundService(Intent(ctx, BridgeServer::class.java))
            // 鬧鐘重開機會全部清空，一定要重排。
            StaleWatchdog.schedule(ctx)
        }.onFailure {
            // 這裡失敗最可能的原因是開機瞬間系統還在忙。
            //
            // ⚠ 這裡本來寫「不做重試 —— 手機端的心跳監看會發現」。
            //   **那個心跳監看不存在，是我編的**（2026-08-16 稽核抓到）。
            //   現在誠實講：失敗就是失敗了，沒有人會發現。
            //   之所以還是不做重試迴圈，是因為在 BroadcastReceiver 裡睡覺會被系統砍，
            //   要做得對必須用 WorkManager —— 那是待辦，不是已經有的東西。
            Log.e(TAG, "開機啟動失敗", it)
        }
    }

    companion object {
        const val TAG = "WatchBridge"
    }
}
