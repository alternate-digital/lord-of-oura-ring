package io.github.paindespik.ourascan

import kotlin.math.PI
import kotlin.math.sin

/**
 * Кнопки меню настроек цвета обсидиана: по ним периодически пробегает блик,
 * при нажатии кнопка вспыхивает и раздувается. Здесь только время и кривые; рисует ObsidianPainter.
 */
object Obsidian {
    /** Блик повторяется раз в SHEEN_PERIOD с; сам проход длится SHEEN_RUN с. */
    const val SHEEN_PERIOD = 3.6f
    const val SHEEN_RUN = 0.9f
    /** Сдвиг старта по строкам: блик стекает сверху вниз. */
    const val SHEEN_STAGGER = 0.08f
    private const val FROM = -0.35f
    private const val TO = 1.35f

    /** Длительность вспышки при нажатии и насколько кнопка раздувается в пике. */
    const val PRESS_MS = 340L
    const val SWELL = 0.08f

    /**
     * Где центр блика на кнопке row в момент t (0 — левый край, 1 — правый; за краями — ещё/уже не виден),
     * или null, если сейчас пауза между проходами.
     */
    fun sheen(t: Float, row: Int): Float? {
        val local = ((t - row * SHEEN_STAGGER) % SHEEN_PERIOD + SHEEN_PERIOD) % SHEEN_PERIOD
        if (local > SHEEN_RUN) return null
        return FROM + (TO - FROM) * local / SHEEN_RUN
    }

    /** Масштаб и сила вспышки (0..1) через ms миллисекунд после нажатия. */
    fun press(ms: Long): Pair<Float, Float> {
        if (ms < 0 || ms >= PRESS_MS) return 1f to 0f
        val p = ms.toFloat() / PRESS_MS
        val f = (1f - p) * (1f - p)
        return (1f + SWELL * sin(PI * p).toFloat()) to f
    }
}
