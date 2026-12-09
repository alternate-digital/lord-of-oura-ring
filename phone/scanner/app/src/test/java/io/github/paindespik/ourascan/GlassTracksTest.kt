package io.github.paindespik.ourascan

import org.junit.Assert.assertEquals
import org.junit.Test

// треки рекавери играют прямо в раскрытом пузыре — подписи как у кнопок «Восстановления»
class GlassTracksTest {

    @org.junit.Before fun ruLang() { L10n.lang = Lang.RU }
    @org.junit.After fun resetLang() { L10n.lang = Lang.EN }
    @Test fun labelFollowsPlayerAndFile() {
        assertEquals("скачиваю… 40 %", GlassTracks.label(40, true, null, false, 0, 5_000_000))
        assertEquals("❚❚  Пауза", GlassTracks.label(null, false, true, true, 1000, 5_000_000))
        assertEquals("▶  Продолжить", GlassTracks.label(null, true, false, true, 1000, 5_000_000))
        assertEquals("не скачалось — ещё раз", GlassTracks.label(null, true, null, false, 0, 5_000_000))
        assertEquals("Скачать (5 МБ)", GlassTracks.label(null, false, null, false, 0, 5_242_880))
        assertEquals("▶  Продолжить с 1:05", GlassTracks.label(null, false, null, true, 65_000, 5_000_000))
        assertEquals("▶  Слушать", GlassTracks.label(null, false, null, true, 0, 5_000_000))
        // ошибка скачивания не мешает, если файл уже есть
        assertEquals("▶  Слушать", GlassTracks.label(null, true, null, true, 0, 5_000_000))
    }

    @Test fun seekIsShareOfBarClamped() {
        assertEquals(30_000, GlassTracks.seekMs(150f, 100f, 200f, 120_000))
        assertEquals(0, GlassTracks.seekMs(50f, 100f, 200f, 120_000))
        assertEquals(120_000, GlassTracks.seekMs(500f, 100f, 200f, 120_000))
        assertEquals(0, GlassTracks.seekMs(150f, 100f, 0f, 120_000))
    }

    @Test fun rowAtFindsRowByCenterAndHalfHeight() {
        val ys = listOf(100f, 200f, 300f)
        assertEquals(0, GlassTracks.rowAt(120f, ys, 40f))
        assertEquals(2, GlassTracks.rowAt(270f, ys, 40f))
        assertEquals(-1, GlassTracks.rowAt(150f, ys, 40f))
        assertEquals(-1, GlassTracks.rowAt(100f, emptyList(), 40f))
    }

    @Test fun progressShare() {
        assertEquals(0.25f, GlassTracks.share(30_000, 120_000), 1e-4f)
        assertEquals(0f, GlassTracks.share(5, 0), 1e-4f)
        assertEquals(1f, GlassTracks.share(200_000, 120_000), 1e-4f)
    }
    @Test fun englishLabels() {
        L10n.lang = Lang.EN
        assertEquals("Download (5 MB)", GlassTracks.label(null, false, null, false, 0, 5_242_880))
    }
}
