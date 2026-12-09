package com.example.watchbridge.phone

import android.content.Context
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import android.util.Log
import org.json.JSONObject
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.Inet4Address
import java.net.InetAddress
import java.net.SocketTimeoutException


object Lamp {
    private const val TAG = "WatchBridgePhone"
    private const val PORT = 38899
    private const val PREF = "lamp"

    private fun wifi(ctx: Context): Pair<android.net.Network, String>? {
        val cm = ctx.getSystemService(ConnectivityManager::class.java) ?: return null
        for (n in cm.allNetworks) {
            val caps = cm.getNetworkCapabilities(n) ?: continue
            if (!caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI)) continue
            if (caps.hasTransport(NetworkCapabilities.TRANSPORT_VPN)) continue   // 11-13：VPN 那條也會帶 WIFI 標記（底層是 Wi-Fi），抓到它就會往 10.x 找燈、永遠摸不到
            val ip = cm.getLinkProperties(n)?.linkAddresses?.map { it.address }?.firstOrNull { it is Inet4Address }?.hostAddress ?: continue
            return n to ip
        }
        return null
    }

    private fun known(ctx: Context): List<String> =
        ctx.getSharedPreferences(PREF, Context.MODE_PRIVATE).getString("ips", "").orEmpty().split(",").filter { it.isNotBlank() }

    /** 名單只增不減：這次沒回話不代表那顆燈不在（11-26 事故）。上限 16 顆，免得整段點名認到別的 WiZ 裝置越積越多。 */
    private fun remember(ctx: Context, ips: Collection<String>) {
        val all = (known(ctx) + ips).toSortedSet()
        if (all.isNotEmpty()) ctx.getSharedPreferences(PREF, Context.MODE_PRIVATE).edit().putString("ips", all.take(16).joinToString(",")).apply()
    }

    /** 對一批位址送同一句，收 waitMs 內所有回覆。回 ip → result（沒有 result 的不算）。 */
    private fun ask(sock: DatagramSocket, ips: List<String>, msg: String, waitMs: Long, wantSuccess: Boolean = false): Map<String, JSONObject> {
        val data = msg.toByteArray(Charsets.UTF_8)
        for (ip in ips) runCatching { sock.send(DatagramPacket(data, data.size, InetAddress.getByName(ip), PORT)) }
        val out = HashMap<String, JSONObject>()
        val buf = ByteArray(2048)
        val end = System.currentTimeMillis() + waitMs
        while (System.currentTimeMillis() < end && out.size < ips.size) {
            sock.soTimeout = maxOf(50, (end - System.currentTimeMillis()).toInt())
            try {
                val p = DatagramPacket(buf, buf.size)
                sock.receive(p)
                val r = runCatching { JSONObject(String(p.data, 0, p.length, Charsets.UTF_8)).optJSONObject("result") }.getOrNull() ?: continue
                if (wantSuccess && !r.optBoolean("success")) continue
                if (!wantSuccess && !r.has("state")) continue
                out[p.address.hostAddress ?: continue] = r
            } catch (_: SocketTimeoutException) {
                break
            } catch (_: Exception) {
                continue
            }
        }
        return out
    }

    /**
     * 切換。回 {ok, action:"off"|"on", total, done, how}；摸不到燈時 ok=false 並帶 error（照實回，錶上會顯示摸不到）。
     */
    @Synchronized
    fun toggle(ctx: Context): JSONObject {
        val t0 = System.currentTimeMillis()
        val (net, myIp) = wifi(ctx) ?: return JSONObject().put("ok", false).put("error", "手機沒連家裡 Wi-Fi")
        Log.i(TAG, "燈：用 Wi-Fi 位址 $myIp")
        val sock = DatagramSocket()
        try {
            runCatching { net.bindSocket(sock) }.onFailure { Log.w(TAG, "燈：綁 Wi-Fi 失敗（可能走到 VPN）", it) }
            val get = """{"method":"getPilot","params":{}}"""
            var how = "記得的位址"
            val base = myIp.substringBeforeLast(".") + "."
            val mine = known(ctx).filter { it.startsWith(base) }   // 只用現在這個網段記得的（在別的 Wi-Fi 記到的不算）
            var st: Map<String, JSONObject> = if (mine.isNotEmpty()) ask(sock, mine, get, 700) else emptyMap()
            val silent = mine.filter { it !in st.keys }
            if (silent.isNotEmpty() && st.isNotEmpty()) {         // 有幾顆沒回：補問一次（多半只是掉包）
                st = st + ask(sock, silent, get, 500)
            }
            // 11-26 實測：只防縮水不夠，已經縮成三顆的舊名單三顆都會回話，永遠不會去找另外兩顆。
            //   → 每 12 小時至少整段點名一次（升級後第一次按也會），壞掉的名單會自己補回來。多花約 1.5 秒。
            val pref = ctx.getSharedPreferences(PREF, Context.MODE_PRIVATE)
            val stale = System.currentTimeMillis() - pref.getLong("swept", 0L) > 12 * 3600_000L
            if (st.isEmpty() || mine.any { it !in st.keys } || stale) {    // 第一次、全部沒回、還有缺、或太久沒點名 → 整段點名一次把名單補齊
                how = if (st.isEmpty()) "整段點名" else "記得的位址＋整段點名補缺"
                st = st + ask(sock, (1..254).map { base + it }.filter { it !in st.keys }, get, 1500)
                pref.edit().putLong("swept", System.currentTimeMillis()).apply()
            }
            if (st.isEmpty()) return JSONObject().put("ok", false).put("error", "摸不到燈（牆上開關關了，或手機不在家裡 Wi-Fi）")
            remember(ctx, st.keys)
            val anyOn = st.values.any { it.optBoolean("state") }
            val set = if (anyOn) """{"method":"setPilot","params":{"state":false}}"""
                      else """{"method":"setPilot","params":{"state":true,"dimming":100,"temp":5000}}"""   
            val ips = (st.keys + mine).distinct()                 // 沒回話的也照樣下指令（它們可能只是沒來得及回）
            val done = HashSet<String>()
            for (round in 0 until 3) {                            // UDP 會掉包：沒回 success 的再送，最多三輪
                val left = ips.filter { it !in done }
                if (left.isEmpty()) break
                done += ask(sock, left, set, 700, wantSuccess = true).keys
            }
            Log.i(TAG, "燈：${if (anyOn) "關" else "開"} ${done.size}/${ips.size} 顆（$how，${System.currentTimeMillis() - t0} ms）")
            // 記得但這次完全叫不動的（可能牆上開關關了、或換了位址）不算失敗，只照實回報幾顆做到
            return JSONObject().put("ok", done.size >= st.size).put("action", if (anyOn) "off" else "on")
                .put("total", ips.size).put("done", done.size).put("how", how).put("ms", System.currentTimeMillis() - t0)
        } finally {
            runCatching { sock.close() }
        }
    }
}
