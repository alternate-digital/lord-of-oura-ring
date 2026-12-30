package io.github.paindespik.ourascan

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.util.TimeZone

class TodayTextTest {

    @org.junit.Before fun ruLang() { L10n.lang = Lang.RU }
    @org.junit.After fun resetLang() { L10n.lang = Lang.EN }
    private val msk = TimeZone.getTimeZone("Europe/Moscow")

    @Test fun hoursMinutes() {
        assertEquals("5 ч 27 мин", TodayText.hm(327))
        assertEquals("45 мин", TodayText.hm(45))
        assertEquals("7 ч", TodayText.hm(420))
        assertEquals("—", TodayText.hm(null))
    }

    @Test fun scores() {
        val sc = Scores(65, "обратить внимание", null, null, null, true, listOf("HRV", "сон"), "калибровка: нужно ещё 3 ночи")
        assertEquals(listOf("Оценка сна 65 (обратить внимание)", "Готовность: калибровка: нужно ещё 3 ночи"),
            TodayText.scores(sc))
        val sc2 = Scores(null, null, "калибровка сна", 78, "хорошо", true, listOf("HRV"), null)
        assertEquals(listOf("Оценка сна: калибровка сна", "Готовность 78 (хорошо), предварительно; слабое: HRV"),
            TodayText.scores(sc2))
    }

    @Test fun sleepLines() {
        val s = Sleep("23:41", "06:20", 327, 422.5, "23:45", 82.1,
            listOf(Wake("00:37", "00:42", 5.5)), 6, 5, 78, 244, 71, 1L, 30, "WL")
        assertEquals(listOf(
            "Отбой 23:41 (обычно 23:45), подъём 06:20",
            "Всего 5 ч 27 мин — меньше нормы на 1 ч 36 мин (норма 7 ч 3 мин)",
            "Эффективность 82 %, пробуждений 6",
            "Долгие пробуждения: 00:37–00:42",
            "Глубокий 5 мин, REM 1 ч 18 мин, лёгкий 4 ч 4 мин, бодрствование 1 ч 11 мин",
        ), TodayText.sleep(s))
        val bare = Sleep(null, null, 400, null, null, null, emptyList(), null, null, null, null, null, null, 30, "")
        assertEquals(listOf("Всего 6 ч 40 мин"), TodayText.sleep(bare))
    }

    @Test fun vitals() {
        assertEquals(listOf("Пульс мин. 61 (норма 61)", "HRV 31 мс (норма 27)", "Температура −0,1 °C от нормы"),
            TodayText.vitals(Vitals(61.0, 61.0, 30.5, 27.0, -0.12)))
        assertEquals(listOf("Пульс мин. 58", "Температура +0,4 °C от нормы"),
            TodayText.vitals(Vitals(58.0, null, null, null, 0.36)))
    }

    @Test fun stressSummary() {
        val none = Stress("no_day_data", 0, 0, emptyList(), null, null, null, null, 0.0)
        assertEquals("Стресс: мало данных за день (кольцо снято или на зарядке)", TodayText.stress(none))
        val ok = Stress("ok", 0, 0, emptyList(), 70, 25, 40, 15, 0.5)
        assertEquals("Стресс 1 ч 10 мин, восстановление 25 мин, движение 15 мин, нет данных 40 мин", TodayText.stress(ok))
        assertEquals("Стресс: нет данных", TodayText.stress(null))
    }

    @Test fun activityLine() {
        assertEquals("Шаги 4200; активность: лёгкая 30 мин, средняя 12 мин, высокая 0 мин; 180 ккал активных",
            TodayText.activity(Activity(4200, 30, 12, 0, 180, 1900)))
        assertEquals("Шаги: нет данных", TodayText.activity(null))
    }

    @Test fun activityRingK() {
        assertEquals("Шаги 4200 (кольцо ×1,6); активность: лёгкая 30 мин, средняя 12 мин, высокая 0 мин; 180 ккал активных",
            TodayText.activity(Activity(4200, 30, 12, 0, 180, 1900, stepsK = 1.6)))
        assertEquals("", TodayText.ringK(null))
        assertEquals("", TodayText.ringK(1.04))
        assertEquals("", TodayText.ringK(0.96))
        assertEquals(" (кольцо ×0,7)", TodayText.ringK(0.7))
        assertEquals(" (кольцо ×1,6)", TodayText.ringK(1.648))
    }

    @Test fun activityPointsLine() {
        val w = ActWeek("2026-12-07", 600, 340, listOf(80, 60, null, null, null, null, null),
            0.3, "behind", 0.1)
        assertEquals("12 баллов сегодня · неделя 340 из 600",
            TodayText.activityPoints(Activity(4200, 30, 12, 0, 180, 1900, points = 12, week = w)))
        assertNull(TodayText.activityPoints(Activity(4200, 30, 12, 0, 180, 1900)))
        assertNull(TodayText.activityPoints(null))
    }

    @Test fun segmentLine() {
        // 17:33–18:46 МСК 08.12.2026
        val s = ActSegment(1796740380L, 1796744760L, 73, 4.5, 96, 110, 92, "house")
        assertEquals("17:33–18:46 · 73 мин · MET 4,5 · пульс 96 · по дому", TodayText.segment(s, msk))
        assertEquals("17:33–18:46 · 73 мин · MET 4,5 · пульс 96 · что это было?",
            TodayText.segment(s.copy(label = null), msk))
        assertEquals("17:33–18:46 · 73 мин · что это было?",
            TodayText.segment(s.copy(label = null, met = null, hr = null), msk))
        assertEquals("прогулка", TodayText.actLabel("walk"))
        assertNull(TodayText.actLabel("fishing"))
        assertNull(TodayText.actLabel(null))
    }

    @Test fun battery() {
        assertEquals("Заряд кольца 27 % — заряди кольцо", TodayText.battery(27))
        assertEquals("Заряд кольца 80 %", TodayText.battery(80))
        assertNull(TodayText.battery(null))
    }

    @Test fun updated() {
        val day = 1796702333_000L      // 2026-12-08 ~ МСК
        assertTrue(TodayText.updated(day, day + 60_000, msk).startsWith("обновлено "))
        assertEquals("обновлено 09:38", TodayText.updated(1796711880_000L, 1796711880_000L + 3_600_000, msk))
        assertEquals("обновлено 07.12 09:38", TodayText.updated(1796711880_000L - 86_400_000, 1796711880_000L, msk))
        assertEquals("ещё не обновлялось", TodayText.updated(0L, day, msk))
    }

    @Test fun clock() {
        assertEquals("09:38", TodayText.clock(1796711880L, msk))
    }
    @Test fun englishTexts() {
        L10n.lang = Lang.EN
        assertTrue(TodayText.stress(null).startsWith("Stress"))
        assertEquals("5 h 27 min", TodayText.hm(327))
    }

    // /4195: на пузыре «Сон» — сколько было каждой фазы; доля — от времени сна (без бодрствования).
    @Test fun stageLinesForGlassSleep() {
        val s = Sleep(null, null, 485, null, null, null, emptyList(), null, 60, 103, 322, 68, null, 30, "")
        assertEquals(listOf("глубокий 1 ч · 12 %", "REM 1 ч 43 мин · 21 %", "лёгкий 5 ч 22 мин · 66 %", "бодрствование 1 ч 8 мин"),
            TodayText.stageLines(s))
        val bare = Sleep(null, null, 400, null, null, null, emptyList(), null, null, null, null, null, null, 30, "")
        assertEquals(emptyList<String>(), TodayText.stageLines(bare))
        val zero = Sleep(null, null, 0, null, null, null, emptyList(), null, 0, 0, 0, 5, null, 30, "")
        assertEquals(listOf("глубокий 0 мин", "REM 0 мин", "лёгкий 0 мин", "бодрствование 5 мин"), TodayText.stageLines(zero))
    }
}
