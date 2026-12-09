package io.github.paindespik.ourascan

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class DoubleTapTest {
    @Test fun twoQuickNearTapsAreDouble() {
        val d = DoubleTap(300L, 60f)
        assertFalse(d.tap(1000L, 100f, 100f))
        assertTrue(d.tap(1250L, 120f, 110f))
    }

    @Test fun thirdTapStartsOver() {
        val d = DoubleTap(300L, 60f)
        d.tap(0L, 0f, 0f); assertTrue(d.tap(100L, 0f, 0f))
        assertFalse(d.tap(200L, 0f, 0f))
    }

    @Test fun slowOrFarIsNotDouble() {
        val d = DoubleTap(300L, 60f)
        d.tap(0L, 0f, 0f); assertFalse(d.tap(400L, 0f, 0f))
        assertFalse(d.tap(500L, 200f, 0f))
    }

    @Test fun dragResetsTheFirstTap() {
        val d = DoubleTap(300L, 60f)
        d.tap(0L, 0f, 0f); d.reset()
        assertFalse(d.tap(100L, 0f, 0f))
    }
}
