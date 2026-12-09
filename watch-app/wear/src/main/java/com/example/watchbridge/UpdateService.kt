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
 * 無線偵錯靠錶的 Wi-Fi，錶的 Wi-Fi 很愛睡 → 十幾二十次才連上一次。改走本來就穩的藍牙資料層：
 *   電腦（USB）→ 手機 App → ChannelClient「/apk」→ 這裡收檔 → 系統安裝程式跳確認 → 她在錶上按「安裝」。
 *
 * 安全（沒有 adb 那種配對，所以門要比 adb 小）：
 *   ① 只收自己的套件名（com.example.watchbridge），別的 APK 一律丟掉；
 *   ② Android 本身只讓「同一把簽章」的 APK 覆蓋更新；
 *   ③ 一定要她在錶上親手按「安裝」，這裡不會自己裝。
 * 第一次要允許「安裝不明應用程式」：adb 那次順手 `appops set com.example.watchbridge REQUEST_INSTALL_PACKAGES allow`，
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
    const val FACE_PKG = "com.example.abaocatface"

    fun file(ctx: Context) = File(ctx.cacheDir, "update.apk")

    fun note(ctx: Context, msg: String) {
        Log.i(TAG, msg)
        runCatching {
            ctx.getSharedPreferences(PREF, Context.MODE_PRIVATE).edit()
                .putString("last", "${System.currentTimeMillis()} $msg").apply()
        }
    }

    fun last(ctx: Context): String = ctx.getSharedPreferences(PREF, Context.MODE_PRIVATE).getString("last", "") ?: ""

    /** 「要按安裝囉」專屬訊號：長-長-短短短（別的卡沒有這個節奏）＋一聲鈴。震動走鬧鐘類別，勿擾也會震。 */
    fun ring(ctx: Context) {
        runCatching {
            val v = ctx.getSystemService(android.os.Vibrator::class.java)
            val t = longArrayOf(0, 600, 200, 600, 250, 120, 100, 120, 100, 120)
            val amp = intArrayOf(0, 255, 0, 255, 0, 255, 0, 255, 0, 255)
            val fx = android.os.VibrationEffect.createWaveform(t, amp, -1)
            if (android.os.Build.VERSION.SDK_INT >= 33)
                v.vibrate(fx, android.os.VibrationAttributes.Builder().setUsage(android.os.VibrationAttributes.USAGE_ALARM).build())
            else @Suppress("DEPRECATION")
                v.vibrate(fx, android.media.AudioAttributes.Builder().setUsage(android.media.AudioAttributes.USAGE_ALARM).build())
        }.onFailure { Log.w(TAG, "更新震動失敗：$it") }
        if (VoicePrefs.quiet(ctx) || VoicePrefs.systemQuiet(ctx)) return     // 安靜模式／勿擾：只震不響
        Thread {
            runCatching {
                val tg = android.media.ToneGenerator(android.media.AudioManager.STREAM_ALARM, 70)
                repeat(2) { tg.startTone(android.media.ToneGenerator.TONE_PROP_BEEP2, 180); Thread.sleep(320) }
                tg.release()
            }
        }.start()
    }

    fun notifyInstall(ctx: Context, confirm: Intent) {
        val nm = ctx.getSystemService(android.app.NotificationManager::class.java)
        nm.createNotificationChannel(android.app.NotificationChannel("update", "阿寶更新", android.app.NotificationManager.IMPORTANCE_HIGH))
        val pi = PendingIntent.getActivity(ctx, 7133, confirm, PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE)
        nm.notify(7133, android.app.Notification.Builder(ctx, "update")
            .setSmallIcon(R.drawable.ic_talk).setContentTitle("📦 新版阿寶到了").setContentText("點我 → 按「安裝」")
            .setCategory(android.app.Notification.CATEGORY_ALARM).setAutoCancel(true)
            .setContentIntent(pi).setFullScreenIntent(pi, true).build())
    }

    fun install(ctx: Context, f: File) {
        runCatching {
            if (!f.exists() || f.length() < 100_000) { note(ctx, "檔案不完整（${f.length()} bytes），不裝"); return }
            val info = ctx.packageManager.getPackageArchiveInfo(f.path, 0)
            // 12-09 code136：除了自己，也收我們自己的錶面（com.example.abaocatface）——以前錶面只能靠無線偵錯裝。其他套件一律丟掉。
            val pkg = info?.packageName
            if (pkg != ctx.packageName && pkg != FACE_PKG) { note(ctx, "不是阿寶的 App（$pkg），丟掉"); f.delete(); return }
            val pi = ctx.packageManager.packageInstaller
            val params = PackageInstaller.SessionParams(PackageInstaller.SessionParams.MODE_FULL_INSTALL)
                .apply { setAppPackageName(pkg) }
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
            note(ctx, "收好了（${if (pkg == FACE_PKG) "錶面 " else ""}${f.length() / 1024} KB，code ${info!!.longVersionCode}），請她在錶上按安裝")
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
                    confirm.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                    
                    //   ① 專屬震動（長-長-短短短，全力道，鬧鐘類別不被勿擾擋）＋一聲鈴；
                    //   ② 高優先通知帶 full-screen intent：螢幕暗著時 startActivity 會被背景限制擋掉（12-08 坑二），通知這條路系統會放行，點了也能開；
                    //   ③ 開不開得起來分開記，不再一律寫「已跳出」。
                    Update.ring(ctx)
                    val viaNote = runCatching { Update.notifyInstall(ctx, confirm) }.isSuccess
                    val opened = runCatching { ctx.startActivity(confirm) }
                    Update.note(ctx, when {
                        opened.isSuccess -> "已跳出安裝確認，等她按"
                        viaNote -> "已跳出安裝確認，等她按（直接開被擋：${opened.exceptionOrNull()?.javaClass?.simpleName}，改由通知帶出）"
                        else -> "打不開確認畫面：${opened.exceptionOrNull()}"
                    })
                }
            }
            PackageInstaller.STATUS_SUCCESS -> { runCatching { ctx.getSystemService(android.app.NotificationManager::class.java).cancel(7133) }; Update.note(ctx, "裝好了 ✅") }
            else -> Update.note(ctx, "沒裝成（status=$st ${intent.getStringExtra(PackageInstaller.EXTRA_STATUS_MESSAGE)}）")
        }
    }
}
