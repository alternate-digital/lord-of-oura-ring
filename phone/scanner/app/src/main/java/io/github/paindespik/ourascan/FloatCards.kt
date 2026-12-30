package io.github.paindespik.ourascan

import kotlin.math.PI
import kotlin.math.max
import kotlin.math.sin
import kotlin.math.roundToInt

/** Содержимое плавающих капель прототипа: из последней копии «Сегодня»; нет данных — «—». */
object FloatCards {
    /** spark — зоны стресса 0–3 по окнам (null — разрыв), пусто — без графика; pulse — пузырь дышит. */
    data class Card(val label: String, val value: String, val sub: String, val details: List<String>,
                    val tint: Int, val spark: List<Int?> = emptyList(), val pulse: Boolean = false)

    /** Места притяжения: доли ширины/высоты и радиус в долях min(w, h) — в порядке cards(). */
    val HOMES = listOf(
        Floaters.Home(0.32f, 0.19f, 0.17f),   // сон
        Floaters.Home(0.74f, 0.31f, 0.14f),   // готовность
        Floaters.Home(0.33f, 0.46f, 0.16f),   // стресс
        Floaters.Home(0.75f, 0.57f, 0.13f),   // пульс
        Floaters.Home(0.30f, 0.73f, 0.14f),   // шаги
        Floaters.Home(0.72f, 0.84f, 0.14f),   // рекавери
        Floaters.Home(0.74f, 0.10f, 0.13f),   // «Самочувствие» — голосовые комментарии ассистента (glass16)
        Floaters.Home(0.30f, 0.93f, 0.11f),   // заряд кольца (glass16)
    )

    const val ACTIVITY = 4
    const val VOICE = 6
    const val BATTERY = 7
    const val FOOD = 8
    /** Заряд ≤ 10 % — красный пульсирующий пузырь. */
    val ALARM_TINT = 0xFFFF2A2A.toInt()

    /** 9-е место — пузырь «Питание»; добавляется, когда у сервера есть план. */
    val HOMES_FOOD = HOMES + Floaters.Home(0.74f, 0.44f, 0.13f)

    /** Места притяжения в порядке cards(): без «Питания» (плана нет) или с ним. */
    fun homes(hasFood: Boolean): List<Floaters.Home> = if (hasFood) HOMES_FOOD else HOMES

    /** Цвета пузыря «Активность»: изумрудный к тёмному по отставанию, чёрный — 2 дня без движения. */
    val ACT_EMERALD = 0xFF2ECC8F.toInt()
    val ACT_DARK = 0xFF0B3D2C.toInt()
    val ACT_IDLE = 0xFF111111.toInt()

    fun batteryAlarm(pct: Int?): Boolean = pct != null && pct <= 10

    private fun mix(a: Int, b: Int, f: Double): Int {
        val k = f.coerceIn(0.0, 1.0)
        fun ch(sh: Int) = ((a ushr sh and 0xFF) * (1 - k) + (b ushr sh and 0xFF) * k).roundToInt()
        return (0xFF shl 24) or (ch(16) shl 16) or (ch(8) shl 8) or ch(0)
    }

    fun actColor(status: String, gap: Double): Int = when (status) {
        "idle2" -> ACT_IDLE
        "behind" -> mix(ACT_EMERALD, ACT_DARK, gap)
        else -> ACT_EMERALD
    }

    /** Важность пузыря 0..1: спокойно 0,1; отставание растёт с gap; 2 дня без движения — 1. */
    fun actAttention(status: String, gap: Double): Double = when (status) {
        "idle2" -> 1.0
        "behind" -> 0.3 + 0.7 * gap.coerceIn(0.0, 1.0)
        else -> 0.1
    }

    /** Цвета пузыря «Питание»: зелёный/жёлтый/терракотовый; неизвестная зона — зелёный. */
    fun foodColor(zone: String?): Int = when (zone) {
        "yellow" -> 0xFFE0B33A.toInt()
        "red" -> 0xFFB5563C.toInt()
        else -> 0xFF2ECC8F.toInt()
    }

    /** Важность пузыря «Питание»: зона 0,1/0,4/0,7, при риске high ещё +0,2 (но не больше 1). */
    fun foodImportance(zone: String?, riskLevel: String?): Float {
        val base = when (zone) { "yellow" -> 0.4f; "red" -> 0.7f; else -> 0.1f }
        return (base + if (riskLevel == "high") 0.2f else 0f).coerceAtMost(1f)
    }

    /** Средняя за неделю одной цифрой после запятой; нет веса — «—». */
    fun foodValue(f: Food): String {
        val avg = f.weight?.avg ?: return "—"
        val r = Math.round(avg * 10).toInt()
        return "${r / 10}${L10n.t("num.dec")}${r % 10}"
    }

    /** Подпись «запас 2/3 · 🔥 5»; нет запаса или серии — без этой части. */
    fun foodSub(f: Food): String {
        val parts = ArrayList<String>()
        f.treats?.let { parts += L10n.t("c.food_treats", it.left, it.week) }
        f.streak?.takeIf { it.current > 0 }?.let { parts += L10n.t("c.food_streak", it.current) }
        return parts.joinToString(" · ")
    }

    fun foodCard(f: Food): Card {
        val details = ArrayList<String>()
        for (r in f.rules) details += if (r.ifText.isBlank()) r.thenText else L10n.t("c.food_rule", r.ifText, r.thenText)
        f.risk?.takeIf { it.reasons.isNotEmpty() }?.let { details += L10n.t("c.food_risk", it.reasons.joinToString(", ")) }
        if (f.lateMealShow && f.lateMealSig == true) details += L10n.t("c.food_late_meal")
        f.body?.let { b ->
            bodyLine(b)?.let { details += it }
            if (b.muscleWarning) details += L10n.t("c.food_muscle")
        }
        return Card(L10n.t("c.food"), foodValue(f), foodSub(f), details, foodColor(f.weight?.zone))
    }

    /** Строка «жир … · сухая масса …» с дельтой за неделю; у sparse — только «мало замеров». */
    fun bodyLine(b: Body): String? {
        if (b.sparse) return L10n.t("c.food_body_sparse")
        val parts = ArrayList<String>()
        b.fatPct?.let { parts += L10n.t("c.food_fat", d1(it)) +
            (b.fatDelta?.let { d -> " " + L10n.t("c.food_delta", signed1(d)) } ?: "") }
        b.leanKg?.let { parts += L10n.t("c.food_lean", d1(it)) +
            (b.leanDelta?.let { d -> " (${signed1(d)})" } ?: "") }
        return parts.joinToString(" · ").ifEmpty { null }
    }

    /** Одна цифра после запятой без знака; «−0,4» считается как 0,4. */
    private fun d1(v: Double): String {
        val a = Math.abs(Math.round(v * 10)).toInt()
        return "${a / 10}${L10n.t("num.dec")}${a % 10}"
    }

    /** «+0,1», «−0,4»; округлённый ноль — «0,0» без знака. */
    private fun signed1(v: Double): String {
        val r = Math.round(v * 10)
        return (if (r > 0) "+" else if (r < 0) "−" else "") + d1(v)
    }

    /** Пульсирует ли пузырь: разряженное кольцо или 2 дня без движения. */
    fun pulses(i: Int, card: Card?, battery: Int?): Boolean =
        (i == BATTERY && batteryAlarm(battery)) || (i == ACTIVITY && card?.pulse == true)

    /** Масштаб «дыхания» пузыря 0,92…1,08, период ≈ 0,83 с; pulse(0) = 1. */
    fun pulse(tSec: Float): Float = 1f + 0.08f * sin(2f * PI.toFloat() * 1.2f * tSec)

    fun voiceRow(v: Voice, loading: Boolean, failed: Boolean, playing: Boolean?): String = when {
        loading -> L10n.t("c.loading")
        failed -> L10n.t("c.failed")
        playing == true -> "❚❚  "
        else -> "▶  "
    } + TodayText.voiceLabel(v)

    private fun newestVoice(t: Today?): Voice? = t?.voice?.maxByOrNull { it.id }

    /** Есть комментарий ассистента новее прослушанного [heardVoice]. */
    fun freshVoice(t: Today?, heardVoice: Long): Boolean = newestVoice(t)?.let { it.id > heardVoice } ?: false

    /** Высота овала нового сообщения ассистента — доля min(w, h) («на 40 % экрана»). */
    const val FRESH_VOICE_H = 0.40f

    /** Целевые масштабы пузырей из важности; новое сообщение ассистента — крупный пузырь. */
    fun sizes(att: List<Float>, freshVoice: Boolean): List<Float> = att.mapIndexed { i, a ->
        if (i == VOICE && freshVoice) FRESH_VOICE_H / (2f * HOMES[VOICE].r) else 0.6f + 0.8f * a
    }

    /**
     * Карточка «Стресс» за день [day] (по умолчанию — день [st]): подпись дня («Сегодня»,
     * «Вчера, 11.12», «10.12») и минуты отдыха; [note] — вместо разбора, пока день грузится.
     */
    fun stressCard(st: Stress?, todayDay: String, day: String? = st?.day, note: String? = null): Card {
        val ok = st?.takeIf { it.status == "ok" }
        val sub = listOfNotNull(day?.takeIf { it.isNotEmpty() }?.let { StressDays.label(it, todayDay) },
            st?.recoveryMin?.let { L10n.t("c.rest", it) }).joinToString(" · ")
        return Card(L10n.t("c.stress"), ok?.stressMin?.let { L10n.t("t.min", it) } ?: "—", sub,
            listOf(note ?: TodayText.stress(st)), 0xFFFF3A7A.toInt(), ok?.windows?.map { it.zone } ?: emptyList())
    }

    private fun hmShort(min: Int?): String = min?.let { "%d:%02d".format(it / 60, it % 60) } ?: "—"

    /**
     * ringAtMs — когда кольцо последний раз отдало данные (prefs `last_ok_unix`·1000),
     * serverAtMs — последний удачный обмен с сервером (prefs `server_at`); 0 — не было.
     */
    fun cards(t: Today?, tz: java.util.TimeZone = java.util.TimeZone.getDefault(),
              ringAtMs: Long = 0L, serverAtMs: Long = 0L, nowMs: Long = System.currentTimeMillis()): List<Card> {
        val sc = t?.scores
        val s = t?.sleep
        val v = t?.vitals
        val st = t?.stress
        val a = t?.activity
        val sleepSub = sc?.sleep?.let { L10n.t("c.score", it) } ?: s?.let { "${it.bedtime ?: "—"}–${it.wakeTime ?: "—"}" } ?: L10n.t("c.nodata")
        val ready = sc?.readiness?.toString() ?: "—"
        val readySub = when {
            sc == null -> L10n.t("c.nodata")
            sc.readiness == null -> L10n.t("c.calibration")
            sc.provisional -> L10n.t("c.provisional")
            else -> sc.readinessRating ?: ""
        }
        val nap = t?.plan?.steps?.firstOrNull() ?: L10n.t("c.nidra20")
        val cards = listOf(
            Card(L10n.t("sleep"), hmShort(s?.totalMin), sleepSub, (sc?.let { TodayText.scores(it) } ?: emptyList()) +
                (s?.let { TodayText.sleep(it) } ?: listOf(L10n.t("c.sleep_none"))), 0xFF7A4BFF.toInt()),
            Card(L10n.t("c.readiness"), ready, readySub,
                (sc?.weak?.takeIf { it.isNotEmpty() }?.let { listOf(L10n.t("c.weak", it.joinToString(", "))) } ?: emptyList()) +
                    (t?.plan?.let { TodayText.plan(it) } ?: emptyList()), 0xFFFFB020.toInt()),
            stressCard(t?.let { StressDays.pick(it) }, t?.day ?: ""),
            Card(L10n.t("c.pulse"), st?.hrLast?.bpm?.toString() ?: v?.hrMin?.roundToInt()?.toString() ?: "—",
                st?.hrLast?.let { L10n.t("c.at", hm(it.t, tz)) } ?: v?.hrv?.let { L10n.t("c.hrv", it.roundToInt()) } ?: "",
                listOfNotNull(st?.hrLast?.let { L10n.t("c.hr_now", it.bpm, hm(it.t, tz)) }) +
                    (v?.let { TodayText.vitals(it) } ?: if (st?.hrLast == null) listOf(L10n.t("c.hr_none")) else emptyList()),
                0xFFD02AD0.toInt()),
            a?.week?.let { w ->
                Card(L10n.t("c.activity"), "${w.points}/${w.goal}",
                    L10n.t("c.act_sub", a.points ?: 0, a.steps?.toString() ?: "—"),
                    listOf(L10n.t("c.act_week", w.points, w.goal), TodayText.activity(a)),
                    actColor(w.status, w.gap), emptyList(), w.status == "idle2")
            } ?: Card(L10n.t("c.steps"), a?.steps?.toString() ?: "—",
                a?.let { listOfNotNull(it.lowMin, it.mediumMin, it.highMin).sum() }?.let { L10n.t("c.active", it) } ?: "",
                listOf(TodayText.activity(a)), 0xFFFF7A1A.toInt()),
            Card(L10n.t("c.relax"), t?.recovery?.firstOrNull()?.subtitle?.ifBlank { null } ?: L10n.t("c.nidra"), nap,
                listOfNotNull(t?.plan?.reason?.let { L10n.t("t.why", it) }),   // треки — строками с плеером (glass7)
                0xFF2AD8C8.toInt()),
            newestVoice(t).let { nv ->
                Card(L10n.t("c.wellbeing"), when (nv?.kind) { "night" -> L10n.t("c.v_morning"); "steps" -> L10n.t("c.v_evening"); "week" -> L10n.t("c.v_week"); null -> "—"; else -> L10n.t("c.v_voice") },
                    t?.voice?.size?.takeIf { it > 0 }?.let { L10n.t("c.comments", it) } ?: L10n.t("c.no_voice"),
                    if (nv == null) listOf(L10n.t("c.no_comments")) else emptyList(),   // строки с плеером — в GlassView
                    0xFF5AA8FF.toInt())
            },
            t?.battery.let { b ->
                val ringAt = TodayText.stamp(ringAtMs, nowMs, tz)
                val serverAt = TodayText.stamp(serverAtMs, nowMs, tz)
                Card(L10n.t("c.battery"), b?.let { "$it %" } ?: "—",
                    if (b != null && b < 30) L10n.t("c.charge") else ringAt?.let { L10n.t("c.ring_sub", it) } ?: "",
                    listOf(TodayText.battery(b) ?: L10n.t("c.battery_none"),
                        L10n.t("c.ring_data", ringAt ?: L10n.t("c.never")),
                        L10n.t("c.server_sync", serverAt ?: L10n.t("c.never"))),
                    when { b == null -> 0xFF8A8A8A.toInt(); b <= 10 -> ALARM_TINT; b <= 30 -> 0xFFFF9A1A.toInt(); else -> 0xFF3AD07A.toInt() })
            },
        )
        return t?.food?.let { cards + foodCard(it) } ?: cards
    }

    private fun c01(v: Double): Float = v.coerceIn(0.0, 1.0).toFloat()

    /**
     * Важность показателя 0..1 в порядке cards(): в норме — около нуля (овал мелкий),
     * на что обратить внимание — к единице (овал крупнее остальных). Нет данных — 0.3.
     * hourLocal — час дня по часам телефона: шаги сравниваются с тем, что ожидалось к этому часу.
     */
    fun attention(t: Today?, hourLocal: Float, heardVoice: Long = 0L): List<Float> {
        val nd = 0.3f
        val sc = t?.scores; val s = t?.sleep; val v = t?.vitals; val st = t?.stress; val a = t?.activity
        val sleepShort = s?.totalMin?.let { tm -> s.normTotalMin?.let { (it - tm) / 90.0 } }
        val sleepScore = sc?.sleep?.let { (80.0 - it) / 25.0 }
        val sleep = if (sleepShort == null && sleepScore == null) nd
            else max(c01(sleepShort ?: 0.0), c01(sleepScore ?: 0.0))
        val ready = sc?.readiness?.let { c01((80.0 - it) / 25.0) } ?: nd
        val stress = st?.takeIf { it.status == "ok" }?.stressMin?.let { c01(it / 90.0) } ?: nd
        val hrUp = v?.hrMin?.let { hr -> v.normHrMin?.let { (hr - it) / 6.0 } }
        val hrvDown = v?.hrv?.let { x -> v.normHrv?.takeIf { it > 0 }?.let { 3.0 * (it - x) / it } }
        val pulse = if (hrUp == null && hrvDown == null) nd else max(c01(hrUp ?: 0.0), c01(hrvDown ?: 0.0))
        // с неделей активности — важность из статуса; старая логика «шаги к часу» осталась для сервера без week
        val steps = a?.week?.let { actAttention(it.status, it.gap).toFloat() } ?: a?.steps?.let { done ->
            val expect = 8000.0 * ((hourLocal - 8.0) / 12.0).coerceIn(0.0, 1.0)
            if (expect < 1.0) 0f else c01((expect - done) / expect) * 0.7f
        } ?: nd
        val rec = when { t?.plan == null -> 0.25f; t.plan.nap -> 0.6f; else -> 0.25f }
        val voice = newestVoice(t)?.let { if (it.id > heardVoice) 0.75f else 0.3f } ?: 0.1f
        val battery = t?.battery?.let { c01((100 - it) / 100.0) } ?: 0.1f   // меньше заряда — крупнее
        val out = mutableListOf(sleep, ready, stress, pulse, steps, rec, voice, battery)
        t?.food?.let { f -> out += foodImportance(f.weight?.zone, f.risk?.level) }
        return out
    }
}
