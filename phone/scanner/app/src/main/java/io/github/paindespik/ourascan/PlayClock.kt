package io.github.paindespik.ourascan

/**
 * Оценка момента, когда динамик доиграет ответ (PCM16 моно, [rate] Гц).
 * От него TalkState.micOpen отсчитывает 300 мс до открытия микрофона.
 * Время — любые монотонные миллисекунды (в Activity — elapsedRealtime).
 */
class PlayClock(private val rate: Int) {
    companion object {
        /** Запас на буфер AudioTrack и задержку вывода. */
        const val LATENCY_MS = 150L
    }

    @Volatile private var endAt = Long.MIN_VALUE / 2
    @Volatile private var started = false

    @Synchronized fun wrote(bytes: Int, now: Long) {
        val start = if (started) maxOf(endAt - LATENCY_MS, now) else now
        endAt = start + bytes * 1000L / 2 / rate + LATENCY_MS
        started = true
    }

    @Synchronized fun flush(now: Long) {
        endAt = now
        started = false
    }

    fun msSinceDrain(now: Long): Long = if (endAt == Long.MIN_VALUE / 2) now else maxOf(0L, now - endAt)
}
