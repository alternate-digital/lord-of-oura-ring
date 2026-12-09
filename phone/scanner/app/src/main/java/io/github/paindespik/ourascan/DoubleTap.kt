package io.github.paindespik.ourascan

import kotlin.math.hypot

/** Двойной тап: второй тап не позже windowMs после первого и не дальше slop пикселей. */
class DoubleTap(private val windowMs: Long, private val slop: Float) {
    private var at = -1L
    private var x = 0f
    private var y = 0f

    /** Отметить тап; true — это второй тап пары (после него счёт начинается заново). */
    fun tap(t: Long, tx: Float, ty: Float): Boolean {
        if (at >= 0 && t - at <= windowMs && hypot(tx - x, ty - y) <= slop) { at = -1; return true }
        at = t; x = tx; y = ty
        return false
    }

    fun reset() { at = -1 }
}
