package io.github.paindespik.ourascan

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import java.util.TimeZone

class FloatCardsTest {

    @org.junit.Before fun ruLang() { L10n.lang = Lang.RU }
    @org.junit.After fun resetLang() { L10n.lang = Lang.EN }
    private fun today(sleepMin: Int, stressMin: Int) = TodayParser.parse("""
    {"generated": 1796702333, "day": "2026-12-08",
     "scores": {"sleep": {"score": 65}, "readiness": {"score": 78}},
     "sleep": {"total_min": $sleepMin, "norm_total_min": 422.5},
     "vitals": {"hr_min": 61.0, "norm_hr_min": 61.0, "hrv": 30.5, "norm_hrv": 27.0},
     "plan": {"level": 2, "nap": true, "steps": ["нидра 16:00"]},
     "stress": {"status": "ok", "minutes": {"stress": $stressMin, "recovery": 5}},
     "activity": {"steps": 4200}}
    """)!!

    // стресс 0 — совсем мелкий, недосып — больше остальных
    @Test fun stressZeroIsTinyAndShortSleepIsBiggest() {
        val a = FloatCards.attention(today(327, 0), 9f)
        assertEquals(8, a.size)
        assertEquals(0f, a[2], 1e-6f)
        assertTrue(a.all { it in 0f..1f })
        assertEquals(0, a.indices.maxByOrNull { a[it] })
    }

    @Test fun longStressGrows() {
        assertTrue(FloatCards.attention(today(430, 90), 9f)[2] > 0.9f)
    }

    @Test fun noDataIsMidSmall() {
        val a = FloatCards.attention(null, 9f)
        assertTrue(a.all { it in 0.1f..0.5f })
    }

    // одно слово в овале; «Быстрое восстановление» → «Рекавери» → «Relax»
    @Test fun labelsAreOneWord() {
        val c = FloatCards.cards(null)
        assertEquals("Relax", c[5].label)
        assertTrue(c.all { ' ' !in it.label })
    }

    // glass14: на карточке «Пульс» — последний дневной замер, нет его — ночной минимум
    @Test fun pulseCardShowsLastReading() {
        val utc = TimeZone.getTimeZone("UTC")
        val t = TodayParser.parse("""{"generated": 5, "day": "2026-12-08",
            "vitals": {"hr_min": 61.0, "norm_hr_min": 60.0, "hrv": 30.5},
            "stress": {"status": "ok", "t0": 0, "t1": 900, "windows": [], "minutes": {},
                       "hr": [[0, 70]], "hr_last": {"bpm": 92, "t": 52500}}}""")!!
        val c = FloatCards.cards(t, utc)[3]
        assertEquals("92", c.value)
        assertEquals("в 14:35", c.sub)
        assertEquals("Сейчас 92 (замер 14:35)", c.details[0])
        assertEquals("Пульс мин. 61 (норма 60)", c.details[1])
        val old = FloatCards.cards(today(400, 0), utc)[3]
        assertEquals("61", old.value)
        assertEquals("HRV 31", old.sub)
    }

    private fun withBattery(pct: Int?, voice: String = "[]") = TodayParser.parse("""
    {"generated": 1796702333, "day": "2026-12-08", ${pct?.let { "\"battery\": $it," } ?: ""}
     "voice": $voice}
    """)!!

    // glass16: заряд — пузырь; меньше заряда — больше пузырь
    @Test fun batteryBubbleGrowsAsChargeDrops() {
        val a90 = FloatCards.attention(withBattery(90), 12f)[FloatCards.BATTERY]
        val a40 = FloatCards.attention(withBattery(40), 12f)[FloatCards.BATTERY]
        val a10 = FloatCards.attention(withBattery(10), 12f)[FloatCards.BATTERY]
        val a0 = FloatCards.attention(withBattery(0), 12f)[FloatCards.BATTERY]
        assertTrue(a90 < a40 && a40 < a10 && a10 <= a0)
        assertTrue(a90 < 0.15f && a10 > 0.85f && a0 <= 1f)
        assertTrue(FloatCards.attention(withBattery(null), 12f)[FloatCards.BATTERY] < 0.2f)
    }

    @Test fun batteryCard() {
        val c = FloatCards.cards(withBattery(23))
        assertEquals(8, c.size)
        assertEquals("Заряд", c[FloatCards.BATTERY].label)
        assertEquals("23 %", c[FloatCards.BATTERY].value)
        assertEquals("—", FloatCards.cards(withBattery(null))[FloatCards.BATTERY].value)
        assertEquals(FloatCards.ALARM_TINT, FloatCards.cards(withBattery(10))[FloatCards.BATTERY].tint)
        assertTrue(FloatCards.ALARM_TINT != c[FloatCards.BATTERY].tint)
    }

    // ≤ 10 % — красный и пульсирует
    @Test fun batteryAlarmAtTenPercent() {
        assertTrue(FloatCards.batteryAlarm(10))
        assertTrue(FloatCards.batteryAlarm(0))
        assertTrue(!FloatCards.batteryAlarm(11))
        assertTrue(!FloatCards.batteryAlarm(null))
    }

    @Test fun pulseBreathesAroundOne() {
        assertEquals(1f, FloatCards.pulse(0f), 1e-6f)
        val v = (0..200).map { FloatCards.pulse(it / 50f) }
        assertTrue(v.all { it in 0.9f..1.1f })
        assertTrue(v.maxOrNull()!! > 1.05f && v.minOrNull()!! < 0.95f)
    }

    // голос ассистента на стекле: новый непрослушанный — крупнее
    @Test fun assistantBubble() {
        val one = """[{"id": 7, "kind": "night", "day": "2026-12-08", "created": 1796702000, "duration_s": 65}]"""
        val t = withBattery(80, one)
        val c = FloatCards.cards(t)[FloatCards.VOICE]
        assertEquals("Самочувствие", c.label)
        assertEquals("утро", c.value)
        val fresh = FloatCards.attention(t, 12f, heardVoice = 0L)[FloatCards.VOICE]
        val heard = FloatCards.attention(t, 12f, heardVoice = 7L)[FloatCards.VOICE]
        val none = FloatCards.attention(withBattery(80), 12f)[FloatCards.VOICE]
        assertTrue(fresh > heard && heard > none)
        assertEquals("—", FloatCards.cards(withBattery(80))[FloatCards.VOICE].value)
    }

    // новое сообщение ассистента — пузырь «Самочувствие» на 40 % экрана (высота овала 0,4·min(w, h))
    @Test fun freshVoiceBubbleIsBig() {
        val one = """[{"id": 7, "kind": "night", "day": "2026-12-08", "created": 1796702000, "duration_s": 65}]"""
        val t = withBattery(80, one)
        val att = FloatCards.attention(t, 12f, heardVoice = 0L)
        val big = FloatCards.sizes(att, FloatCards.freshVoice(t, 0L))
        assertEquals(0.40f, 2f * FloatCards.HOMES[FloatCards.VOICE].r * big[FloatCards.VOICE], 1e-4f)
        assertEquals(0.6f + 0.8f * att[0], big[0], 1e-6f)
        assertTrue(FloatCards.freshVoice(t, 0L))
        assertFalse(FloatCards.freshVoice(t, 7L))
        assertFalse(FloatCards.freshVoice(withBattery(80), 0L))
        val heard = FloatCards.sizes(FloatCards.attention(t, 12f, heardVoice = 7L), false)
        assertTrue(heard[FloatCards.VOICE] * FloatCards.HOMES[FloatCards.VOICE].r < 0.15f)
    }

    @Test fun voiceRowLabel() {
        val v = Voice(7, "night", "2026-12-08", 0, 65.0)
        assertEquals("▶  Утро — разбор ночи, 1 мин 5 с", FloatCards.voiceRow(v, loading = false, failed = false, playing = null))
        assertEquals("❚❚  Утро — разбор ночи, 1 мин 5 с", FloatCards.voiceRow(v, false, false, true))
        assertEquals("▶  Утро — разбор ночи, 1 мин 5 с", FloatCards.voiceRow(v, false, false, false))
        assertEquals("загружаю…  Утро — разбор ночи, 1 мин 5 с", FloatCards.voiceRow(v, true, false, null))
        assertEquals("не загрузилось  Утро — разбор ночи, 1 мин 5 с", FloatCards.voiceRow(v, false, true, null))
    }

    @Test fun attentionTakesLocalHour() {
        // шаги «к часу» считаются по местному времени телефона, не по Москве
        val a = FloatCards.attention(today(327, 0), hourLocal = 14f)
        val b = FloatCards.attention(today(327, 0), 14f)
        assertEquals(b, a)
    }
    @Test fun englishLabels() {
        L10n.lang = Lang.EN
        assertEquals("Sleep", FloatCards.cards(null)[0].label)
    }
}
