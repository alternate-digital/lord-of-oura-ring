package io.github.paindespik.ourascan

/** UsageEvents.Event.SCREEN_INTERACTIVE / SCREEN_NON_INTERACTIVE (API 28+). */
const val EV_SCREEN_ON = 15
const val EV_SCREEN_OFF = 16

/**
 * Интервалы «экран включён» из событий UsageStatsManager.
 *
 * events — (время, мс; тип события), в порядке времени. Возвращает пары (начало, конец)
 * в секундах unix. Отдаются только закрытые интервалы с концом в (sinceMs, nowMs]:
 * незакрытый (экран ещё горит) ждёт следующего запуска — его конец ещё неизвестен.
 * Повторный ON без OFF не сдвигает начало; OFF без ON пропускается. Интервал внутри
 * одной секунды (конец == начало в секундах) не отдаётся: сервер считает его ошибкой.
 */
fun screenIntervals(events: List<Pair<Long, Int>>, sinceMs: Long, nowMs: Long): List<Pair<Long, Long>> {
    val out = mutableListOf<Pair<Long, Long>>()
    var onAt: Long? = null
    for ((ts, type) in events.sortedBy { it.first }) {
        if (ts > nowMs) break
        when (type) {
            EV_SCREEN_ON -> if (onAt == null) onAt = ts
            EV_SCREEN_OFF -> {
                val start = onAt ?: continue
                onAt = null
                if (ts > sinceMs && ts / 1000 > start / 1000) out.add(Pair(start / 1000, ts / 1000))
            }
        }
    }
    return out
}
