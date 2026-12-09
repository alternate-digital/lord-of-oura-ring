package io.github.paindespik.ourascan

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test
import kotlin.math.PI
import kotlin.math.cos
import kotlin.math.sin

class Figure8Test {
    private val h = 2000f   // высота экрана, путь ≥ 1,5·h/4 = 750

    /** Лемниската Бернулли масштаба sc с поворотом rot, параметр от a до a+2π. */
    private fun lem(a: Double = 0.0, rot: Double = 0.0, sc: Double = 400.0, n: Int = 90): List<Figure8.Pt> =
        (0 until n).map { i ->
            val t = a + 2 * PI * i / (n - 1)
            val s = sin(t); val c = cos(t)
            val x = c / (1 + s * s); val y = s * c / (1 + s * s)
            Figure8.Pt((sc * (x * cos(rot) - y * sin(rot)) + 540).toFloat(),
                (sc * (x * sin(rot) + y * cos(rot)) + 1000).toFloat())
        }

    @Test fun lemniscateIsFigureEight() {
        assertTrue(Figure8.detect(lem(), 1200, h))
        assertTrue(Figure8.detect(lem(a = 0.5), 1200, h))
    }

    @Test fun startingAtTheCrossingCounts() {
        assertTrue(Figure8.detect(lem(a = PI / 2), 1200, h))
    }

    @Test fun rotatedNinetyDegreesCounts() {
        assertTrue(Figure8.detect(lem(rot = PI / 2), 1200, h))
        assertTrue(Figure8.detect(lem(a = 0.3, rot = PI / 2), 1200, h))
    }

    @Test fun shakyFingerStillCounts() {
        val noisy = lem(a = 0.4, n = 150).mapIndexed { i, p ->
            Figure8.Pt(p.x + 6f * sin(i * 2.3f), p.y + 6f * cos(i * 1.7f))
        }
        assertTrue(Figure8.detect(noisy, 1500, h))
    }

    @Test fun circleIsNot() {
        val c = (0 until 80).map { i -> val t = 2 * PI * i / 79
            Figure8.Pt((540 + 300 * cos(t)).toFloat(), (1000 + 300 * sin(t)).toFloat()) }
        assertFalse(Figure8.detect(c, 1200, h))
        val twice = (0 until 120).map { i -> val t = 4.3 * PI * i / 119
            Figure8.Pt((540 + 250 * cos(t)).toFloat(), (1000 + 250 * sin(t)).toFloat()) }
        assertFalse(Figure8.detect(twice, 1500, h))
    }

    @Test fun zigzagIsNot() {
        val z = (0 until 20).map { i -> Figure8.Pt(100f + i * 40f, if (i % 2 == 1) 400f else 100f) }
        assertFalse(Figure8.detect(z, 1200, h))
        val sharp = (0 until 20).map { i -> Figure8.Pt(100f + i * 5f, if (i % 2 == 1) 700f else 100f) }
        assertFalse(Figure8.detect(sharp, 1200, h))
    }

    @Test fun straightLineIsNot() {
        assertFalse(Figure8.detect((0 until 60).map { Figure8.Pt(100f + it * 15f, 200f + it * 10f) }, 800, h))
    }

    @Test fun letterSIsNot() {
        val s = (0 until 80).map { i -> val t = 2 * PI * i / 79
            Figure8.Pt((540 + 300 * sin(t)).toFloat(), (1000 - 150 * t).toFloat()) }
        assertFalse(Figure8.detect(s, 1200, h))
    }

    @Test fun tooFastOrTooSlowIsNot() {
        assertFalse(Figure8.detect(lem(), 299, h))
        assertFalse(Figure8.detect(lem(), 3001, h))
        assertTrue(Figure8.detect(lem(), 300, h))
        assertTrue(Figure8.detect(lem(), 3000, h))
    }

    @Test fun tinyEightIsNot() {
        assertFalse(Figure8.detect(lem(sc = 60.0), 1200, h))   // путь ≈ 315 < 750
    }

    @Test fun tooFewPointsIsNot() {
        assertFalse(Figure8.detect(emptyList(), 1200, h))
        assertFalse(Figure8.detect(lem(n = 5), 1200, h))
    }
}
