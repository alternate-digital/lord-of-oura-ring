package io.github.paindespik.ourascan

import java.time.LocalDate

/**
 * Стресс по дням: утром, пока сегодня мало данных, показываем вчера (stress_prev);
 * стрелки ‹ › листают дни — назад до 60 дней (как GET /ingest/stress на сервере), вперёд до сегодня.
 */
object StressDays {
    const val MAX_BACK = 60L

    /** Есть что рисовать: статус ok и хотя бы одно окно. */
    fun usable(s: Stress?): Boolean = s != null && s.status == "ok" && s.windows.isNotEmpty()

    /** Сегодня, если есть окна; иначе вчера (stress_prev), если там есть окна; иначе сегодняшний как есть. */
    fun pick(t: Today?): Stress? {
        val st = t?.stress
        if (usable(st)) return st
        val prev = t?.stressPrev
        return if (usable(prev)) prev else st
    }

    /** День, который уже пришёл в /ingest/today (сегодня или stress_prev); иначе null — нужен запрос. */
    fun local(t: Today?, day: String): Stress? = when {
        t == null -> null
        t.stress?.day == day -> t.stress
        t.stressPrev?.day == day -> t.stressPrev
        else -> null
    }

    /** «Сегодня» / «Вчера, 11.12» / «10.12»; день не разобрался — как есть. */
    fun label(day: String, today: String): String {
        val d = date(day) ?: return day
        val t = date(today) ?: return dm(d)
        return when (d) {
            t -> L10n.t("sd.today")
            t.minusDays(1) -> L10n.t("sd.yesterday", dm(d))
            else -> dm(d)
        }
    }

    /** День назад; null — дальше 60 дней или дата не разобралась. */
    fun prev(day: String, today: String): String? {
        val d = date(day) ?: return null
        val t = date(today) ?: return null
        val p = d.minusDays(1)
        return if (p.isBefore(t.minusDays(MAX_BACK))) null else p.toString()
    }

    /** День вперёд; null — уже сегодня или дата не разобралась. */
    fun next(day: String, today: String): String? {
        val d = date(day) ?: return null
        val t = date(today) ?: return null
        val n = d.plusDays(1)
        return if (n.isAfter(t)) null else n.toString()
    }

    private fun date(s: String): LocalDate? = runCatching { LocalDate.parse(s) }.getOrNull()
    private fun dm(d: LocalDate) = "%02d.%02d".format(d.dayOfMonth, d.monthValue)
}
