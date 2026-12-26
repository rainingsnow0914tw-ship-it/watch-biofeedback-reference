package com.example.watchbridge

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.util.Log

/**
 * 開機後自動把收集服務叫起來。
 *
 * 沒有這支的話，**手錶只要重開機一次，收集就永遠停在那裡**，一直到有人想到要點開 App 為止；
 * 而且完全看不出來：錶面正常、圖示在、電量正常、沒有任何錯誤訊息。
 * 重開機並不罕見：系統更新、沒電、卡住時手動重開。
 * START_STICKY 擋不住這個 —— 那個只管「服務被系統殺掉」，重開機之後整個行程根本不存在。
 *
 * 也收 MY_PACKAGE_REPLACED：App 更新之後，系統一樣會把行程殺掉。
 *
 * ⚠️ 不保證一定會被叫到：App 裝好之後如果從來沒被打開過，會停在 stopped state，收不到任何廣播。
 *    所以裝完之後**一定要手動開一次 App**，這條路才會生效。
 */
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
            ctx.startForegroundService(Intent(ctx, CollectorService::class.java))
        }.onFailure {
            // 這裡失敗最可能的原因是開機瞬間系統還在忙。
            //
            // ⚠ 失敗的時候錶這邊沒有第二道防線，要等有人點開 App；手機端的看門狗會發現「資料停了」，但它叫不動錶。
            //   不做重試迴圈，是因為在 BroadcastReceiver 裡睡覺會被系統砍；
            //   要做得對必須用 WorkManager —— 還沒做。
            Log.e(TAG, "開機啟動失敗", it)
        }
    }

    companion object {
        const val TAG = "WatchBridge"
    }
}
