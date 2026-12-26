package com.example.watchbridge.phone

import android.content.Context
import android.net.Uri
import android.util.Log
import com.google.android.gms.tasks.Tasks
import com.google.android.gms.wearable.Wearable
import java.io.File
import java.util.concurrent.TimeUnit

/**
 * 📦 用藍牙更新錶上的 App。
 *
 * 為什麼不用無線偵錯：那條路靠錶的 Wi-Fi，而錶連著手機時會把 Wi-Fi 關掉省電，配對、連線常常要試很多次。
 * 藍牙資料層是一直通的，所以讓手機當中繼：
 *   電腦（USB）adb push 錶的 APK → 手機 …/files/watch-update.apk
 *   → am start MainActivity --es push_watch_apk 1 → 這裡用 ChannelClient「/apk」經藍牙送給錶
 *   → 錶端 UpdateService 收檔、檢查套件名、跳系統安裝確認 → 戴錶的人在錶上按「安裝」。
 * 電腦那一支是 bridge/install_watch.sh。結果看 logcat tag WatchUpdate，或錶的 Diag status「update_last」。
 */
object WatchUpdate {
    const val TAG = "WatchUpdate"
    const val PATH = "/apk"

    fun file(ctx: Context) = File(ctx.getExternalFilesDir(null), "watch-update.apk")

    fun push(ctx: Context) = Thread {
        val f = file(ctx)
        runCatching {
            if (!f.exists()) { Log.w(TAG, "沒有 ${f.path}"); return@Thread }
            val nodes = Tasks.await(Wearable.getNodeClient(ctx).connectedNodes, 10, TimeUnit.SECONDS)
            if (nodes.isEmpty()) { Log.w(TAG, "藍牙上沒有連著的錶"); return@Thread }
            val cc = Wearable.getChannelClient(ctx)
            for (n in nodes) {
                val ch = Tasks.await(cc.openChannel(n.id, PATH), 20, TimeUnit.SECONDS)
                Tasks.await(cc.sendFile(ch, Uri.fromFile(f)), 20, TimeUnit.SECONDS)
                Log.i(TAG, "開始送 ${f.length() / 1024} KB 給 ${n.displayName}（${n.id}）")
            }
        }.onFailure { Log.w(TAG, "送不出去：$it") }
    }.start()
}
