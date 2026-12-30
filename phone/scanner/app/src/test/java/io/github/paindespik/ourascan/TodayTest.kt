package io.github.paindespik.ourascan

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class TodayTest {
    private val full = """
    {"generated": 1796702333, "day": "2026-12-08",
     "illness": {"alert": true, "text": "Похоже на начало болезни"},
     "scores": {"sleep": {"score": 65, "rating": "обратить внимание", "calibration": null},
                "readiness": {"score": null, "rating": null, "provisional": true, "weak": ["HRV", "сон"],
                              "calibration": "калибровка: нужно ещё 3 ночи"}},
     "sleep": {"bedtime": "23:41", "wake_time": "06:20", "total_min": 327, "norm_total_min": 422.5,
               "norm_bedtime": "23:45", "efficiency": 82.1,
               "wakes": [{"start": "00:37", "end": "00:42", "min": 5.5}],
               "awakenings": 6, "stages": {"deep": 5, "rem": 78, "light": 244, "awake": 71},
               "hypnogram": {"start": 1796676096, "epoch_s": 30, "stages": "WWLLDDRRX"}},
     "vitals": {"hr_min": 61.0, "norm_hr_min": 61.0, "hrv": 23.5, "norm_hrv": 27.0, "temp_dev": -0.12},
     "plan": {"level": 2, "nap": true, "reason": "недосып 96 мин",
              "steps": ["сон до 20 мин до 15:00", "нидра 16:00–18:00"]},
     "stress": {"status": "ok", "t0": 1796700000, "t1": 1796703000,
                "windows": [[1796700000, 2, "ok"], [1796700300, null, "move"]],
                "minutes": {"stress": 10, "recovery": 5, "none": 0, "move": 5}, "hrv_share": 0.25,
                "hr": [[1796700000, 72], [1796700300, 88.4], [1], "x"], "hr_last": {"bpm": 90, "t": 1796700540}},
     "activity": {"steps": 4200, "low_min": 30, "medium_min": 12, "high_min": 0, "active_kcal": 180, "total_kcal": 1900, "steps_k": 1.648},
     "battery": 27,
     "week": {"nights": [{"night": "2026-12-07", "total_min": null, "sleep_score": null, "source": null},
                         {"night": "2026-12-08", "total_min": 327, "sleep_score": 65, "source": "ring"}],
              "norm_total_min": 422.5},
     "voice": [{"id": 12, "kind": "night", "day": "2026-12-08", "created": 1796700100, "duration_s": 65},
               {"id": 9, "kind": "week", "day": "2026-12-05", "created": 1796400000, "duration_s": 170.5}],
     "recovery": [{"id": "golovin", "title": "Йога-нидра — Головин", "subtitle": "18 мин", "duration_s": 1097.48,
                   "size": 17564360, "sha256": "b6cbb45e26f982d6253c06beba1633b1fa8ea1a86f4f93cf0c95c1555c85c310"}],
     "refreshed": true}
    """

    @Test fun parsesFullAnswer() {
        val t = TodayParser.parse(full)!!
        assertEquals(1796702333L, t.generated)
        assertEquals("2026-12-08", t.day)
        assertTrue(t.illnessAlert)
        assertEquals("Похоже на начало болезни", t.illnessText)
        val sc = t.scores!!
        assertEquals(65, sc.sleep)
        assertEquals("обратить внимание", sc.sleepRating)
        assertNull(sc.readiness)
        assertTrue(sc.provisional)
        assertEquals(listOf("HRV", "сон"), sc.weak)
        assertEquals("калибровка: нужно ещё 3 ночи", sc.readinessCalibration)
        val s = t.sleep!!
        assertEquals("23:41", s.bedtime)
        assertEquals(327, s.totalMin)
        assertEquals(422.5, s.normTotalMin!!, 1e-9)
        assertEquals(82.1, s.efficiency!!, 1e-9)
        assertEquals(1, s.wakes.size)
        assertEquals("00:37", s.wakes[0].start)
        assertEquals(6, s.awakenings)
        assertEquals(5, s.deep)
        assertEquals(78, s.rem)
        assertEquals(1796676096L, s.hypStart)
        assertEquals(30, s.epochS)
        assertEquals("WWLLDDRRX", s.hypStages)
        assertEquals(23.5, t.vitals!!.hrv!!, 1e-9)
        assertEquals(-0.12, t.vitals!!.tempDev!!, 1e-9)
        assertEquals(2, t.plan!!.steps.size)
        assertTrue(t.plan!!.nap)
        val st = t.stress!!
        assertEquals("ok", st.status)
        assertEquals(2, st.windows.size)
        assertEquals(StressWindow(1796700000L, 2, "ok"), st.windows[0])
        assertNull(st.windows[1].zone)
        assertEquals(10, st.stressMin)
        assertEquals(5, st.recoveryMin)
        assertEquals(listOf(HrPoint(1796700000L, 72), HrPoint(1796700300L, 88)), st.hr)
        assertEquals(HrPoint(1796700540L, 90), st.hrLast)
        assertEquals(4200, t.activity!!.steps)
        assertEquals(1.648, t.activity!!.stepsK!!, 1e-9)
        assertEquals(27, t.battery)
        assertEquals(2, t.week.size)
        assertNull(t.week[0].totalMin)
        assertEquals(65, t.week[1].sleepScore)
        assertEquals(422.5, t.weekNormMin!!, 1e-9)
        assertEquals(listOf(Voice(12L, "night", "2026-12-08", 1796700100L, 65.0),
            Voice(9L, "week", "2026-12-05", 1796400000L, 170.5)), t.voice)
        assertEquals(listOf(Track("golovin", "Йога-нидра — Головин", "18 мин", 1097.48, 17564360L,
            "b6cbb45e26f982d6253c06beba1633b1fa8ea1a86f4f93cf0c95c1555c85c310")), t.recovery)
    }

    @Test fun parsesActivityWeek() {
        val t = TodayParser.parse("""{"generated": 1, "day": "d", "activity": {
            "steps": 4200, "points": 63, "hr_bonus": 3,
            "week": {"start": "2026-12-07", "goal": 600, "points": 312, "days": [20, 80, 5, 0, 0, null, null],
                     "share": 0.428, "status": "on_track", "gap": 0.0},
            "segments": [{"start": 1796700000, "end": 1796701200, "min": 20, "met": 4.5,
                          "hr": 102, "hr_max": 118, "points": 25, "label": "workout"},
                         {"start": 1796702000, "end": 1796703200, "min": 20, "met": 3.2,
                          "hr": null, "hr_max": null, "points": 20, "label": null}]}}""")!!
        val a = t.activity!!
        assertEquals(63, a.points)
        assertEquals(3, a.hrBonus)
        assertEquals(ActWeek("2026-12-07", 600, 312, listOf(20, 80, 5, 0, 0, null, null),
            0.428, "on_track", 0.0), a.week)
        assertEquals(2, a.segments.size)
        assertEquals(ActSegment(1796700000L, 1796701200L, 20, 4.5, 102, 118, 25, "workout"), a.segments[0])
        assertNull(a.segments[1].label)
        assertEquals(20, a.segments[1].points)
    }

    @Test fun oldServerWithoutWeekGivesNull() {
        val t = TodayParser.parse("""{"generated": 1, "day": "d", "activity": {"steps": 100, "low_min": 5,
            "medium_min": 0, "high_min": 0, "active_kcal": 1, "total_kcal": 2}}""")!!
        val a = t.activity!!
        assertNull(a.week)
        assertNull(a.points)
        assertNull(a.hrBonus)
        assertTrue(a.segments.isEmpty())
        assertEquals(100, a.steps)
    }

    @Test fun unknownStatusGivesNull() {
        val t = TodayParser.parse("""{"generated": 1, "day": "d", "activity": {
            "week": {"start": "2026-12-07", "goal": 600, "points": 312, "days": [1, 2, 3, 4, 5, 6, 7],
                     "share": 0.5, "status": "sleepy", "gap": 0.1}}}""")!!
        assertNull(t.activity!!.week)
    }

    @Test fun recoveryMissingOrBroken() {
        assertTrue(TodayParser.parse("""{"generated": 1, "day": "d"}""")!!.recovery.isEmpty())
        assertTrue(TodayParser.parse("""{"generated": 1, "day": "d", "recovery": {}}""")!!.recovery.isEmpty())
        val sha = "a".repeat(64)
        val t = TodayParser.parse("""{"generated": 1, "day": "d", "recovery": [5, "x",
            {"id": "Bad", "title": "t", "duration_s": 1, "size": 1, "sha256": "$sha"},
            {"id": "../x", "title": "t", "duration_s": 1, "size": 1, "sha256": "$sha"},
            {"id": "a", "title": "t", "duration_s": 1, "size": 0, "sha256": "$sha"},
            {"id": "b", "title": "t", "duration_s": 1, "size": 5, "sha256": "zz"},
            {"id": "c", "duration_s": 1, "size": 5, "sha256": "$sha"},
            {"id": "ok", "title": "T", "duration_s": null, "size": 5, "sha256": "$sha"}]}""")!!
        assertEquals(listOf(Track("ok", "T", "", 0.0, 5L, sha)), t.recovery)
    }

    @Test fun parseFoodNullWhenMissing() {
        assertNull(TodayParser.parse("""{"generated": 1, "day": "d"}""")!!.food)
    }

    @Test fun parseFoodNull() {
        assertNull(TodayParser.parse("""{"generated": 1, "day": "d", "food": null}""")!!.food)
    }

    @Test fun parseFoodFull() {
        val t = TodayParser.parse("""{"generated": 1, "day": "2026-12-10", "food": {
            "weight": {"avg": 77.9, "last": 77.8, "last_day": "2026-12-10", "sparse": false,
                       "line": 78.1, "zone": "green", "d": -0.2},
            "plan": {"goal_kg": 69, "goal_day": "2027-04-30"},
            "treats": {"week": 3, "used": 1, "left": 2},
            "marks_today": [{"id": 5, "kind": "guests",
                             "what": {"at": "19:00", "plan": "2 кружки", "limit": 2}, "at": 1796900000}],
            "guests_today": "19:00",
            "guests": {"at": "19:00", "plan": "2 кружки", "limit": 2, "count": 1},
            "rules": [{"id": 1, "if": "гости", "then": "число заранее", "active": true}],
            "risk": {"level": "high", "reasons": ["недосып", "стресс днём"]},
            "late_meal": {"show": true, "sig": false},
            "streak": {"current": 5, "best": 7, "freezes_left": 1, "today_done": true,
                       "frozen": ["2026-12-04"]}}}""")!!
        val f = t.food!!
        assertEquals("green", f.weight!!.zone)
        assertEquals(77.9, f.weight!!.avg!!, 1e-9)
        assertEquals(-0.2, f.weight!!.d!!, 1e-9)
        assertFalse(f.weight!!.sparse!!)
        assertEquals(69.0, f.goalKg!!, 1e-9)
        assertEquals("2027-04-30", f.goalDay)
        assertEquals(Treats(3, 1, 2), f.treats)
        assertEquals("19:00", f.guestsToday)
        assertEquals(Guests("19:00", "2 кружки", 2, 1), f.guests)
        assertEquals("high", f.risk!!.level)
        assertEquals(listOf("недосып", "стресс днём"), f.risk!!.reasons)
        assertEquals(1, f.rules.size)
        assertEquals("гости", f.rules[0].ifText)
        assertEquals("число заранее", f.rules[0].thenText)
        assertTrue(f.rules[0].active)
        assertTrue(f.lateMealShow)
        assertEquals(false, f.lateMealSig)
        assertEquals(5, f.streak!!.current)
        assertEquals(7, f.streak!!.best)
        assertEquals(1, f.streak!!.freezesLeft)
        assertTrue(f.streak!!.todayDone)
        assertEquals(listOf("2026-12-04"), f.streak!!.frozen)
    }

    // T5: блок body — средние и дельты жира и сухой массы
    @Test fun parseFoodBody() {
        val t = TodayParser.parse("""{"generated": 1, "day": "2026-12-10", "food": {
            "body": {"fat_pct": {"avg": 24.2, "n": 4, "prev_avg": 24.6, "prev_n": 4, "delta": -0.4},
                     "lean_kg": {"avg": 58.8, "n": 4, "prev_avg": 58.7, "prev_n": 4, "delta": 0.1},
                     "fat_kg": {"avg": 23.0, "n": 4, "prev_avg": 23.3, "prev_n": 4, "delta": -0.3},
                     "sparse": false, "muscle_warning": true, "warning_text": "w"}}}""")!!
        val b = t.food!!.body!!
        assertEquals(24.2, b.fatPct!!, 1e-9)
        assertEquals(-0.4, b.fatDelta!!, 1e-9)
        assertEquals(58.8, b.leanKg!!, 1e-9)
        assertEquals(0.1, b.leanDelta!!, 1e-9)
        assertFalse(b.sparse)
        assertTrue(b.muscleWarning)
    }

    @Test fun parseFoodBodyMissingOrNull() {
        assertNull(TodayParser.parse("""{"generated": 1, "day": "d",
            "food": {"weight": {"avg": 77.9}}}""")!!.food!!.body)
        assertNull(TodayParser.parse("""{"generated": 1, "day": "d",
            "food": {"body": null}}""")!!.food!!.body)
        val b = TodayParser.parse("""{"generated": 1, "day": "d", "food": {"body": {
            "fat_pct": {"avg": null, "n": 0, "prev_avg": null, "prev_n": 0, "delta": null},
            "lean_kg": {"avg": null, "n": 0, "prev_avg": null, "prev_n": 0, "delta": null},
            "sparse": true, "muscle_warning": false}}}""")!!.food!!.body!!
        assertNull(b.fatPct)
        assertNull(b.leanKg)
        assertTrue(b.sparse)
        assertFalse(b.muscleWarning)
    }

    @Test fun voiceFoodKind() {
        val t = TodayParser.parse("""{"generated": 1, "day": "d", "voice": [
            {"id": 4, "kind": "food", "day": "d", "created": 7, "duration_s": 90}]}""")!!
        assertEquals(listOf(Voice(4L, "food", "d", 7L, 90.0)), t.voice)
    }

    @Test fun voiceMissingOrBroken() {
        assertTrue(TodayParser.parse("""{"generated": 1, "day": "d"}""")!!.voice.isEmpty())
        assertTrue(TodayParser.parse("""{"generated": 1, "day": "d", "voice": "x"}""")!!.voice.isEmpty())
        val t = TodayParser.parse("""{"generated": 1, "day": "d", "voice": [
            5, {"kind": "night"}, {"id": 1, "kind": "morning", "day": "d", "created": 1, "duration_s": 3},
            {"id": "2", "kind": "night", "day": "d", "created": 1, "duration_s": 3},
            {"id": 3, "kind": "steps", "day": "d", "created": 7, "duration_s": null}]}""")!!
        assertEquals(listOf(Voice(3L, "steps", "d", 7L, 0.0)), t.voice)
    }

    @Test fun nullBlocks() {
        val t = TodayParser.parse("""{"generated": 5, "day": "2026-12-08", "illness": {"alert": false, "text": null},
            "scores": null, "sleep": null, "vitals": null, "plan": null,
            "stress": {"status": "no_day_data", "t0": 1, "t1": 1, "windows": [], "minutes": {}, "hrv_share": 0.0},
            "activity": null, "battery": null, "week": {"nights": [], "norm_total_min": null}}""")!!
        assertNull(t.sleep)
        assertNull(t.scores)
        assertNull(t.vitals)
        assertNull(t.activity)
        assertNull(t.battery)
        assertFalse(t.illnessAlert)
        assertEquals("no_day_data", t.stress!!.status)
        assertTrue(t.stress!!.windows.isEmpty())
        assertTrue(t.stress!!.hr.isEmpty())
        assertNull(t.stress!!.hrLast)
    }

    @Test fun brokenJson() {
        assertNull(TodayParser.parse(""))
        assertNull(TodayParser.parse("{\"generated\": "))
        assertNull(TodayParser.parse("<html>login</html>"))
        assertNull(TodayParser.parse("[1, 2]"))
        assertNull(TodayParser.parse("{\"day\": \"2026-12-08\"}"))   // без generated
        assertNull(TodayParser.parse("{\"generated\": 1, \"day\": 5, \"sleep\": {\"total_min\": \"x\"}} trailing"))
    }

    @Test fun wrongTypesInsideBlockDontCrash() {
        val t = TodayParser.parse("""{"generated": 1, "day": "d", "sleep": {"total_min": "x", "wakes": 3,
            "hypnogram": "no"}, "stress": {"windows": [[1], "x", [2, 1, "ok"]]}, "week": []}""")
        assertNotNull(t)
        assertNull(t!!.sleep!!.totalMin)
        assertTrue(t.sleep!!.wakes.isEmpty())
        assertEquals("", t.sleep!!.hypStages)
        assertEquals(listOf(StressWindow(2L, 1, "ok")), t.stress!!.windows)
        assertTrue(t.week.isEmpty())
    }

    @Test fun miniJsonEscapes() {
        assertEquals(mapOf("a" to "x\"y\nЖ"), MiniJson.parse("{\"a\": \"x\\\"y\\n\\u0416\"}"))
        assertEquals(listOf(1.0, -2.5, 1e3, true, false, null), MiniJson.parse("[1, -2.5, 1e3, true, false, null]"))
    }

    @Test fun dueForFetch() {
        val m = 60_000L
        assertTrue(Today.dueForFetch(0L, 1_000_000_000L))
        assertFalse(Today.dueForFetch(100 * m, 129 * m))
        assertTrue(Today.dueForFetch(100 * m, 130 * m))
        assertTrue(Today.dueForFetch(200 * m, 100 * m))   // часы назад (сменили время) — обновить
    }
}
