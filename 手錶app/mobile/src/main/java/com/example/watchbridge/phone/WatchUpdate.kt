package com.example.watchbridge.phone

import android.content.Context
import android.net.Uri
import android.util.Log
import com.google.android.gms.tasks.Tasks
import com.google.android.gms.wearable.Wearable
import java.io.File
import java.util.concurrent.TimeUnit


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
