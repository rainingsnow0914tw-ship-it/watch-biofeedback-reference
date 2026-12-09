package com.example.watchbridge.phone

import org.json.JSONObject
import java.io.File
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale


object NotesStore {

    const val FILE = "對照筆記.jsonl"

    data class Note(
        val 寫的時間: String,
        val 講的是哪天: String,
        val 內容: String,
        val blind: Boolean,
    )

    private fun stamp() =
        SimpleDateFormat("yyyy-MM-dd'T'HH:mm:ss", Locale.US).format(Date())

    fun today(): String = SimpleDateFormat("yyyy-MM-dd", Locale.US).format(Date())

    /** 存一筆。只 append，存了就不能改。 */
    fun add(dir: File, day: String, text: String, blind: Boolean) {
        val o = JSONObject().apply {
            put("t", stamp())
            put("day", day)
            put("text", text)
            put("blind", blind)
        }
        File(dir, FILE).appendText(o.toString() + "\n")
    }

    fun all(dir: File): List<Note> {
        val f = File(dir, FILE)
        if (!f.exists()) return emptyList()
        return f.readLines().mapNotNull { line ->
            runCatching {
                val o = JSONObject(line)
                Note(o.getString("t"), o.getString("day"), o.getString("text"),
                     o.optBoolean("blind", false))
            }.getOrNull()
        }
    }

    fun forDay(dir: File, day: String): List<Note> = all(dir).filter { it.講的是哪天 == day }
}
