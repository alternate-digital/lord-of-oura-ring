package io.github.paindespik.ourascan

/**
 * Фон раскрытого пузыря (меню настроек и показания): прозрачность и цвет выбираются в настройках
 *. Здесь только цвета градиента; рисует GlassView.oilBlob.
 */
object BubbleBg {
    /** Непрозрачность фона, %: по нажатию на строку меню — следующее значение по кругу. */
    val ALPHAS = listOf(25, 35, 45, 60, 80, 95, 100)
    const val DEFAULT_ALPHA = 35
    const val DEFAULT_COLOR = 2    // фиолетовый

    /** Цвета: центр, середина, кромка (к кромке добавляется отсвет цвета капли). */
    class Color(val key: String, val center: Int, val mid: Int, val edge: Int)

    val COLORS = listOf(
        Color("blue", 0x0C1F6E, 0x07134A, 0x040C30),     // прежний глубокий синий
        Color("black", 0x141418, 0x0A0A0D, 0x050507),
        Color("violet", 0x2A0E5C, 0x1A083D, 0x0F0426),
        Color("emerald", 0x064A3A, 0x033026, 0x021C16),
        Color("burgundy", 0x5A0C22, 0x3A0716, 0x22040D),
    )

    fun nextAlpha(a: Int): Int = ALPHAS.firstOrNull { it > a } ?: ALPHAS.first()

    fun nextColor(i: Int): Int = if (i in 0 until COLORS.size - 1) i + 1 else 0

    /** Три стопа RadialGradient: прежние альфы F5/F0/E0 при 100 %, пропорционально уменьшенные. */
    fun fill(alphaPct: Int, color: Int, tint: Int): IntArray {
        val c = COLORS.getOrElse(color) { COLORS[0] }
        val a0 = (alphaPct.coerceIn(0, 100) * 255 + 50) / 100
        fun a(x: Int) = (a0 * x + 0xF5 / 2) / 0xF5 shl 24
        val edge = c.edge + (tint shr 3 and 0x1F1F1F)
        return intArrayOf(a(0xF5) or c.center, a(0xF0) or c.mid, a(0xE0) or edge)
    }
}
