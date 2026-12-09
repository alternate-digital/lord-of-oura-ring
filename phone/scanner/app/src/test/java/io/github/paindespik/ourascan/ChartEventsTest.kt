package io.github.paindespik.ourascan

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test
import java.util.TimeZone

// glass12: точное время пробуждений и всплесков стресса на графиках
class ChartEventsTest {
    @org.junit.Before fun ruLang() { L10n.lang = Lang.RU }
    @org.junit.After fun resetLang() { L10n.lang = Lang.EN }

    private val utc = TimeZone.getTimeZone("UTC")
    private fun r(c: Char, n: Int) = c.toString().repeat(n)
    private fun w(t: Long, z: Int?, s: String = "ok") = StressWindow(t, z, s)

    @Test fun wakes_skipOnsetAndFinalWake() {
        val st = r('W', 4) + r('L', 20) + r('W', 12) + r('D', 20) + r('W', 30)
        assertEquals(listOf(ChartEvent(24 * 30, 36 * 30, 1)), sleepWakes(0, 30, st))
    }

    @Test fun wakes_threshold() {
        assertEquals(emptyList<ChartEvent>(), sleepWakes(0, 30, r('L', 5) + r('W', 9) + r('L', 5)))
        assertEquals(listOf(ChartEvent(150, 450, 1)), sleepWakes(0, 30, r('L', 5) + r('W', 10) + r('L', 5)))
    }

    @Test fun wakes_xBreaksRun() {
        assertEquals(emptyList<ChartEvent>(), sleepWakes(0, 30, r('L', 5) + r('W', 6) + "X" + r('W', 6) + r('L', 5)))
    }

    @Test fun wakes_emptyAndAllAwake() {
        assertEquals(emptyList<ChartEvent>(), sleepWakes(0, 30, ""))
        assertEquals(emptyList<ChartEvent>(), sleepWakes(0, 30, r('W', 40)))
    }

    @Test fun bursts_stitchGapAndPeak() {
        val ws = listOf(w(0, 2), w(300, 3), w(900, 2), w(1200, 0))
        assertEquals(listOf(ChartEvent(0, 1200, 3)), stressBursts(ws))
    }

    @Test fun bursts_minDuration() {
        assertEquals(emptyList<ChartEvent>(), stressBursts(listOf(w(0, 3), w(300, 1))))
        assertEquals(listOf(ChartEvent(0, 600, 2)), stressBursts(listOf(w(0, 2), w(300, 2), w(600, 1))))
    }

    @Test fun bursts_greyBreaks() {
        val ws = listOf(w(0, 2), w(300, 2, "move"), w(600, 2), w(900, 2), w(1200, null, "none"))
        assertEquals(listOf(ChartEvent(600, 1200, 2)), stressBursts(ws))
    }

    @Test fun bursts_lastWindow() {
        assertEquals(listOf(ChartEvent(3000, 3600, 3)), stressBursts(listOf(w(2700, 0), w(3000, 3), w(3300, 3))))
    }

    @Test fun pick_limitAndOverlap() {
        val six = (0 until 6).map { LabelCand(10f + 20f * it, 10f, (it + 1).toLong()) }
        assertEquals(listOf(2, 3, 4, 5), pickLabels(six, 0f, 200f))
        val two = listOf(LabelCand(10f, 20f, 1), LabelCand(15f, 20f, 5))
        assertEquals(listOf(1), pickLabels(two, 0f, 200f))
        val occ = listOf(LabelCand(10f, 10f, 9), LabelCand(50f, 10f, 1))
        assertEquals(listOf(1), pickLabels(occ, 0f, 200f, occupied = listOf(0f..20f)))
    }

    @Test fun pick_narrow() {
        val c = listOf(LabelCand(5f, 30f, 1), LabelCand(20f, 30f, 2), LabelCand(35f, 30f, 3))
        assertEquals(listOf(2), pickLabels(c, 0f, 40f))
    }

    @Test fun lines_format() {
        assertEquals("Пробуждения: 00:12 (6 мин), 01:00 (12 мин)",
            wakesLine(listOf(ChartEvent(720, 1080, 1), ChartEvent(3600, 4320, 1)), utc))
        assertEquals("Стресс: 11:05–11:35, 15:20–15:40",
            stressLine(listOf(ChartEvent(39900, 41700, 3), ChartEvent(55200, 56400, 2)), utc))
        assertNull(wakesLine(emptyList(), utc))
        assertNull(stressLine(emptyList(), utc))
    }

    @Test fun cursor_hyp() {
        val st = r('L', 10) + r('W', 10)
        assertEquals("00:05 · бодрствование", hypCursor(0, 30, st, 0.5f, utc))
        assertEquals("00:00 · лёгкий сон", hypCursor(0, 30, st, -1f, utc))
        assertEquals("00:09 · бодрствование", hypCursor(0, 30, st, 2f, utc))
        assertEquals("00:00 · глубокий сон", hypCursor(0, 30, "DR", 0f, utc))
        assertEquals("00:00 · REM", hypCursor(0, 30, "RD", 0f, utc))
        assertEquals("00:00 · нет данных", hypCursor(0, 30, "XD", 0f, utc))
        assertNull(hypCursor(0, 30, "", 0.5f, utc))
    }

    @Test fun cursor_stress() {
        val ws = listOf(w(0, 0), w(300, 1), w(600, 2), w(900, 3), w(1200, 1, "move"), w(1800, null, "none"))
        val s = Stress("ok", 0, 2400, ws, null, null, null, null, null)
        val f = { t: Int -> stressCursor(s, t / 2400f, utc) }
        assertEquals("00:02 · восстановление", f(150))
        assertEquals("00:07 · спокойно", f(450))
        assertEquals("00:12 · напряжение", f(750))
        assertEquals("00:17 · стресс", f(1050))
        assertEquals("00:22 · движение", f(1350))
        assertEquals("00:27 · нет данных", f(1650))
        assertEquals("00:32 · нет данных", f(1950))
    }

    // glass14: пульс под пальцем, шкала и разрывы линии
    @Test fun cursor_stressHr() {
        val ws = listOf(w(0, 3), w(300, 1))
        val s = Stress("ok", 0, 900, ws, null, null, null, null, null, hr = listOf(HrPoint(0, 92)))
        assertEquals("00:02 · стресс · пульс 92", stressCursor(s, 150 / 900f, utc))
        assertEquals("00:07 · спокойно", stressCursor(s, 450 / 900f, utc))
        assertEquals("00:12 · нет данных", stressCursor(s, 750 / 900f, utc))
        assertEquals(92, hrAt(listOf(HrPoint(0, 92), HrPoint(600, 70)), 299))
        assertNull(hrAt(listOf(HrPoint(0, 92), HrPoint(600, 70)), 300))
        assertEquals(70, hrAt(listOf(HrPoint(0, 92), HrPoint(600, 70)), 600))
    }

    @Test fun hr_scale() {
        assertEquals(53 to 117, hrScale(listOf(HrPoint(0, 58), HrPoint(300, 112), HrPoint(600, 70))))
        assertEquals(50 to 70, hrScale(listOf(HrPoint(0, 60), HrPoint(300, 60))))
        assertNull(hrScale(emptyList()))
    }

    @Test fun hr_segments() {
        val a = HrPoint(0, 60); val b = HrPoint(300, 62); val c = HrPoint(1200, 70); val d = HrPoint(2400, 80)
        assertEquals(listOf(listOf(a, b, c), listOf(d)), hrSegments(listOf(c, a, d, b)))
        assertEquals(emptyList<List<HrPoint>>(), hrSegments(emptyList()))
    }
}
