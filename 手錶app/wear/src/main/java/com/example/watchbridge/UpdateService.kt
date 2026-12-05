package com.example.watchbridge

import android.app.PendingIntent
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.PackageInstaller
import android.net.Uri
import android.util.Log
import com.google.android.gms.wearable.ChannelClient
import com.google.android.gms.wearable.Wearable
import com.google.android.gms.wearable.WearableListenerService
import java.io.File

/**
 * 📦 藍牙更新（2026-12-06 code120，☎️ 手錶總機）。
 *
 * 👤 寶貝：「我們把時間都花在配對上面，不是在寫程式跟 debug 上面……自從買了這個錶之後，我已經一個多月都這樣了。」
 * 無線偵錯靠錶的 Wi-Fi，錶的 Wi-Fi 很愛睡 → 十幾二十次才連上一次。改走本來就穩的藍牙資料層：
 *   電腦（USB）→ 手機 App → ChannelClient「/apk」→ 這裡收檔 → 系統安裝程式跳確認 → 她在錶上按「安裝」。
 *
 * 安全（沒有 adb 那種配對，所以門要比 adb 小）：
 *   ① 只收自己的套件名（com.chloe.watchbridge），別的 APK 一律丟掉；
 *   ② Android 本身只讓「同一把簽章」的 APK 覆蓋更新；
 *   ③ 一定要她在錶上親手按「安裝」，這裡不會自己裝。
 * 第一次要允許「安裝不明應用程式」：adb 那次順手 `appops set com.chloe.watchbridge REQUEST_INSTALL_PACKAGES allow`，
 *   或第一次跳出來時讓她在錶上按允許。
 */
class UpdateService : WearableListenerService() {
    override fun onChannelOpened(channel: ChannelClient.Channel) {
        if (channel.path != Update.PATH) return
        val f = Update.file(this)
        f.delete()
        Update.note(this, "收到手機送來的更新，開始接收")
        Wearable.getChannelClient(this).receiveFile(channel, Uri.fromFile(f), false)
            .addOnFailureListener { Update.note(this, "接收失敗：$it") }
    }

    override fun onInputClosed(channel: ChannelClient.Channel, closeReason: Int, appSpecificErrorCode: Int) {
        if (channel.path != Update.PATH) return
        if (closeReason != ChannelClient.ChannelCallback.CLOSE_REASON_NORMAL) {
            Update.note(this, "傳到一半斷了（closeReason=$closeReason）")
            return
        }
        Update.install(applicationContext, Update.file(this))
    }
}

object Update {
    const val TAG = "WatchUpdate"
    const val PATH = "/apk"
    private const val PREF = "update"

    fun file(ctx: Context) = File(ctx.cacheDir, "update.apk")

    fun note(ctx: Context, msg: String) {
        Log.i(TAG, msg)
        runCatching {
            ctx.getSharedPreferences(PREF, Context.MODE_PRIVATE).edit()
                .putString("last", "${System.currentTimeMillis()} $msg").apply()
        }
    }

    fun last(ctx: Context): String = ctx.getSharedPreferences(PREF, Context.MODE_PRIVATE).getString("last", "") ?: ""

    fun install(ctx: Context, f: File) {
        runCatching {
            if (!f.exists() || f.length() < 100_000) { note(ctx, "檔案不完整（${f.length()} bytes），不裝"); return }
            val info = ctx.packageManager.getPackageArchiveInfo(f.path, 0)
            if (info?.packageName != ctx.packageName) { note(ctx, "不是阿寶的 App（${info?.packageName}），丟掉"); f.delete(); return }
            val pi = ctx.packageManager.packageInstaller
            val params = PackageInstaller.SessionParams(PackageInstaller.SessionParams.MODE_FULL_INSTALL)
                .apply { setAppPackageName(ctx.packageName) }
            val id = pi.createSession(params)
            pi.openSession(id).use { s ->
                s.openWrite("base.apk", 0, f.length()).use { out ->
                    f.inputStream().use { it.copyTo(out) }
                    s.fsync(out)
                }
                val pending = PendingIntent.getBroadcast(ctx, 0, Intent(ctx, UpdateResult::class.java),
                    PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_MUTABLE)
                s.commit(pending.intentSender)
            }
            note(ctx, "收好了（${f.length() / 1024} KB，code ${info.longVersionCode}），請她在錶上按安裝")
        }.onFailure { note(ctx, "安裝準備失敗：$it") }
    }
}

/** 系統安裝程式的回報：要她確認 → 打開確認畫面；其他結果記下來（Diag status 的 update_last 看得到）。 */
class UpdateResult : BroadcastReceiver() {
    override fun onReceive(ctx: Context, intent: Intent) {
        when (val st = intent.getIntExtra(PackageInstaller.EXTRA_STATUS, -999)) {
            PackageInstaller.STATUS_PENDING_USER_ACTION -> {
                @Suppress("DEPRECATION")
                val confirm = intent.getParcelableExtra<Intent>(Intent.EXTRA_INTENT)
                if (confirm != null) {
                    runCatching { ctx.startActivity(confirm.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)) }
                        .onFailure { Update.note(ctx, "打不開確認畫面：$it") }
                    Update.note(ctx, "已跳出安裝確認，等她按")
                }
            }
            PackageInstaller.STATUS_SUCCESS -> Update.note(ctx, "裝好了 ✅")
            else -> Update.note(ctx, "沒裝成（status=$st ${intent.getStringExtra(PackageInstaller.EXTRA_STATUS_MESSAGE)}）")
        }
    }
}
