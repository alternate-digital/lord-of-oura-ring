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
    private fun at(s: String): Long = LocalDateTime.parse(s).atZone(msk).toInstant().toEpochMilli()

    @Test fun dayForEveningIsSameDay() = assertEquals("2026-12-09", dayFor(at("2026-12-09T23:50")))
    @Test fun dayForBefore6IsYesterday() = assertEquals("2026-12-08", dayFor(at("2026-12-09T05:59")))
    @Test fun dayForAt6IsToday() = assertEquals("2026-12-09", dayFor(at("2026-12-09T06:00")))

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

    @Test fun dayFollowsGivenZone() {
        // 05:30 по Нью-Йорку — ещё вчерашний вечер там, хотя по Москве уже день
        val ny = ZoneId.of("America/New_York")
        val t = LocalDateTime.parse("2026-12-10T05:30").atZone(ny).toInstant().toEpochMilli()
        assertEquals("2026-12-09", Diary.dayFor(t, ny))
        assertEquals("2026-12-10", Diary.dayFor(t, msk))
    }

    @Test fun noCaffeineTogglesZero() {
        assertEquals("0", Diary.toggleNone(null))
        assertEquals("0", Diary.toggleNone("15:30"))
        assertNull(Diary.toggleNone("0"))
    }

    @Test fun caffeineTimeOnlyForHhMm() {
        assertEquals("15:30", Diary.timeOf("15:30"))
        assertNull(Diary.timeOf("0"))
        assertNull(Diary.timeOf(null))
        assertNull(Diary.timeOf("1"))
    }

    /** Чипы «что подтолкнуло» уходят в trigger только при отступлении (rules=0). */
    @Test fun triggerWrittenOnlyWhenRulesBroken() {
        fun factors(body: String) = (MiniJson.parse(body) as Map<*, *>)["factors"] as Map<*, *>
        val broke = factors(Diary.body("2026-12-09", mapOf("rules" to "0"), "", listOf("голод", "компания")))
        assertEquals("голод, компания", broke["trigger"])
        val kept = factors(Diary.body("2026-12-09", mapOf("rules" to "1"), "", listOf("голод", "компания")))
        assertNull(kept["trigger"])
        assertNull(factors(Diary.body("2026-12-09", emptyMap(), "", listOf("голод")))["trigger"])
        val long = factors(Diary.body("2026-12-09", mapOf("rules" to "0"), "", listOf("х".repeat(140))))
        assertEquals(100, (long["trigger"] as String).length)
    }
}
