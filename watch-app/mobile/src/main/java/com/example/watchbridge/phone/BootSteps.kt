package com.example.watchbridge.phone

/**
 * 開機時要做的幾件事，一件一件做。**前面那件失敗，後面的照樣要做。**
 *
 * 寫在同一個 runCatching 裡的話，第一行丟例外，後面就全部跳過。原本就是這樣：開機的瞬間服務叫不起來，
 * 連「過十五分鐘再看一次」的鬧鐘也沒排到，於是整個 App 安靜地停著，要等有人想到去點開它。
 */
object BootSteps {
    /** 回做失敗的那幾件：名字 → 原因。 */
    fun runAll(vararg steps: Pair<String, () -> Unit>): Map<String, Throwable> {
        val failed = LinkedHashMap<String, Throwable>()
        for ((name, step) in steps) runCatching(step).onFailure { failed[name] = it }
        return failed
    }
}
