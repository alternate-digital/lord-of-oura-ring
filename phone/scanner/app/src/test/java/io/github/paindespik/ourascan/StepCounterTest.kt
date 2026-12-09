package io.github.paindespik.ourascan

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

// шагомер телефона (TYPE_STEP_COUNTER): прирост счётчика между замерами → интервал для сервера
class StepCounterTest {
    private val t = 1_788_400_800_000L   // мс

    @Test fun normalIncrease() {
        val r = stepInterval(StepSample(t, 1000), StepSample(t + 15 * 60_000, 1420))
        assertEquals(Triple(t / 1000, t / 1000 + 900, 420L), r)
    }

    @Test fun rebootResetsCounter() {
        // после перезагрузки счётчик начинается с нуля: шаги — текущее значение
        val r = stepInterval(StepSample(t, 9000), StepSample(t + 600_000, 150))
        assertEquals(Triple(t / 1000, t / 1000 + 600, 150L), r)
    }

    @Test fun longerThan12hIsDropped() {
        assertNull(stepInterval(StepSample(t, 0), StepSample(t + 12 * 3600_000L + 1000, 5000)))
    }

    @Test fun noPrevious() {
        assertNull(stepInterval(null, StepSample(t, 10)))
    }

    @Test fun sameOrEarlierTime() {
        assertNull(stepInterval(StepSample(t, 10), StepSample(t, 20)))
        assertNull(stepInterval(StepSample(t, 10), StepSample(t - 1000, 20)))
    }

    @Test fun queueRoundTripAndCap() {
        val q = listOf(Triple(1L, 2L, 3L), Triple(10L, 20L, 0L))
        assertEquals(q, decodeStepQueue(encodeStepQueue(q)))
        assertEquals(emptyList<Triple<Long, Long, Long>>(), decodeStepQueue(""))
        assertEquals(emptyList<Triple<Long, Long, Long>>(), decodeStepQueue(null))
        // мусор пропускаем, остальное читаем
        assertEquals(listOf(Triple(1L, 2L, 3L)), decodeStepQueue("1,2,3;x,y;4,5"))
        // очередь не больше STEP_QUEUE_MAX — старые выбрасываются
        val big = (1..STEP_QUEUE_MAX + 10).map { Triple(it.toLong(), it + 1L, 1L) }
        val kept = capStepQueue(big)
        assertEquals(STEP_QUEUE_MAX, kept.size)
        assertEquals(11L, kept.first().first)
    }

    // замер из окна приложения мог добавить интервал, пока шла отправка: удаляем только отправленное
    @Test fun dropSentKeepsNewIntervals() {
        val a = Triple(1L, 2L, 3L); val b = Triple(2L, 5L, 7L); val c = Triple(5L, 9L, 4L)
        assertEquals(listOf(c), dropSent(listOf(a, b, c), listOf(a, b)))
        assertEquals(emptyList<Triple<Long, Long, Long>>(), dropSent(listOf(a, b), listOf(a, b)))
        assertEquals(listOf(a, b), dropSent(listOf(a, b), emptyList()))
    }
}
