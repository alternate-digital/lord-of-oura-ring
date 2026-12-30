package io.github.paindespik.ourascan

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class BubbleBgTest {
    private fun alpha(c: Int) = c ushr 24
    private fun rgb(c: Int) = c and 0xFFFFFF

    // по умолчанию фон пузыря непрозрачен на 35 %, фиолетовый
    @Test fun defaultIs35PercentViolet() {
        assertEquals(35, BubbleBg.DEFAULT_ALPHA)
        assertEquals("violet", BubbleBg.COLORS[BubbleBg.DEFAULT_COLOR].key)
        val f = BubbleBg.fill(BubbleBg.DEFAULT_ALPHA, BubbleBg.DEFAULT_COLOR, 0x000000)
        assertEquals(3, f.size)
        assertEquals(89, alpha(f[0]))                        // 0.35 · 255
        assertTrue(alpha(f[1]) in 85..88 && alpha(f[2]) in 78..84)   // к кромке чуть прозрачнее, как было
        assertEquals(0x2A0E5C, rgb(f[0]))
    }

    @Test fun blueKeepsOldColours() {
        val f = BubbleBg.fill(45, 0, 0x000000)
        assertEquals(115, alpha(f[0]))
        assertEquals(0x0C1F6E, rgb(f[0]))                    // прежний глубокий синий
        assertEquals(0x040C30, rgb(f[2]))
    }

    @Test fun fullAlphaKeepsOldLook() {
        val f = BubbleBg.fill(100, 0, 0x7AF0FF)
        assertEquals(255, alpha(f[0]))
        assertEquals(0x040C30 + (0x7AF0FF shr 3 and 0x1F1F1F), rgb(f[2]))   // отсвет капли у кромки
    }

    // прозрачность и цвет — в настройках, по нажатию по кругу
    @Test fun alphaCycles() {
        val seen = mutableListOf(BubbleBg.DEFAULT_ALPHA)
        repeat(BubbleBg.ALPHAS.size) { seen += BubbleBg.nextAlpha(seen.last()) }
        assertEquals(BubbleBg.DEFAULT_ALPHA, seen.last())
        assertEquals(BubbleBg.ALPHAS.toSet(), seen.toSet())
        assertTrue(BubbleBg.nextAlpha(37) in BubbleBg.ALPHAS)   // не из списка — снова в списке
    }

    @Test fun colorCyclesAndEveryColorHasName() {
        val n = BubbleBg.COLORS.size
        assertTrue(n >= 4)
        assertEquals(1, BubbleBg.nextColor(0))
        assertEquals(0, BubbleBg.nextColor(n - 1))
        assertEquals(0, BubbleBg.nextColor(99))
        for (c in BubbleBg.COLORS) {
            assertTrue(L10n.en.containsKey("bubble.color.${c.key}") && L10n.ru.containsKey("bubble.color.${c.key}"))
            assertEquals(3, BubbleBg.fill(45, BubbleBg.COLORS.indexOf(c), 0).size)
        }
        assertEquals(BubbleBg.COLORS[0].center, rgb(BubbleBg.fill(45, 99, 0)[0]))   // битый номер — синий
    }
}
