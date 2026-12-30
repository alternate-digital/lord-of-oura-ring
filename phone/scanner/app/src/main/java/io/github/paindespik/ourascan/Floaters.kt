package io.github.paindespik.ourascan

import kotlin.math.cos
import kotlin.math.exp
import kotlin.math.hypot
import kotlin.math.max
import kotlin.math.min
import kotlin.math.sin
import kotlin.math.sqrt

/**
 * Плавающие элементы прототипа стекла: каждый дрейфует в лаве вокруг своего
 * «места притяжения» (home), без сетки. Внутри зоны — слабая тяга и блуждание, снаружи —
 * пружина сильнее; элементы расталкивают друг друга; палец тащит и швыряет, после чего
 * элемент сам приплывает в свою зону. Форма — овал: ry = r·grow, rx = ry·aspect;
 * grow тянется к size — важности показателя. Раскрытый овал растекается в пятно
 * spot() и вытесняет остальные. Координаты — пиксели вида; чистая логика без Android.
 */
class Floaters(homes: List<Home>) {
    /** hx, hy — доли ширины/высоты; r — радиус в долях min(w, h). */
    data class Home(val hx: Float, val hy: Float, val r: Float)

    class Body(val home: Home, val phase: Float) {
        var x = 0f; var y = 0f; var vx = 0f; var vy = 0f
        var r = 0f          // базовый радиус, пиксели
        var size = 1f       // целевой масштаб — важность
        var aspect = 1.3f   // rx / ry: слово должно поместиться
        var grow = 1f       // текущий масштаб, пружина к size (желе)
        var growV = 0f
        var o = 0f          // раскрытие 0..1 (пружина)
        var oV = 0f
        var held = false
        var open = false
        var stretch = 0f    // 0..1: насколько растянуть пятно, если содержимое не влезает
    }

    val bodies = homes.mapIndexed { i, h -> Body(h, i * 1.7f) }
    private var w = 0f
    private var h = 0f
    /** Пузырь настроек раскрыт: пятно spot() занято, все овалы вытесняются. */
    var veil = false
    private var grabbed: Body? = null
    private var gx = 0f; private var gy = 0f   // точка пальца
    private var gox = 0f; private var goy = 0f // смещение пальца от центра при захвате

    fun resize(width: Float, height: Float) {
        val first = w == 0f
        w = width; h = height
        for (b in bodies) {
            b.r = b.home.r * min(w, h)
            if (first) { b.x = b.home.hx * w; b.y = b.home.hy * h }
        }
    }

    fun zoneRadius(): Float = 0.09f * min(w, h)

    /** Пятно раскрытого овала: центр и полуоси, пиксели; растянутое (stretch) — почти во весь экран. */
    fun spot(): FloatArray {
        // меню настроек (veil) — 12 строк, ему нужно растянутое пятно
        val k = if (veil) VEIL_STRETCH else (opened()?.stretch ?: 0f).coerceIn(0f, 1f)
        return floatArrayOf(w * 0.5f, h * (0.45f + 0.03f * k), w * (0.46f + 0.035f * k), h * (0.27f + 0.15f * k))
    }

    fun ry(b: Body): Float { val sp = spot(); return b.r * b.grow + (sp[3] - b.r * b.grow) * b.o }
    fun rx(b: Body): Float { val sp = spot(); val c = b.r * b.grow * b.aspect; return c + (sp[2] - c) * b.o }

    /** Радиус овала вдоль направления (nx, ny), |n| = 1. */
    fun reach(b: Body, nx: Float, ny: Float): Float {
        val a = rx(b); val c = ry(b)
        return a * c / sqrt((c * nx) * (c * nx) + (a * ny) * (a * ny)).coerceAtLeast(1e-3f)
    }

    private fun opened(): Body? = bodies.firstOrNull { it.open }

    /** Насколько растянуто пятно меню настроек: 12 строк должны влезть, а овалы — уйти за край. */
    val VEIL_STRETCH = 0.5f

    /** Центр притяжения с блужданием — точка медленно гуляет по зоне; при раскрытом овале — за краем пятна. */
    fun target(b: Body, t: Float): Pair<Float, Float> {
        val sp = spot()
        if (b.open) return sp[0] to sp[1]
        val z = zoneRadius()
        var tx = b.home.hx * w + z * 0.8f * sin(t * 0.23f + b.phase) + z * 0.3f * sin(t * 0.61f + 2 * b.phase)
        var ty = b.home.hy * h + z * 0.8f * cos(t * 0.19f + 1.3f * b.phase) + z * 0.3f * sin(t * 0.47f + b.phase)
        if (opened() != null || veil) {
            // вытеснить к ближнему краю пятна по вертикали (сверху или снизу места больше, чем сбоку)
            val up = ty < sp[1]
            val ex = ((tx - sp[0]) / sp[2]).coerceIn(-0.95f, 0.95f)
            val edge = sp[3] * sqrt(1f - ex * ex)
            val m = b.r * b.size * 0.6f * 1.15f
            ty = if (up) min(ty, sp[1] - edge - m) else max(ty, sp[1] + edge + m)
            ty = ty.coerceIn(m, h - m)
        }
        return tx to ty
    }

    fun step(dt: Float, t: Float) {
        if (w == 0f) return
        val z = zoneRadius()
        val any = opened() != null || veil
        for (b in bodies) {
            if (b.held) {
                // за пальцем — жёсткой пружиной, чтобы было «тянуть сквозь вязкое»
                val tx = gx - gox; val ty = gy - goy
                b.vx += ((tx - b.x) * 90f - b.vx * 14f) * dt
                b.vy += ((ty - b.y) * 90f - b.vy * 14f) * dt
            } else {
                val (tx, ty) = target(b, t)
                val dx = tx - b.x; val dy = ty - b.y
                val d = hypot(dx, dy)
                // в зоне — еле-еле, за её краем тяга растёт: «место притяжения»
                val k = if (b.open || any) 4.4f else if (d < z) 0.9f else 0.9f + 3.5f * min(1f, (d - z) / (3 * z))
                b.vx += dx * k * dt; b.vy += dy * k * dt
                val damp = exp(-1.4f * dt)   // вязкая лава
                b.vx *= damp; b.vy *= damp
            }
            // остальные съёживаются, пока один раскрыт
            val g = if (any && !b.open) b.size * 0.6f else b.size
            b.growV += ((g - b.grow) * 60f - b.growV * 6f) * dt   // желе
            b.grow += b.growV * dt
            val oT = if (b.open) 1f else 0f
            b.oV += ((oT - b.o) * 30f - b.oV * 8f) * dt         // растекается и схлопывается с колыханием
            b.o = (b.o + b.oV * dt).coerceIn(-0.05f, 1.08f)
        }
        // расталкивание по овалам
        for (i in bodies.indices) for (j in i + 1 until bodies.size) {
            val a = bodies[i]; val c = bodies[j]
            val dx = c.x - a.x; val dy = c.y - a.y
            val d = max(1f, hypot(dx, dy))
            val nx = dx / d; val ny = dy / d
            val need = (reach(a, nx, ny) + reach(c, nx, ny)) * 1.08f
            if (d < need) {
                val push = (need - d) * 6f * dt
                val wa = when { a.held || a.open -> 0f; c.held || c.open -> 1f; else -> 0.5f }
                val wc = 1f - wa
                a.vx -= nx * push * 60f * wa; a.vy -= ny * push * 60f * wa
                c.vx += nx * push * 60f * wc; c.vy += ny * push * 60f * wc
            }
        }
        for (b in bodies) {
            b.x += b.vx * dt; b.y += b.vy * dt
            // мягкие стенки
            val ax = rx(b) * 0.6f; val ay = ry(b) * 0.6f
            if (b.x < ax) b.vx += (ax - b.x) * 20f * dt
            if (b.x > w - ax) b.vx -= (b.x - (w - ax)) * 20f * dt
            if (b.y < ay) b.vy += (ay - b.y) * 20f * dt
            if (b.y > h - ay) b.vy -= (b.y - (h - ay)) * 20f * dt
        }
    }

    private fun inside(b: Body, x: Float, y: Float): Float {
        val nx = (x - b.x) / rx(b); val ny = (y - b.y) / ry(b)
        return nx * nx + ny * ny
    }

    fun hit(x: Float, y: Float): Body? =
        bodies.filter { inside(it, x, y) <= 1f }.minByOrNull { inside(it, x, y) }

    fun grab(b: Body, x: Float, y: Float) {
        grabbed = b; b.held = true; gx = x; gy = y; gox = x - b.x; goy = y - b.y
    }

    fun drag(x: Float, y: Float) { gx = x; gy = y }

    /** Отпустить; vx, vy — скорость пальца (px/с), элемент улетает с ней. */
    fun release(vx: Float, vy: Float) {
        val b = grabbed ?: return
        b.held = false
        val s = sqrt(vx * vx + vy * vy)
        val cap = 4000f
        val k = if (s > cap) cap / s else 1f
        b.vx = vx * k; b.vy = vy * k
        grabbed = null
    }

    fun toggle(b: Body) {
        val was = b.open
        for (o in bodies) o.open = false
        b.open = !was
    }

    fun closeAll() { for (o in bodies) o.open = false }

    /** Сильное возмущение из точки (двойной тап): толчок от точки, слабеет с расстоянием. */
    fun shove(px: Float, py: Float, strength: Float) {
        val fall = 0.5f * min(w, h)
        for (b in bodies) {
            if (b.held) continue
            var dx = b.x - px; var dy = b.y - py
            var d = hypot(dx, dy)
            if (d < 1f) { dx = cos(b.phase); dy = sin(b.phase); d = 1f }
            val k = strength * 2600f * exp(-d / fall) / d
            b.vx += dx * k; b.vy += dy * k
            b.growV += 3f * strength * exp(-d / fall)   // желе вздрагивает
        }
    }
}
