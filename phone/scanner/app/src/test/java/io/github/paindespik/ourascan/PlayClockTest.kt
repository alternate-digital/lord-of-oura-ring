package io.github.paindespik.ourascan

import org.junit.Assert.assertEquals
import org.junit.Test

/** Оценка конца воспроизведения ответа: от неё считаются 300 мс до открытия микрофона. */
class PlayClockTest {
    @Test fun nothingPlayedMeansLongSilence() {
        assertEquals(5000L, PlayClock(24000).msSinceDrain(5000))
    }

    @Test fun oneSecondChunkKeepsMicClosedUntilEndPlusLatency() {
        val c = PlayClock(24000)
        c.wrote(48000, 1000)                       // 1 с PCM16 24 кГц
        assertEquals(0L, c.msSinceDrain(1500))
        assertEquals(0L, c.msSinceDrain(1000 + 1000 + PlayClock.LATENCY_MS))
        assertEquals(300L, c.msSinceDrain(1000 + 1000 + PlayClock.LATENCY_MS + 300))
    }

    @Test fun backToBackChunksAccumulate() {
        val c = PlayClock(24000)
        c.wrote(24000, 1000)
        c.wrote(24000, 1100)                       // пишется, пока первый ещё играет
        assertEquals(0L, c.msSinceDrain(1999 + PlayClock.LATENCY_MS))
        assertEquals(1L, c.msSinceDrain(2001 + PlayClock.LATENCY_MS))
    }

    @Test fun chunkAfterGapStartsFromNow() {
        val c = PlayClock(24000)
        c.wrote(24000, 1000)
        c.wrote(24000, 3000)
        assertEquals(100L, c.msSinceDrain(3600 + PlayClock.LATENCY_MS))
    }

    @Test fun flushEndsPlaybackNow() {
        val c = PlayClock(24000)
        c.wrote(480000, 1000)                      // 10 с
        c.flush(1200)
        assertEquals(300L, c.msSinceDrain(1500))
    }
}
