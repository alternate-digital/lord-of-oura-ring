package io.github.paindespik.ourascan

import android.content.Context
import android.graphics.Typeface
import android.view.View
import android.view.ViewGroup
import android.widget.TextView

/**
 * Шрифт приложения — тот же, что у надписи «Синхронизация началась»:
 * Comfortaa из assets, ось wght 600; заголовки — 700. Нет шрифта — системный sans-serif-medium.
 */
object AppFont {
    const val ASSET = "fonts/Comfortaa.ttf"
    private const val REGULAR = 600
    private const val BOLD = 700
    private val cache = HashMap<Int, Typeface>()

    fun weight(bold: Boolean): Int = if (bold) BOLD else REGULAR

    fun get(ctx: Context, bold: Boolean = false): Typeface {
        val w = weight(bold)
        return synchronized(cache) {
            cache.getOrPut(w) {
                runCatching {
                    Typeface.Builder(ctx.assets, ASSET).setFontVariationSettings("'wght' $w").build()
                }.getOrNull() ?: Typeface.create("sans-serif-medium", if (bold) Typeface.BOLD else Typeface.NORMAL)
            }
        }
    }

    /** Ставит шрифт всем надписям, полям и кнопкам дерева; жирные остаются жирными. */
    fun applyTree(v: View) {
        if (v is TextView) v.typeface = get(v.context, v.typeface?.isBold == true)
        if (v is ViewGroup) for (i in 0 until v.childCount) applyTree(v.getChildAt(i))
    }
}
