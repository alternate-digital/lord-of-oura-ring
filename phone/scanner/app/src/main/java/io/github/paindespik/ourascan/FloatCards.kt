package io.github.paindespik.ourascan

import kotlin.math.PI
import kotlin.math.max
import kotlin.math.sin
import kotlin.math.roundToInt

/** Содержимое плавающих капель прототипа: из последней копии «Сегодня»; нет данных — «—». */
object FloatCards {
    /** spark — зоны стресса 0–3 по окнам (null — разрыв), пусто — без графика. */
    data class Card(val label: String, val value: String, val sub: String, val details: List<String>,
                    val tint: Int, val spark: List<Int?> = emptyList())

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

    const val VOICE = 6
    const val BATTERY = 7
    /** Заряд ≤ 10 % — красный пульсирующий пузырь. */
    val ALARM_TINT = 0xFFFF2A2A.toInt()

    fun batteryAlarm(pct: Int?): Boolean = pct != null && pct <= 10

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

    private fun hmShort(min: Int?): String = min?.let { "%d:%02d".format(it / 60, it % 60) } ?: "—"

    fun cards(t: Today?, tz: java.util.TimeZone = java.util.TimeZone.getDefault()): List<Card> {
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
        val stressVal = st?.takeIf { it.status == "ok" }?.stressMin?.let { L10n.t("t.min", it) } ?: "—"
        val nap = t?.plan?.steps?.firstOrNull() ?: L10n.t("c.nidra20")
        return listOf(
            Card(L10n.t("sleep"), hmShort(s?.totalMin), sleepSub, (sc?.let { TodayText.scores(it) } ?: emptyList()) +
                (s?.let { TodayText.sleep(it) } ?: listOf(L10n.t("c.sleep_none"))), 0xFF7A4BFF.toInt()),
            Card(L10n.t("c.readiness"), ready, readySub,
                (sc?.weak?.takeIf { it.isNotEmpty() }?.let { listOf(L10n.t("c.weak", it.joinToString(", "))) } ?: emptyList()) +
                    (t?.plan?.let { TodayText.plan(it) } ?: emptyList()), 0xFFFFB020.toInt()),
            Card(L10n.t("c.stress"), stressVal, st?.recoveryMin?.let { L10n.t("c.rest", it) } ?: "",
                listOf(TodayText.stress(st)), 0xFFFF3A7A.toInt(),
                st?.takeIf { it.status == "ok" }?.windows?.map { it.zone } ?: emptyList()),
            Card(L10n.t("c.pulse"), st?.hrLast?.bpm?.toString() ?: v?.hrMin?.roundToInt()?.toString() ?: "—",
                st?.hrLast?.let { L10n.t("c.at", hm(it.t, tz)) } ?: v?.hrv?.let { L10n.t("c.hrv", it.roundToInt()) } ?: "",
                listOfNotNull(st?.hrLast?.let { L10n.t("c.hr_now", it.bpm, hm(it.t, tz)) }) +
                    (v?.let { TodayText.vitals(it) } ?: if (st?.hrLast == null) listOf(L10n.t("c.hr_none")) else emptyList()),
                0xFFD02AD0.toInt()),
            Card(L10n.t("c.steps"), a?.steps?.toString() ?: "—",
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
                Card(L10n.t("c.battery"), b?.let { "$it %" } ?: "—", if (b != null && b < 30) L10n.t("c.charge") else "",
                    listOf(TodayText.battery(b) ?: L10n.t("c.battery_none")),
                    when { b == null -> 0xFF8A8A8A.toInt(); b <= 10 -> ALARM_TINT; b <= 30 -> 0xFFFF9A1A.toInt(); else -> 0xFF3AD07A.toInt() })
            },
        )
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
        val steps = a?.steps?.let { done ->
            val expect = 8000.0 * ((hourLocal - 8.0) / 12.0).coerceIn(0.0, 1.0)
            if (expect < 1.0) 0f else c01((expect - done) / expect) * 0.7f
        } ?: nd
        val rec = when { t?.plan == null -> 0.25f; t.plan.nap -> 0.6f; else -> 0.25f }
        val voice = newestVoice(t)?.let { if (it.id > heardVoice) 0.75f else 0.3f } ?: 0.1f
        val battery = t?.battery?.let { c01((100 - it) / 100.0) } ?: 0.1f   // меньше заряда — крупнее
        return listOf(sleep, ready, stress, pulse, steps, rec, voice, battery)
    }
}
