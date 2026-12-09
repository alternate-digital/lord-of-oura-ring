package io.github.paindespik.ourascan

import kotlin.math.PI
import kotlin.math.abs
import kotlin.math.atan2
import kotlin.math.hypot

/**
 * Жест «восьмёрка» по стеклу (задача 8 плана oura-live-talk): две петли противоположного
 * направления, самопересечение около середины пути, путь ≥ 1,5 · высоты экрана / 4, 300–3000 мс.
 * Траектория равномерно перекладывается в N точек; поворот считается по углам между отрезками.
 */
object Figure8 {
    data class Pt(val x: Float, val y: Float)

    private const val N = 64
    private const val MIN_MS = 300L
    private const val MAX_MS = 3000L
    private const val LOOP = PI          // петля поворачивает хотя бы на π (у лемнискаты ≈ 1,5π)

    fun detect(points: List<Pt>, durationMs: Long, screenH: Float): Boolean {
        if (durationMs !in MIN_MS..MAX_MS || points.size < 8) return false
        val len = length(points)
        if (len < 1.5f * screenH / 4f) return false
        val r = resample(points, len)
        val th = turning(r)                 // th[k] — накопленный поворот к точке k
        return splits(r, len).any { (i, j) ->
            val inner = th[j] - th[i]
            val outer = th.last() - inner
            inner * outer < 0 && abs(inner) >= LOOP && abs(outer) >= LOOP
        }
    }

    private fun length(p: List<Pt>): Float =
        (1 until p.size).sumOf { hypot(p[it].x - p[it - 1].x, p[it].y - p[it - 1].y).toDouble() }.toFloat()

    private fun resample(p: List<Pt>, len: Float): List<Pt> {
        val step = len / (N - 1)
        val out = ArrayList<Pt>(N).apply { add(p[0]) }
        var prev = p[0]
        var acc = 0f
        var k = 1
        while (k < p.size && out.size < N) {
            val cur = p[k]
            val d = hypot(cur.x - prev.x, cur.y - prev.y)
            if (d > 0f && acc + d >= step) {
                val t = (step - acc) / d
                val q = Pt(prev.x + t * (cur.x - prev.x), prev.y + t * (cur.y - prev.y))
                out.add(q); prev = q; acc = 0f
            } else { acc += d; prev = cur; k++ }
        }
        while (out.size < N) out.add(p.last())
        return out
    }

    private fun turning(r: List<Pt>): DoubleArray {
        val th = DoubleArray(r.size)
        for (k in 1 until r.size - 1) {
            val a1 = atan2((r[k].y - r[k - 1].y).toDouble(), (r[k].x - r[k - 1].x).toDouble())
            val a2 = atan2((r[k + 1].y - r[k].y).toDouble(), (r[k + 1].x - r[k].x).toDouble())
            var d = a2 - a1
            while (d > PI) d -= 2 * PI
            while (d <= -PI) d += 2 * PI
            th[k] = th[k - 1] + d
        }
        th[r.size - 1] = th[r.size - 2]
        return th
    }

    /**
     * Точки (i, j), где путь сходится сам с собой и делится на «внутреннюю» петлю i..j и «внешнюю» —
     * остальное; петля i..j — от четверти до трёх четвертей пути («около середины»).
     * Пересечение отрезков либо, если 8 начата в самом перекрестье, возврат к началу или к концу.
     */
    private fun splits(r: List<Pt>, len: Float): Sequence<Pair<Int, Int>> = sequence {
        val lo = N / 4; val hi = 3 * N / 4
        for (i in 0 until N - 1) for (j in i + lo..minOf(i + hi, N - 2)) {
            if (cross(r[i], r[i + 1], r[j], r[j + 1])) yield(i + 1 to j)
        }
        val near = len * 0.08f
        for (m in lo..hi) {
            if (hypot(r[m].x - r[0].x, r[m].y - r[0].y) < near) yield(0 to m)
            if (hypot(r[m].x - r[N - 1].x, r[m].y - r[N - 1].y) < near) yield(m to N - 1)
        }
    }

    private fun side(a: Pt, b: Pt, c: Pt): Float = (b.x - a.x) * (c.y - a.y) - (b.y - a.y) * (c.x - a.x)

    private fun cross(a: Pt, b: Pt, c: Pt, d: Pt): Boolean =
        side(a, b, c) * side(a, b, d) < 0f && side(c, d, a) * side(c, d, b) < 0f
}
