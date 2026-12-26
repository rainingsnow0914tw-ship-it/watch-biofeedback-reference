package com.example.watchbridge

/**
 * 🎤 人還在講，辨識器卻回「沒聽到」：要不要先送？純函式（不碰 Android），離線測試在 ListenGracePolicyTest。
 *
 * 病：辨識器收完一段（onResults）會重開一段繼續聽。兩句話中間停一下，新的那段很快就回「沒聽到」
 *     （7＝NO_MATCH／6＝SPEECH_TIMEOUT）。原本只要已經有字就立刻送，實測每天好幾次、幾十毫秒內就送出 ——
 *     後半句還沒講，前半句已經出去了。TalkActivity.GRACE_MS（等一下、確定真的講完）等於被跳過。
 *
 * 規則：
 *   · 錯誤碼 7 或 6、已經收好字、新的那段還沒冒出半句字、而且這段是 onResults 之後重開的
 *     → KEEP_LISTENING：重新等 GRACE_MS、再開一段聽。
 *   · 其他錯誤碼（網路、client…）有字 → SEND_NOW：不能丟字。
 *   · 新的那段已經冒出半句字 → SEND_NOW：續聽的話，下一段會把那半句蓋掉。
 *   · 連續續聽最多 MAX_QUIET_CONTINUES 次，再來就先送，不會變成迴圈（外面還有「最多聽 60 秒」兜底）。
 *   · 一個字都還沒有 → NO_TEXT：交給原本的重聽和網路那幾條，不吃它們的計數。
 */
object ListenGracePolicy {
    const val ERROR_SPEECH_TIMEOUT = 6   // 同 android.speech.SpeechRecognizer.ERROR_SPEECH_TIMEOUT
    const val ERROR_NO_MATCH = 7         // 同 android.speech.SpeechRecognizer.ERROR_NO_MATCH
    const val MAX_QUIET_CONTINUES = 3

    enum class Act { KEEP_LISTENING, SEND_NOW, NO_TEXT }

    /**
     * @param code 辨識器的錯誤碼
     * @param heardLen 已經收好的字數（onResults 收進 heard 的）
     * @param partialBlank 新的那段有沒有冒出半句字（onPartialResults）
     * @param afterResults 這段是不是 onResults 之後重開的
     * @param quietContinues 從上次收到新字以來已經續聽幾次
     */
    fun onError(code: Int, heardLen: Int, partialBlank: Boolean, afterResults: Boolean, quietContinues: Int): Act = when {
        heardLen <= 0 && partialBlank -> Act.NO_TEXT
        (code == ERROR_NO_MATCH || code == ERROR_SPEECH_TIMEOUT) && heardLen > 0 && partialBlank &&
            afterResults && quietContinues < MAX_QUIET_CONTINUES -> Act.KEEP_LISTENING
        else -> Act.SEND_NOW
    }
}
