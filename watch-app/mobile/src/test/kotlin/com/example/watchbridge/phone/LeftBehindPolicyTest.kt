package com.example.watchbridge.phone

/** Standalone offline test（12-07 code55）：出門忘錶要不要響。跑法同 DeliverPolicyTest（自帶 main，不用 JUnit）。 */
object LeftBehindPolicyTest {
    @JvmStatic
    fun main(args: Array<String>) {
        var passed = 0
        var failed = 0
        fun case(name: String, ok: Boolean) {
            if (ok) { passed++; println("PASS $name") } else { failed++; println("FAIL $name") }
        }
        fun r(connected: Boolean, age: Long, charging: Boolean = false, off: Boolean = false, leftWifi: Boolean = false) =
            LeftBehindPolicy.reason(connected, age, charging, off, leftWifi)

        case("錶留在充電座、藍牙斷了 → 響", r(false, 2, charging = true) != null)
        case("錶脫在桌上、藍牙斷了 → 響", r(false, 3, off = true) != null)
        case("★ 家人帶走手機、她在家戴著錶 → 不響", r(false, 1) == null)
        case("★ 家人帶走手機、離開 Wi-Fi 那條也不響", r(false, 1, leftWifi = true) == null)
        case("錶戴著一起出門、藍牙連著 → 不響", r(true, 0) == null)
        case("在家走來走去、錶在充電但藍牙連著 → 不響", r(true, 1, charging = true) == null)
        case("離開 Wi-Fi 兩分鐘、錶還在充電但藍牙還連著 → 響", r(true, 2, charging = true, leftWifi = true) != null)
        case("錶沒電很久沒資料、藍牙斷了 → 響", r(false, 90) != null)
        case("完全沒有錶資料、藍牙斷了 → 響", r(false, -1) != null)
        println("$passed PASS / $failed FAIL")
        if (failed > 0) kotlin.system.exitProcess(1)
    }
}
