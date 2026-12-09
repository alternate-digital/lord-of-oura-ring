package io.github.paindespik.ourascan

import java.time.Instant
import java.time.ZoneId

/** Блок diary из GET /ingest/today: анкета за день вечера day; answered — что-то уже записано. */
data class DiaryInfo(val day: String, val answered: Boolean, val factors: Map<String, String>)

/**
 * Вечерний дневник: уведомление с 21:30 до 06:00 следующего утра, раз в день;
 * до 06:00 ответ относится ко вчерашнему вечеру (как diary_day на сервере).
 */
object Diary {
    private const val DAY_START_H = 6
    private const val NOTIFY_MIN = 21 * 60 + 30

    /** zone — часовой пояс телефона (по умолчанию системный). */
    fun dayFor(nowMs: Long, zone: ZoneId = ZoneId.systemDefault()): String {
        val t = Instant.ofEpochMilli(nowMs).atZone(zone)
        return (if (t.hour < DAY_START_H) t.minusDays(1) else t).toLocalDate().toString()
    }

    fun shouldNotify(
        nowMs: Long, info: DiaryInfo?, doneDay: String?, notifiedDay: String?,
        zone: ZoneId = ZoneId.systemDefault(),
    ): Boolean {
        val t = Instant.ofEpochMilli(nowMs).atZone(zone)
        val inWindow = t.hour < DAY_START_H || t.hour * 60 + t.minute >= NOTIFY_MIN
        if (!inWindow) return false
        val day = dayFor(nowMs, zone)
        if (doneDay == day || notifiedDay == day) return false
        return !(info != null && info.answered && info.day == day)
    }

    fun isEmpty(factors: Map<String, String>, note: String): Boolean =
        note.isBlank() && factors.values.all { it.isBlank() }

    /** Тело POST /ingest/diary: {"day", "factors", "note"}. */
    fun body(day: String, factors: Map<String, String>, note: String): String {
        val f = factors.entries.joinToString(",") { "${q(it.key)}:${q(it.value)}" }
        return "{\"day\":${q(day)},\"factors\":{$f},\"note\":${q(note)}}"
    }

    private fun q(s: String): String {
        val b = StringBuilder("\"")
        for (c in s) when {
            c == '"' -> b.append("\\\"")
            c == '\\' -> b.append("\\\\")
            c == '\n' -> b.append("\\n")
            c == '\r' -> b.append("\\r")
            c == '\t' -> b.append("\\t")
            c < ' ' -> b.append(String.format("\\u%04x", c.code))
            else -> b.append(c)
        }
        return b.append('"').toString()
    }
}
