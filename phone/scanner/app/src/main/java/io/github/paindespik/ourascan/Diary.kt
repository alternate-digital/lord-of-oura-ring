package io.github.paindespik.ourascan

import java.time.Instant
import java.time.ZoneId

/** Блок diary из GET /ingest/today: анкета за день вечера day; answered — что-то уже записано. */
data class DiaryInfo(val day: String, val answered: Boolean, val factors: Map<String, String>)

/**
 * Вечерний дневник: до 06:00 ответ относится ко вчерашнему вечеру (как diary_day на сервере).
 * Уведомление 19:04 шлёт сервер лентой (`diary_ask`, AppAlert).
 */
object Diary {
    private const val DAY_START_H = 6

    /** zone — часовой пояс телефона (по умолчанию системный). */
    fun dayFor(nowMs: Long, zone: ZoneId = ZoneId.systemDefault()): String {
        val t = Instant.ofEpochMilli(nowMs).atZone(zone)
        return (if (t.hour < DAY_START_H) t.minusDays(1) else t).toLocalDate().toString()
    }

    /** Кофеин «Нет» — переключатель: "0" (кофеина не было) ↔ пусто. */
    fun toggleNone(cur: String?): String? = if (cur == "0") null else "0"

    /** Время HH:MM из ответа или null ("0", "1", пусто). */
    fun timeOf(v: String?): String? = v?.takeIf { Regex("([01][0-9]|2[0-3]):[0-5][0-9]").matches(it) }

    fun isEmpty(factors: Map<String, String>, note: String): Boolean =
        note.isBlank() && factors.values.all { it.isBlank() }

    /** Граница поля trigger на сервере (`ru.factors`: text100). */
    private const val TRIGGER_MAX = 100

    /**
     * «Что подтолкнуло» — свободный текст через запятую, только когда день был не по правилам:
     * при «да» (rules=1) и без ответа серверу нечего объяснять.
     */
    fun trigger(rules: String?, chips: List<String>): String? {
        if (rules != "0") return null
        return chips.joinToString(", ").trim().takeIf { it.isNotEmpty() }?.take(TRIGGER_MAX)
    }

    /** Тело POST /ingest/diary: {"day", "factors", "note"}; chips — отмеченные чипы «что подтолкнуло». */
    fun body(day: String, factors: Map<String, String>, note: String, chips: List<String> = emptyList()): String {
        val f = factors.toMutableMap()
        trigger(f["rules"], chips)?.let { f["trigger"] = it } ?: f.remove("trigger")
        val pairs = f.entries.joinToString(",") { "${q(it.key)}:${q(it.value)}" }
        return "{\"day\":${q(day)},\"factors\":{$pairs},\"note\":${q(note)}}"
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
