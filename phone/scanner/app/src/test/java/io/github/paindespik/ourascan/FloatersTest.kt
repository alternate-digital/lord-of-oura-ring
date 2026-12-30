package io.github.paindespik.ourascan

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import kotlin.math.hypot

class FloatersTest {
    private val homes = listOf(
        Floaters.Home(0.3f, 0.25f, 0.16f), Floaters.Home(0.72f, 0.3f, 0.14f),
        Floaters.Home(0.35f, 0.52f, 0.15f), Floaters.Home(0.72f, 0.6f, 0.13f))

    private fun run(f: Floaters, sec: Float, t0: Float = 0f): Float {
        var t = t0
        repeat((sec * 90).toInt()) { f.step(1 / 90f, t); t += 1 / 90f }
        return t
    }

    @Test fun flungBodySwimsBackToItsZone() {
        val f = Floaters(homes); f.resize(1080f, 2400f)
        val b = f.bodies[0]
        f.grab(b, b.x, b.y)
        f.drag(1000f, 2300f)
        var t = run(f, 1f)
        f.release(3000f, 3000f)
        t = run(f, 12f, t)
        val (tx, ty) = f.target(b, t)
        assertTrue("далеко от зоны: ${hypot(b.x - tx, b.y - ty)}", hypot(b.x - tx, b.y - ty) < f.zoneRadius() * 1.5f)
    }

    @Test fun bodiesDontOverlapMuchAndStayOnScreen() {
        val f = Floaters(homes); f.resize(1080f, 2400f)
        run(f, 20f)
        for (i in f.bodies.indices) for (j in i + 1 until f.bodies.size) {
            val a = f.bodies[i]; val c = f.bodies[j]
            assertTrue(hypot(a.x - c.x, a.y - c.y) > (a.r + c.r) * 0.8f)
        }
        for (b in f.bodies) assertTrue(b.x in 0f..1080f && b.y in 0f..2400f)
    }

    @Test fun hitAndToggle() {
        val f = Floaters(homes); f.resize(1080f, 2400f)
        val b = f.bodies[1]
        assertEquals(b, f.hit(b.x + 5, b.y - 5))
        assertNull(f.hit(-500f, -500f))
        f.toggle(b); assertTrue(b.open)
        f.toggle(f.bodies[2]); assertTrue(!b.open && f.bodies[2].open)
        run(f, 3f)
        assertEquals(1f, f.bodies[2].o, 0.05f)
        f.toggle(f.bodies[2]); run(f, 3f)
        assertEquals(0f, f.bodies[2].o, 0.05f)
    }

    // овал, а не круг — попадание считается по эллипсу
    @Test fun hitIsAnEllipse() {
        val f = Floaters(homes); f.resize(1080f, 2400f)
        val b = f.bodies[0]; b.aspect = 2f
        val ry = f.ry(b); val rx = f.rx(b)
        assertEquals(2f * ry, rx, 1f)
        assertEquals(b, f.hit(b.x + 1.5f * ry, b.y))
        assertTrue(f.hit(b.x, b.y + 1.5f * ry) != b)
    }

    // размер овала — важность
    @Test fun sizeFollowsImportance() {
        val f = Floaters(homes); f.resize(1080f, 2400f)
        f.bodies[0].size = 0.6f; f.bodies[1].size = 1.4f
        run(f, 3f)
        assertTrue(f.ry(f.bodies[0]) / f.bodies[0].r < 0.7f)
        assertTrue(f.ry(f.bodies[1]) / f.bodies[1].r > 1.3f)
    }

    // раскрытый овал вытесняет остальные — ни один центр не остаётся внутри пятна
    @Test fun openOvalPushesOthersOut() {
        val f = Floaters(homes); f.resize(1080f, 2400f)
        val b = f.bodies[2]
        f.toggle(b); run(f, 4f)
        assertTrue(f.rx(b) > 1080f * 0.4f && f.ry(b) > 2400f * 0.22f)
        for (o in f.bodies) if (o !== b) {
            val nx = (o.x - b.x) / f.rx(b); val ny = (o.y - b.y) / f.ry(b)
            assertTrue("внутри пятна: ${f.bodies.indexOf(o)}", nx * nx + ny * ny > 1f)
            assertTrue(o.x in 0f..1080f && o.y in 0f..2400f)
        }
    }

    // настоящие места и размеры: при раскрытом сне (самый крупный) остальные вне пятна и почти не налезают
    @Test fun realHomesOpenSleep() {
        val f = Floaters(FloatCards.HOMES); f.resize(1080f, 2400f)
        val sizes = listOf(1.4f, 0.66f, 0.6f, 0.6f, 0.6f, 1.08f, 1.2f, 1.4f)
        for ((i, b) in f.bodies.withIndex()) { b.size = sizes[i]; b.aspect = 1.5f }
        run(f, 5f)
        val b = f.bodies[0]
        f.toggle(b); run(f, 5f)
        for (o in f.bodies) if (o !== b) {
            val nx = (o.x - b.x) / f.rx(b); val ny = (o.y - b.y) / f.ry(b)
            assertTrue("внутри пятна: ${f.bodies.indexOf(o)}", nx * nx + ny * ny > 1f)
            assertTrue(o.y - f.ry(o) > -10f && o.y + f.ry(o) < 2410f)
        }
        for (i in 1 until f.bodies.size) for (j in i + 1 until f.bodies.size) {
            val a = f.bodies[i]; val c = f.bodies[j]
            val d = hypot(a.x - c.x, a.y - c.y)
            val nx = (c.x - a.x) / d; val ny = (c.y - a.y) / d
            assertTrue("налезают $i $j", d > (f.reach(a, nx, ny) + f.reach(c, nx, ny)) * 0.85f)
        }
    }

    // пузырь настроек (veil) вытесняет все овалы из пятна, как раскрытый овал
    @Test fun veilPushesAllOut() {
        val f = Floaters(FloatCards.HOMES); f.resize(1080f, 2400f)
        run(f, 3f)
        f.veil = true; run(f, 5f)
        val sp = f.spot()
        for (o in f.bodies) {
            val nx = (o.x - sp[0]) / sp[2]; val ny = (o.y - sp[1]) / sp[3]
            assertTrue("внутри пятна: ${f.bodies.indexOf(o)}", nx * nx + ny * ny > 1f)
            assertTrue(o.x in 0f..1080f && o.y in 0f..2400f)
        }
        f.veil = false; run(f, 12f)
        val b = f.bodies[2]; val (tx, ty) = f.target(b, 15f)
        assertTrue(hypot(b.x - tx, b.y - ty) < f.zoneRadius() * 2f)
    }

    // двойной тап — сильное возмущение: овалы разлетаются от точки, ближние сильнее
    @Test fun shoveKicksAwayFromPoint() {
        val f = Floaters(FloatCards.HOMES); f.resize(1080f, 2400f)
        for (b in f.bodies) { b.vx = 0f; b.vy = 0f }
        val px = 540f; val py = 1100f
        f.shove(px, py, 1f)
        val sp = f.bodies.map { b ->
            val dx = b.x - px; val dy = b.y - py
            assertTrue("к точке: ${f.bodies.indexOf(b)}", b.vx * dx + b.vy * dy > 0f)
            hypot(dx, dy) to hypot(b.vx, b.vy)
        }.sortedBy { it.first }
        assertTrue(sp.first().second > sp.last().second)
        assertTrue(sp.first().second > 500f)
    }

    // в меню 12 строк — пузырь настроек берёт растянутое пятно
    @Test fun veilUsesStretchedSpot() {
        val f = Floaters(FloatCards.HOMES); f.resize(1080f, 2400f)
        val base = f.spot()
        f.veil = true
        val big = f.spot()
        assertTrue(big[3] > base[3] * 1.2f && big[2] >= base[2])
        assertTrue(big[1] - big[3] > 0f && big[1] + big[3] < 2400f)
    }

    // содержимое не влезает — раскрытый пузырь растягивается (stretch), остальные остаются на экране
    @Test fun stretchedSpotIsBiggerAndOthersStayOnScreen() {
        val f = Floaters(FloatCards.HOMES); f.resize(1080f, 2400f)
        val base = f.spot()
        val b = f.bodies[0]
        f.toggle(b); b.stretch = 1f
        val big = f.spot()
        assertTrue(big[3] > base[3] * 1.4f && big[2] >= base[2])
        assertTrue(big[1] - big[3] > 0f && big[1] + big[3] < 2400f)
        run(f, 5f)
        assertEquals(big[3], f.ry(b), 30f)
        for (o in f.bodies) if (o !== b) assertTrue(o.x in 0f..1080f && o.y in 0f..2400f)
        f.toggle(b)
        assertEquals(base[3], f.spot()[3], 0.01f)   // закрыт — пятно настроек прежнее
    }
}
