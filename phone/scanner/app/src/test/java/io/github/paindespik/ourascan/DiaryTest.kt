package io.github.paindespik.ourascan

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.LocalDateTime
import java.time.ZoneId

class DiaryTest {
    private val msk = ZoneId.of("Europe/Moscow")
    private fun dayFor(t: Long) = Diary.dayFor(t, msk)
    private fun notify(t: Long, i: DiaryInfo?, d: String?, n: String?) = Diary.shouldNotify(t, i, d, n, msk)
    private fun at(s: String): Long = LocalDateTime.parse(s).atZone(msk).toInstant().toEpochMilli()

    @Test fun dayForEveningIsSameDay() = assertEquals("2026-12-09", dayFor(at("2026-12-09T23:50")))
    @Test fun dayForBefore6IsYesterday() = assertEquals("2026-12-08", dayFor(at("2026-12-09T05:59")))
    @Test fun dayForAt6IsToday() = assertEquals("2026-12-09", dayFor(at("2026-12-09T06:00")))

    @Test fun notifyWindow() {
        assertFalse(notify(at("2026-12-09T21:29"), null, null, null))
        assertTrue(notify(at("2026-12-09T21:30"), null, null, null))
        assertTrue(notify(at("2026-12-10T02:00"), null, null, null))
        assertFalse(notify(at("2026-12-10T06:00"), null, null, null))
        assertFalse(notify(at("2026-12-09T12:00"), null, null, null))
    }

    @Test fun notifyOncePerDay() {
        val now = at("2026-12-09T22:00")
        assertFalse(notify(now, null, "2026-12-09", null))
        assertFalse(notify(now, null, null, "2026-12-09"))
        assertTrue(notify(now, null, "2026-12-08", "2026-12-08"))
        // ночью 02:00 день — вчерашний: отметка за вчера гасит
        assertFalse(notify(at("2026-12-10T02:00"), null, null, "2026-12-09"))
    }

    @Test fun answeredOnServerStopsNotify() {
        val now = at("2026-12-09T22:00")
        assertFalse(notify(now, DiaryInfo("2026-12-09", true, mapOf("walk" to "1")), null, null))
        assertTrue(notify(now, DiaryInfo("2026-12-09", false, emptyMap()), null, null))
        assertTrue(notify(now, DiaryInfo("2026-12-08", true, mapOf("walk" to "1")), null, null))
    }

    @Test fun bodyRoundTripsThroughMiniJson() {
        val note = "соседи \"шумели\"\nпотом \\ тишина\t\u0001"
        val m = MiniJson.parse(Diary.body("2026-12-09", mapOf("caffeine_last" to "14:30", "walk" to "1"), note)) as Map<*, *>
        assertEquals("2026-12-09", m["day"])
        assertEquals(mapOf("caffeine_last" to "14:30", "walk" to "1"), m["factors"])
        assertEquals(note, m["note"])
    }

    @Test fun isEmpty() {
        assertTrue(Diary.isEmpty(emptyMap(), "  "))
        assertTrue(Diary.isEmpty(mapOf("walk" to " "), ""))
        assertFalse(Diary.isEmpty(mapOf("walk" to "0"), ""))
        assertFalse(Diary.isEmpty(emptyMap(), "устал"))
    }

    @Test fun todayParserReadsDiary() {
        val t = TodayParser.parse("""{"generated": 1, "day": "2026-12-09",
            "diary": {"day": "2026-12-09", "answered": true, "factors": {"walk": "1", "mind_load": "3", "x": 5}}}""")!!
        assertEquals(DiaryInfo("2026-12-09", true, mapOf("walk" to "1", "mind_load" to "3")), t.diary)
    }

    @Test fun todayParserWithoutDiary() {
        assertNull(TodayParser.parse("""{"generated": 1, "day": "2026-12-09"}""")!!.diary)
        assertNull(TodayParser.parse("""{"generated": 1, "diary": {"answered": true}}""")!!.diary)
    }

    @Test fun dayAndWindowFollowGivenZone() {
        // 21:30 по Нью-Йорку — окно дневника там, а не по Москве
        val ny = ZoneId.of("America/New_York")
        val t = LocalDateTime.parse("2026-12-09T21:30").atZone(ny).toInstant().toEpochMilli()
        assertEquals("2026-12-09", Diary.dayFor(t, ny))
        assertTrue(Diary.shouldNotify(t, null, null, null, ny))
        assertFalse(Diary.shouldNotify(t - 3_600_000, null, null, null, ny))
    }
}
