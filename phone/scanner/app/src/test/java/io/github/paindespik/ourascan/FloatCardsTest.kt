package io.github.paindespik.ourascan

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.util.TimeZone
import kotlin.math.hypot

class FloatCardsTest {

    @org.junit.Before fun ruLang() { L10n.lang = Lang.RU }
    @org.junit.After fun resetLang() { L10n.lang = Lang.EN }
    private fun today(sleepMin: Int, stressMin: Int) = TodayParser.parse("""
    {"generated": 1796702333, "day": "2026-12-08",
     "scores": {"sleep": {"score": 65}, "readiness": {"score": 78}},
     "sleep": {"total_min": $sleepMin, "norm_total_min": 422.5},
     "vitals": {"hr_min": 61.0, "norm_hr_min": 61.0, "hrv": 23.5, "norm_hrv": 27.0},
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
            "vitals": {"hr_min": 61.0, "norm_hr_min": 60.0, "hrv": 23.5},
            "stress": {"status": "ok", "t0": 0, "t1": 900, "windows": [], "minutes": {},
                       "hr": [[0, 70]], "hr_last": {"bpm": 92, "t": 52500}}}""")!!
        val c = FloatCards.cards(t, utc)[3]
        assertEquals("92", c.value)
        assertEquals("в 14:35", c.sub)
        assertEquals("Сейчас 92 (замер 14:35)", c.details[0])
        assertEquals("Пульс мин. 61 (норма 60)", c.details[1])
        val old = FloatCards.cards(today(400, 0), utc)[3]
        assertEquals("61", old.value)
        assertEquals("HRV 24", old.sub)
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
        assertEquals("Кольцо", c[FloatCards.BATTERY].label)
        assertEquals("23 %", c[FloatCards.BATTERY].value)
        assertEquals("—", FloatCards.cards(withBattery(null))[FloatCards.BATTERY].value)
        assertEquals(FloatCards.ALARM_TINT, FloatCards.cards(withBattery(10))[FloatCards.BATTERY].tint)
        assertTrue(FloatCards.ALARM_TINT != c[FloatCards.BATTERY].tint)
    }

    // msg «[голос]» 10.12: пузырь «Кольцо» — когда кольцо отдало данные и когда был обмен с сервером
    @Test fun ringCardShowsRingDataAndServerSync() {
        val utc = TimeZone.getTimeZone("UTC")
        val now = 1796925600_000L                      // 10.12.2026 18:00 UTC
        val ring = now - 40 * 60_000L                  // 17:20 сегодня
        val server = now - (18 * 60 + 10) * 60_000L    // 09.12 23:50
        val c = FloatCards.cards(withBattery(80), utc, ring, server, now)[FloatCards.BATTERY]
        assertEquals("80 %", c.value)
        assertEquals("данные 17:20", c.sub)
        assertEquals(listOf("Заряд кольца 80 %", "Данные с кольца: 17:20", "Синхронизация с сервером: 09.12 23:50"), c.details)
        val low = FloatCards.cards(withBattery(23), utc, ring, server, now)[FloatCards.BATTERY]
        assertEquals("заряди", low.sub)
        val none = FloatCards.cards(withBattery(null), utc, 0L, 0L, now)[FloatCards.BATTERY]
        assertEquals("", none.sub)
        assertEquals(listOf("Заряд кольца: нет данных", "Данные с кольца: ещё не было", "Синхронизация с сервером: ещё не было"), none.details)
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

    private fun withWeek(status: String, gap: Double, points: Int = 300, goal: Int = 600, todayPts: Int = 35) =
        TodayParser.parse("""
        {"generated": 1796702333, "day": "2026-12-08",
         "activity": {"steps": 4200, "points": $todayPts,
          "week": {"start": "2026-12-07", "goal": $goal, "points": $points,
                   "days": [40, 60, 0, 30, null, null, null], "share": 0.5, "status": "$status", "gap": $gap}}}
        """)!!

    // T6: цвет пузыря «Активность» — изумрудный / темнеет по gap / чёрный при idle2
    @Test fun actColorOnTrackIsEmerald() {
        assertEquals(0xFF2ECC8F.toInt(), FloatCards.actColor("on_track", 0.0))
        assertEquals(0xFF2ECC8F.toInt(), FloatCards.actColor("done", 0.3))
    }

    @Test fun actColorBehindFullGapIsDark() {
        assertEquals(0xFF0B3D2C.toInt(), FloatCards.actColor("behind", 1.0))
        assertEquals(0xFF2ECC8F.toInt(), FloatCards.actColor("behind", 0.0))
        val half = FloatCards.actColor("behind", 0.5)
        val green = { c: Int -> c shr 8 and 0xFF }
        assertTrue(green(half) < green(0xFF2ECC8F.toInt()))
        assertTrue(green(half) > green(0xFF0B3D2C.toInt()))
        assertEquals(0xFF111111.toInt(), FloatCards.actColor("idle2", 0.9))
    }

    @Test fun actAttentionValues() {
        assertEquals(0.1, FloatCards.actAttention("on_track", 0.0), 1e-9)
        assertEquals(0.1, FloatCards.actAttention("done", 0.5), 1e-9)
        assertEquals(0.3 + 0.7 * 0.4, FloatCards.actAttention("behind", 0.4), 1e-9)
        assertEquals(1.0, FloatCards.actAttention("idle2", 0.0), 1e-9)
        assertEquals(FloatCards.actAttention("behind", 0.4).toFloat(),
            FloatCards.attention(withWeek("behind", 0.4), 14f)[FloatCards.ACTIVITY], 1e-6f)
    }

    @Test fun idle2Pulses() {
        val idle = FloatCards.cards(withWeek("idle2", 0.0))
        assertTrue(idle[FloatCards.ACTIVITY].pulse)
        assertTrue(FloatCards.pulses(FloatCards.ACTIVITY, idle[FloatCards.ACTIVITY], 80))
        val behind = FloatCards.cards(withWeek("behind", 0.5))
        assertFalse(behind[FloatCards.ACTIVITY].pulse)
        assertFalse(FloatCards.pulses(FloatCards.ACTIVITY, behind[FloatCards.ACTIVITY], 80))
    }

    // сервер старой версии (нет week) — пузырь шагов как раньше
    @Test fun noWeekFallsBackToSteps() {
        val old = FloatCards.cards(today(400, 0))[FloatCards.ACTIVITY]
        assertEquals("Шаги", old.label)
        assertEquals("4200", old.value)
        assertEquals(0xFFFF7A1A.toInt(), old.tint)
        val w = FloatCards.cards(withWeek("behind", 0.5))[FloatCards.ACTIVITY]
        assertEquals("Активность", w.label)
        assertEquals("300/600", w.value)
        assertEquals("сегодня 35 · шаги 4200", w.sub)
        assertEquals(FloatCards.actColor("behind", 0.5), w.tint)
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

    // T8: пузырь «Питание» — цвет, важность, подпись, карточка только при плане
    @Test fun foodColorByZone() {
        assertEquals(0xFF2ECC8F.toInt(), FloatCards.foodColor("green"))
        assertEquals(0xFFE0B33A.toInt(), FloatCards.foodColor("yellow"))
        assertEquals(0xFFB5563C.toInt(), FloatCards.foodColor("red"))
        assertEquals(0xFF2ECC8F.toInt(), FloatCards.foodColor(null))
    }

    @Test fun foodImportanceValues() {
        assertEquals(0.1f, FloatCards.foodImportance("green", null), 1e-6f)
        assertEquals(0.4f, FloatCards.foodImportance("yellow", null), 1e-6f)
        assertEquals(0.7f, FloatCards.foodImportance("red", "mid"), 1e-6f)
        assertEquals(0.9f, FloatCards.foodImportance("red", "high"), 1e-6f)
    }

    @Test fun foodCardShowsWeightReserveAndStreak() {
        val f = food("""{"weight":{"avg":77.9,"last":77.9,"last_day":"2026-12-10","sparse":false,
            "line":78.2,"zone":"green","d":-0.3},
            "treats":{"week":3,"used":1,"left":2},
            "streak":{"current":5,"best":5,"freezes_left":2,"today_done":true,"frozen":[]},
            "rules":[{"id":1,"if":"","then":"три приёма пищи","active":true}]}""")
        val c = FloatCards.foodCard(f)
        assertEquals("Питание", c.label)
        assertEquals("77,9", c.value)
        assertEquals("запас 2/3 · 🔥 5", c.sub)
        assertEquals(0xFF2ECC8F.toInt(), c.tint)
        assertEquals("три приёма пищи", c.details[0])
    }

    @Test fun foodCardHiddenWithoutPlan() {
        assertEquals(8, FloatCards.cards(withBattery(80)).size)
        val with = foodToday("""{"weight":{"avg":77.9},"treats":{"week":3,"used":1,"left":2}}""")
        assertEquals(9, FloatCards.cards(with).size)
        assertEquals("Питание", FloatCards.cards(with)[FloatCards.FOOD].label)
        assertEquals(9, FloatCards.attention(with, 12f).size)
        assertEquals(8, FloatCards.attention(withBattery(80), 12f).size)
    }

    // места с «Питанием» не налезают в покое (как bodiesDontOverlapMuchAndStayOnScreen)
    @Test fun foodHomesDoNotOverlap() {
        val f = Floaters(FloatCards.homes(true)); f.resize(1080f, 2400f)
        var t = 0f
        repeat((20 * 90).toInt()) { f.step(1 / 90f, t); t += 1 / 90f }
        for (i in f.bodies.indices) for (j in i + 1 until f.bodies.size) {
            val a = f.bodies[i]; val c = f.bodies[j]
            assertTrue("налезают $i $j", hypot(a.x - c.x, a.y - c.y) > (a.r + c.r) * 0.8f)
        }
        for (b in f.bodies) assertTrue(b.x in 0f..1080f && b.y in 0f..2400f)
    }

    // T5: строка состава тела в карточке «Питание»
    private fun body(fat: Double?, fd: Double?, lean: Double?, ld: Double?,
                     sparse: Boolean = false, warn: Boolean = false) =
        Body(fat, fd, lean, ld, sparse, warn)

    @Test fun bodyLineRu() {
        assertEquals("жир 24,2 % (−0,4 за неделю) · сухая масса 58,8 кг (+0,1)",
            FloatCards.bodyLine(body(24.2, -0.4, 58.8, 0.1)))
        assertEquals("жир 24,2 % · сухая масса 58,8 кг",
            FloatCards.bodyLine(body(24.2, null, 58.8, null)))
        assertEquals("сухая масса 58,8 кг (+0,1)", FloatCards.bodyLine(body(null, null, 58.8, 0.1)))
        assertEquals("жир 24,2 % (0,0 за неделю)", FloatCards.bodyLine(body(24.2, 0.0, null, null)))
        assertNull(FloatCards.bodyLine(body(null, null, null, null)))
        assertEquals("состав тела: мало замеров",
            FloatCards.bodyLine(body(24.2, null, null, null, sparse = true)))
    }

    @Test fun bodyLineEnglish() {
        L10n.lang = Lang.EN
        assertEquals("fat 24.2% (−0.4 a week) · lean mass 58.8 kg (+0.1)",
            FloatCards.bodyLine(body(24.2, -0.4, 58.8, 0.1)))
        assertEquals("body composition: few measurements",
            FloatCards.bodyLine(body(null, null, null, null, sparse = true)))
    }

    @Test fun foodCardShowsBodyWarning() {
        val f = food("""{"weight":{"avg":77.9},
            "body":{"fat_pct":{"avg":24.2,"delta":-0.4},"lean_kg":{"avg":58.8,"delta":-0.6},
                    "sparse":false,"muscle_warning":true}}""")
        assertEquals(listOf("жир 24,2 % (−0,4 за неделю) · сухая масса 58,8 кг (−0,6)",
            "сухая масса уходит быстрее жира — добавьте белок и силовые 2 раза в неделю"),
            FloatCards.foodCard(f).details)
    }

    @Test fun foodCardWithoutBodyHasNoLine() {
        assertEquals(emptyList<String>(),
            FloatCards.foodCard(food("""{"weight":{"avg":77.9}}""")).details)
    }

    private fun food(foodJson: String): Food =
        TodayParser.parse("""{"generated": 1796702333, "day": "2026-12-10", "food": $foodJson}""")!!.food!!

    private fun foodToday(foodJson: String): Today =
        TodayParser.parse("""{"generated": 1796702333, "day": "2026-12-10", "battery": 80, "food": $foodJson}""")!!
}
