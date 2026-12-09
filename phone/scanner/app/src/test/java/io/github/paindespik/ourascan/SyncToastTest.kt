package io.github.paindespik.ourascan

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

// шевеление лавы запускает синхронизацию, статус всплывает, держится 5 с и тает в лаве
class SyncToastTest {

    @org.junit.Before fun ruLang() { L10n.lang = Lang.RU }
    @org.junit.After fun resetLang() { L10n.lang = Lang.EN }
    @Test fun risesHoldsFiveSecondsAndMelts() {
        val t = SyncToast("Синхронизация началась", "", born = 10f, seed = 1)
        assertEquals(0f, t.alpha(10f), 0.01f)
        assertTrue("ещё под поверхностью", t.lift(10f) > 1f)
        val up = 10f + SyncToast.RISE
        assertEquals(1f, t.alpha(up), 0.01f)
        assertEquals(0f, t.melt(up + SyncToast.HOLD - 0.01f), 0.01f)
        assertEquals(1f, t.alpha(up + SyncToast.HOLD - 0.01f), 0.01f)   // держится 5 с
        val mid = up + SyncToast.HOLD + SyncToast.MELT / 2
        assertTrue(t.melt(mid) in 0.3f..0.7f && t.alpha(mid) < 1f)
        assertTrue(!t.dead(mid) && t.dead(up + SyncToast.HOLD + SyncToast.MELT))
    }

    @Test fun lettersDripUnevenlyAndStretchWhileMelting() {
        val t = SyncToast("синхронизация", "", born = 0f, seed = 7)
        val hold = SyncToast.RISE + 1f
        for (i in 0 until 13) { assertEquals(0f, t.drip(i, hold), 0.001f); assertEquals(1f, t.stretch(i, hold), 0.001f) }
        val m = SyncToast.RISE + SyncToast.HOLD + SyncToast.MELT * 0.8f
        val d = (0 until 13).map { t.drip(it, m) }
        assertTrue(d.all { it > 0.2f })
        assertTrue("капают одинаково", d.max() - d.min() > 0.3f)
        assertTrue((0 until 13).all { t.stretch(it, m) > 1.2f })
        assertTrue(t.blur(m) > t.blur(hold))
    }

    @Test fun newToastMakesOldOneMeltNow() {
        val t = SyncToast("Синхронизация началась", "", born = 0f, seed = 1)
        t.replace(2f)
        assertEquals(0f, t.melt(2f), 0.01f)
        assertTrue(t.melt(2f + SyncToast.MELT / 2) > 0.3f)
        assertTrue(t.dead(2f + SyncToast.MELT))
        t.replace(1f)   // повторная замена не откладывает таяние
        assertTrue(t.dead(2f + SyncToast.MELT))
    }

    @Test fun statusTexts() {
        assertEquals("Синхронизация успешна" to "в 13:52", SyncStatus.text("done", "13:52", null, serverOk = true))
        assertEquals("Синхронизация успешна" to "в 13:52 · сервер не ответил", SyncStatus.text("done", "13:52", null, serverOk = false))
        assertEquals("Bluetooth выключен" to "последняя удачная в 13:40", SyncStatus.text("bt_off", "13:52", "13:40", true))
        assertEquals("Кольцо не найдено рядом", SyncStatus.text("no_ring", "13:52", null, true).first)
        assertEquals("", SyncStatus.text("no_ring", "13:52", null, true).second)
        assertEquals("Кольцо не привязано", SyncStatus.text("no_key", "13:52", null, true).first)
        assertEquals("Кольцо не ответило", SyncStatus.text("ring_error", "13:52", null, true).first)
        assertEquals("Синхронизация отложена", SyncStatus.text("later", "13:52", null, true).first)
        assertEquals("Синхронизация затянулась", SyncStatus.text("timeout", "13:52", null, true).first)
        assertEquals("Синхронизация не удалась", SyncStatus.text(null, "13:52", null, true).first)
        assertEquals("Сервер не настроен" to "кольцо синхронизировано в 13:52", SyncStatus.text("no_server", "13:52", null, true))
    }

    @Test fun stirStartsSyncOnlyWhenRealAndNotTooOften() {
        val s = 1080f
        assertEquals(SyncStatus.Stir.NONE, SyncStatus.stir(s * 0.1f, s, syncing = false, lastEnd = 0L, now = 1_000_000L))
        assertEquals(SyncStatus.Stir.START, SyncStatus.stir(s * 0.5f, s, syncing = false, lastEnd = 0L, now = 1_000_000L))
        assertEquals(SyncStatus.Stir.SHOW, SyncStatus.stir(s * 0.5f, s, syncing = true, lastEnd = 0L, now = 1_000_000L))
        assertEquals(SyncStatus.Stir.SHOW, SyncStatus.stir(s * 0.5f, s, false, lastEnd = 1_000_000L - 30_000L, now = 1_000_000L))
        assertEquals(SyncStatus.Stir.START, SyncStatus.stir(s * 0.5f, s, false, lastEnd = 1_000_000L - 61_000L, now = 1_000_000L))
    }
    @Test fun englishStatus() {
        L10n.lang = Lang.EN
        assertEquals("Sync started", SyncStatus.start())
        assertEquals("Sync succeeded" to "at 10:05", SyncStatus.text("done", "10:05", null, true))
    }
}
