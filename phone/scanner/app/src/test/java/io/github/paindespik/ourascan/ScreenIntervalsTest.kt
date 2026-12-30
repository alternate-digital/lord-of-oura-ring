package io.github.paindespik.ourascan

import org.junit.Assert.assertEquals
import org.junit.Test

// типы UsageEvents.Event: SCREEN_INTERACTIVE = 15, SCREEN_NON_INTERACTIVE = 16
class ScreenIntervalsTest {
    private val on = 15
    private val off = 16
    private val t = 1_788_400_800_000L   // мс

    @Test
    fun pairsOnOff() {
        val ev = listOf(t to on, t + 60_000 to off, t + 120_000 to on, t + 300_000 to off, t + 310_000 to 1)
        val r = screenIntervals(ev, t - 1, t + 400_000)
        assertEquals(listOf(
            (t / 1000) to (t / 1000 + 60),
            (t / 1000 + 120) to (t / 1000 + 300),
        ), r)
    }

    @Test
    fun openIntervalNotSent() {
        // экран включён и ещё не выключен — интервал не отдаём, пока не закроется
        val ev = listOf(t to on, t + 60_000 to off, t + 120_000 to on)
        assertEquals(listOf((t / 1000) to (t / 1000 + 60)), screenIntervals(ev, t - 1, t + 600_000))
        // повторный ON без OFF — берём первый ON
        val ev2 = listOf(t to on, t + 30_000 to on, t + 90_000 to off)
        assertEquals(listOf((t / 1000) to (t / 1000 + 90)), screenIntervals(ev2, t - 1, t + 600_000))
    }

    @Test
    fun ignoresBeforeSince() {
        // интервал, закрытый до since, уже отправлен; OFF без ON в начале — пропуск
        val ev = listOf(t to on, t + 60_000 to off, t + 70_000 to off, t + 120_000 to on, t + 180_000 to off)
        assertEquals(listOf((t / 1000 + 120) to (t / 1000 + 180)), screenIntervals(ev, t + 60_000, t + 600_000))
        // события позже nowMs не учитываем
        assertEquals(emptyList<Pair<Long, Long>>(), screenIntervals(ev, t + 60_000, t + 150_000))
    }

    @Test
    fun dropsSubSecondInterval() {
        // ON и OFF в одной секунде: на сервере end == start → 422 всему пакету
        val ev = listOf(t + 100 to on, t + 900 to off, t + 2_000 to on, t + 5_000 to off)
        assertEquals(listOf((t / 1000 + 2) to (t / 1000 + 5)), screenIntervals(ev, t - 1, t + 600_000))
    }
}
