package io.github.paindespik.ourascan

import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertSame
import org.junit.Test

/** Стресс по дням: что показать утром, подпись дня, границы ‹ ›, разбор /ingest/stress. */
class StressDaysTest {
    @After fun reset() { L10n.lang = Lang.EN }

    private fun st(day: String, status: String = "ok", n: Int = 1) = Stress(status, 0L, 1L,
        List(n) { StressWindow(it * 300L, 1, "ok") }, 5, 5, 0, 0, 0.5, day = day)

    private fun today(stress: Stress?, prev: Stress?) = Today(1L, "2026-12-12", false, null, null, null, null, null,
        stress, null, null, emptyList(), null, stressPrev = prev)

    @Test fun pickTodayWhenItHasWindows() {
        val s = st("2026-12-12"); val p = st("2026-12-11")
        assertSame(s, StressDays.pick(today(s, p)))
    }

    @Test fun pickYesterdayInTheMorning() {
        val s = st("2026-12-12", "no_day_data", 0); val p = st("2026-12-11")
        assertSame(p, StressDays.pick(today(s, p)))
        val little = st("2026-12-12", "too_little", 2)
        assertSame(p, StressDays.pick(today(little, p)))
    }

    @Test fun pickTodayWhenYesterdayIsEmptyToo() {
        val s = st("2026-12-12", "no_day_data", 0); val p = st("2026-12-11", "no_day_data", 0)
        assertSame(s, StressDays.pick(today(s, p)))
        assertSame(s, StressDays.pick(today(s, null)))
        assertNull(StressDays.pick(null))
    }

    @Test fun labels() {
        L10n.lang = Lang.RU
        assertEquals("Сегодня", StressDays.label("2026-12-12", "2026-12-12"))
        assertEquals("Вчера, 11.12", StressDays.label("2026-12-11", "2026-12-12"))
        assertEquals("10.12", StressDays.label("2026-12-10", "2026-12-12"))
        assertEquals("31.12", StressDays.label("2026-12-31", "2027-01-02"))
        assertEquals("Вчера, 31.12", StressDays.label("2026-12-31", "2027-01-01"))
        assertEquals("?", StressDays.label("?", "2026-12-12"))
        L10n.lang = Lang.EN
        assertEquals("Yesterday, 11.12", StressDays.label("2026-12-11", "2026-12-12"))
    }

    @Test fun prevStopsAtSixtyDays() {
        assertEquals("2026-12-11", StressDays.prev("2026-12-12", "2026-12-12"))
        assertEquals("2026-10-13", StressDays.prev("2026-10-14", "2026-12-12"))   // 12.12 − 60 = 13.10
        assertNull(StressDays.prev("2026-10-13", "2026-12-12"))
        assertNull(StressDays.prev("bad", "2026-12-12"))
    }

    @Test fun nextStopsAtToday() {
        assertEquals("2026-12-12", StressDays.next("2026-12-11", "2026-12-12"))
        assertNull(StressDays.next("2026-12-12", "2026-12-12"))
        assertEquals("2027-01-01", StressDays.next("2026-12-31", "2027-01-01"))
        assertNull(StressDays.next("2026-12-11", ""))
    }

    @Test fun localTakesTodayAndPrevWithoutNetwork() {
        val s = st("2026-12-12"); val p = st("2026-12-11")
        val t = today(s, p)
        assertSame(s, StressDays.local(t, "2026-12-12"))
        assertSame(p, StressDays.local(t, "2026-12-11"))
        assertNull(StressDays.local(t, "2026-12-10"))
        assertNull(StressDays.local(null, "2026-12-12"))
    }

    @Test fun parsesSingleDayAnswer() {
        val s = TodayParser.stressOf("""{"status": "ok", "day": "2026-12-10", "t0": 100, "t1": 400,
            "windows": [[100, 3, "ok"], [400, null, "none"]], "minutes": {"stress": 5, "recovery": 0, "none": 5, "move": 0},
            "hrv_share": 0.5, "hr": [], "hr_last": null}""")!!
        assertEquals("2026-12-10", s.day)
        assertEquals(2, s.windows.size)
        assertEquals(5, s.stressMin)
        assertNull(TodayParser.stressOf("{oops"))
        assertNull(TodayParser.stressOf("[1, 2]"))
    }

    @Test fun todayCarriesStressPrevAndDays() {
        val t = TodayParser.parse("""{"generated": 1, "day": "2026-12-12",
            "stress": {"status": "no_day_data", "day": "2026-12-12", "t0": 5, "t1": 5, "windows": [], "minutes": {}},
            "stress_prev": {"status": "ok", "day": "2026-12-11", "t0": 1, "t1": 2, "windows": [[1, 0, "ok"]], "minutes": {}}}""")!!
        assertEquals("2026-12-12", t.stress!!.day)
        assertEquals("2026-12-11", t.stressPrev!!.day)
        assertEquals("2026-12-11", StressDays.pick(t)!!.day)
        val noPrev = TodayParser.parse("""{"generated": 1, "day": "2026-12-12", "stress_prev": null}""")!!
        assertNull(noPrev.stressPrev)
    }

    @Test fun stressCardLabelsDay() {
        val s = st("2026-12-12").copy(stressMin = 42, recoveryMin = 15)
        val c = FloatCards.stressCard(s, "2026-12-12")
        assertEquals("42 min", c.value)
        assertEquals("Today · rest 15 min", c.sub)
        val y = FloatCards.stressCard(st("2026-12-11"), "2026-12-12")
        assertEquals("Yesterday, 11.12 · rest 5 min", y.sub)
    }

    @Test fun stressCardWhileLoading() {
        val c = FloatCards.stressCard(null, "2026-12-12", "2026-12-01", L10n.t("sd.loading"))
        assertEquals("—", c.value)
        assertEquals("01.12", c.sub)
        assertEquals(listOf("loading…"), c.details)
    }
}
