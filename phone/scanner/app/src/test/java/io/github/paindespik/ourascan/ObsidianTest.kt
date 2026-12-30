package io.github.paindespik.ourascan

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class ObsidianTest {
    @Test fun sheenRunsAcrossThenRests() {
        val a = Obsidian.sheen(0f, 0)!!
        val b = Obsidian.sheen(Obsidian.SHEEN_RUN / 2, 0)!!
        assertTrue(a < 0f)                                  // начинает за левым краем
        assertTrue(b > a)                                   // едет вправо
        assertEquals(0.5f, b, 0.05f)                        // к середине прохода — середина кнопки
        assertNull(Obsidian.sheen(Obsidian.SHEEN_RUN + 0.1f, 0))   // потом пауза
        assertTrue(Obsidian.sheen(Obsidian.SHEEN_PERIOD, 0)!! < 0f) // и снова
    }

    @Test fun sheenCascadesDownRows() {
        // нижняя строка стартует позже верхней
        assertNull(Obsidian.sheen(0f, 3))
        val t = 3 * Obsidian.SHEEN_STAGGER + 0.01f
        assertTrue(Obsidian.sheen(t, 3)!! < 0.1f)
    }

    @Test fun pressFlashesAndSwells() {
        val (s0, f0) = Obsidian.press(0L)
        assertEquals(1f, s0, 1e-4f); assertEquals(1f, f0, 1e-4f)
        val (sMid, fMid) = Obsidian.press(Obsidian.PRESS_MS / 2)
        assertEquals(1f + Obsidian.SWELL, sMid, 0.01f)
        assertTrue(fMid in 0.1f..0.5f)
        val (sEnd, fEnd) = Obsidian.press(Obsidian.PRESS_MS)
        assertEquals(1f, sEnd, 1e-4f); assertEquals(0f, fEnd, 1e-4f)
        assertEquals(1f to 0f, Obsidian.press(-5L))
        assertEquals(1f to 0f, Obsidian.press(Obsidian.PRESS_MS * 3))
    }
}
