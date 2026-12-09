package io.github.paindespik.ourascan

import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.TimeZone
import kotlin.math.roundToLong

/**
 * События на графиках «Сегодня» и пузырей (glass12): пробуждения ночи, всплески стресса, подписи
 * без наложений и текст под пальцем. Чистая логика без Android (тестируется на JVM).
 */
data class ChartEvent(val start: Long, val end: Long, val peak: Int) {
    /** Важность подписи: длительность × зона (пробуждение — зона 1). */
    val weight: Long get() = (end - start) * peak
}

/**
 * Пробуждения — отрезки `W` не короче [minEpochs] эпох между первой и последней эпохой сна (D/L/R):
 * засыпание и утренний подъём не считаются; X (нет данных) рвёт отрезок.
 */
fun sleepWakes(start: Long, epochS: Int, stages: String, minEpochs: Int = 10): List<ChartEvent> {
    val sleep = { c: Char -> c == 'D' || c == 'L' || c == 'R' }
    val first = stages.indexOfFirst(sleep)
    val last = stages.indexOfLast(sleep)
    if (first < 0) return emptyList()
    val out = mutableListOf<ChartEvent>()
    var i = first
    while (i < last) {
        if (stages[i] != 'W') { i++; continue }
        var j = i
        while (j < last && stages[j] == 'W') j++
        if (j - i >= minEpochs) out += ChartEvent(start + i.toLong() * epochS, start + j.toLong() * epochS, 1)
        i = j
    }
    return out
}

/**
 * Всплески стресса — окна `ok` с зоной ≥ 2 подряд; спокойное окно или пропуск до [gapS] между ними
 * сшивается, серое окно (не ok или зона неизвестна) рвёт серию; короче [minS] — не всплеск.
 */
fun stressBursts(windows: List<StressWindow>, winS: Long = 300, gapS: Long = 300, minS: Long = 600): List<ChartEvent> {
    val out = mutableListOf<ChartEvent>()
    var cur: ChartEvent? = null
    fun close() { cur?.let { if (it.end - it.start >= minS) out += it }; cur = null }
    for (w in windows.sortedBy { it.t }) {
        val z = w.zone
        if (w.state != "ok" || z == null) { close(); continue }
        if (z < 2) continue
        val c = cur
        cur = if (c != null && w.t - c.end <= gapS) ChartEvent(c.start, w.t + winS, maxOf(c.peak, z))
        else { close(); ChartEvent(w.t, w.t + winS, z) }
    }
    close()
    return out
}

data class LabelCand(val x: Float, val w: Float, val weight: Long)

/**
 * Жадный выбор подписей: по убыванию важности, не больше [max], без наложений друг на друга и на
 * [occupied]. Подпись центрирована по x и сдвинута внутрь [left, right]. Вернёт индексы по порядку.
 */
fun pickLabels(c: List<LabelCand>, left: Float, right: Float, max: Int = 4, gap: Float = 0f,
               occupied: List<ClosedFloatingPointRange<Float>> = emptyList()): List<Int> {
    val taken = occupied.map { it.start to it.endInclusive }.toMutableList()
    val out = mutableListOf<Int>()
    for (i in c.indices.sortedByDescending { c[it].weight }) {
        if (out.size >= max) break
        val lo = maxOf(left, minOf(c[i].x - c[i].w / 2, right - c[i].w))
        val hi = lo + c[i].w
        if (taken.any { (a, b) -> lo < b + gap && a < hi + gap }) continue
        taken += lo to hi
        out += i
    }
    return out.sorted()
}

/** Левый край подписи [w] у точки x внутри [left, right] — так же, как в [pickLabels]. */
fun labelLeft(x: Float, w: Float, left: Float, right: Float): Float = maxOf(left, minOf(x - w / 2, right - w))

fun hm(unix: Long, tz: TimeZone = TimeZone.getDefault()): String =
    SimpleDateFormat("HH:mm", Locale.ROOT).apply { timeZone = tz }.format(Date(unix * 1000))

fun wakesLine(ev: List<ChartEvent>, tz: TimeZone = TimeZone.getDefault()): String? =
    if (ev.isEmpty()) null
    else L10n.t("ch.wakes", ev.joinToString(", ") { "${hm(it.start, tz)} (${L10n.t("t.min", ((it.end - it.start) / 60.0).roundToLong())})" })

fun stressLine(ev: List<ChartEvent>, tz: TimeZone = TimeZone.getDefault()): String? =
    if (ev.isEmpty()) null
    else L10n.t("ch.stress", ev.joinToString(", ") { "${hm(it.start, tz)}–${hm(it.end, tz)}" })

/** Текст под пальцем на гипнограмме: «03:12 · бодрствование»; frac — доля ширины (зажимается в график). */
fun hypCursor(start: Long, epochS: Int, stages: String, frac: Float, tz: TimeZone = TimeZone.getDefault()): String? {
    if (stages.isEmpty()) return null
    val i = (frac.coerceIn(0f, 1f) * stages.length).toInt().coerceAtMost(stages.length - 1)
    val name = when (stages[i]) {
        'W' -> L10n.t("ch.awake"); 'R' -> "REM"; 'L' -> L10n.t("ch.light"); 'D' -> L10n.t("ch.deep"); else -> L10n.t("c.nodata")
    }
    return "${hm(start + i.toLong() * epochS, tz)} · $name"
}

private val ZONES get() = L10n.t("ch.zones").split(",")

/** Текст под пальцем на графике стресса: «14:35 · стресс»; серые окна — «движение» / «нет данных». */
fun stressCursor(s: Stress, frac: Float, tz: TimeZone = TimeZone.getDefault(), winS: Long = 300): String? {
    if (s.t1 <= s.t0) return null
    val t = s.t0 + (frac.coerceIn(0f, 1f) * (s.t1 - s.t0)).toLong()
    val w = s.windows.firstOrNull { t >= it.t && t < it.t + winS }
    val z = w?.zone
    val name = when {
        w == null -> L10n.t("c.nodata")
        w.state == "move" -> L10n.t("ch.move")
        w.state == "ok" && z != null && z in 0..3 -> ZONES[z]
        else -> L10n.t("c.nodata")
    }
    val bpm = hrAt(s.hr, t, winS)?.let { L10n.t("ch.hr", it) } ?: ""
    return "${hm(t, tz)} · $name$bpm"
}

/** Пульс окна, в которое попало время t (окно t ≤ T < t + winS), или null. */
fun hrAt(hr: List<HrPoint>, t: Long, winS: Long = 300): Int? = hr.firstOrNull { t >= it.t && t < it.t + winS }?.bpm

/** Шкала линии пульса: min−5 … max+5; ровный пульс — ±10; нет точек — null. */
fun hrScale(hr: List<HrPoint>): Pair<Int, Int>? {
    if (hr.isEmpty()) return null
    val lo = hr.minOf { it.bpm }; val hi = hr.maxOf { it.bpm }
    return if (lo == hi) lo - 10 to hi + 10 else lo - 5 to hi + 5
}

/** Куски линии пульса по времени: разрыв, если между соседними точками больше [gapS]. */
fun hrSegments(hr: List<HrPoint>, gapS: Long = 900): List<List<HrPoint>> {
    val out = mutableListOf<MutableList<HrPoint>>()
    for (p in hr.sortedBy { it.t }) {
        val cur = out.lastOrNull()
        if (cur != null && p.t - cur.last().t <= gapS) cur += p else out += mutableListOf(p)
    }
    return out
}
