package io.github.paindespik.ourascan

import kotlin.math.abs

/** Треки рекавери в раскрытом пузыре стекла: чистая логика строк — подпись, перемотка, попадание. */
object GlassTracks {
    /**
     * Подпись строки — как кнопка в MainActivity.updateTracks. loadingPct — идёт скачивание;
     * playing — трек в плеере (true играет, false на паузе), null — не он; posMs — откуда продолжить.
     */
    fun label(loadingPct: Int?, failed: Boolean, playing: Boolean?, have: Boolean, posMs: Int, sizeBytes: Long): String = when {
        loadingPct != null -> L10n.t("tr.loading", loadingPct)
        playing == true -> L10n.t("tr.pause")
        playing == false -> L10n.t("tr.resume")
        !have && failed -> L10n.t("tr.failed")
        !have -> L10n.t("tr.download", Recovery.sizeMb(sizeBytes))
        posMs > 0 -> L10n.t("tr.resume_from", Recovery.clock(posMs))
        else -> L10n.t("tr.listen")
    }

    /** Позиция по касанию полосы x ∈ [left, left + width], в пределах трека. */
    fun seekMs(x: Float, left: Float, width: Float, durMs: Int): Int {
        if (width <= 0f || durMs <= 0) return 0
        return (((x - left) / width).coerceIn(0f, 1f) * durMs).toInt()
    }

    /** Строка, в чей центр ± h (h — половина высоты строки) попал y, или -1. */
    fun rowAt(y: Float, centers: List<Float>, h: Float): Int = centers.indexOfFirst { abs(y - it) <= h }

    /** Доля прослушанного 0..1. */
    fun share(posMs: Int, durMs: Int): Float = if (durMs <= 0) 0f else (posMs.toFloat() / durMs).coerceIn(0f, 1f)
}
