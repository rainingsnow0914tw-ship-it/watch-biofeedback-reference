package com.example.watchbridge.phone

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.util.Log

/**
 * 開機後把橋接伺服器叫起來。
 *
 * 沒有這支的話，**手機重開機一次，電腦就再也連不上**，一直到有人想到要點開 App 為止；而且完全看不出來：
 * 圖示在、電量正常、沒有錯誤訊息，只是「今天的檔案沒有長大」。重開機並不罕見：系統更新、沒電、卡住時手動重開。
 * START_STICKY 管不到這個 —— 它只管「服務被系統殺掉」，重開機之後整個行程根本不存在。
 *
 * 也收 MY_PACKAGE_REPLACED：App 更新之後，系統一樣會把行程殺掉。
 *
 * ⚠ 不保證一定會被叫到：App 裝好之後如果從來沒被打開過，會停在 stopped state，收不到任何廣播。
 *   所以裝完**一定要手動開一次 App**，這條路才會生效。
 */
class BootReceiver : BroadcastReceiver() {

    override fun onReceive(ctx: Context, intent: Intent) {
        val act = intent.action ?: return
        if (act != Intent.ACTION_BOOT_COMPLETED &&
            act != Intent.ACTION_MY_PACKAGE_REPLACED
        ) return

        Log.i(TAG, "收到 $act，重新啟動收集服務")
        BootSteps.runAll(
            // 鬧鐘重開機會全部清空，一定要重排。它也是第二道防線，所以先排：下面那件要是失敗了
            // （多半是開機瞬間系統還在忙），看門狗十幾分鐘後會醒來，發現服務不在，再叫一次（這條後路還沒在真機上驗過）。
            // 不在這裡做重試迴圈：BroadcastReceiver 裡睡覺會被系統砍掉。
            "排看門狗" to { StaleWatchdog.schedule(ctx) },
            // 一定要用 startForegroundService —— 開機當下 app 不在前景，
            // 用 startService 會被 Android 8 以上直接擋掉。
            "叫起收集服務" to { ctx.startForegroundService(Intent(ctx, BridgeServer::class.java)) },
        ).forEach { (what, why) -> Log.e(TAG, "開機時「$what」失敗", why) }
    }

    companion object {
        const val TAG = "WatchBridge"
    }
}
