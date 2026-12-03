package com.example.watchbridge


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
