package io.github.paindespik.ourascan

import io.github.paindespik.ourascan.Checks.Id
import io.github.paindespik.ourascan.Checks.State
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class ChecksTest {

    @org.junit.Before fun ruLang() { L10n.lang = Lang.RU }
    @org.junit.After fun resetLang() { L10n.lang = Lang.EN }
    private val now = 1_000_000_000L
    private val allOk = Checks.Inputs(
        btPerms = true, btOn = true, notifications = true, batteryUnrestricted = true,
        backgroundRestricted = false, usageAccess = true, vendor = Checks.Vendor.XIAOMI, autostart = true,
        syncState = "ENQUEUED", nextRunMs = now + 7 * 60_000L, nowMs = now)

    private fun state(items: List<Checks.Item>, id: Id) = items.first { it.id == id }.state

    @Test
    fun allEnabled() {
        val items = Checks.items(allOk)
        assertTrue(items.all { it.state == State.OK })
        assertEquals("Всё включено", Checks.summary(items))
    }

    @Test
    fun missingListedInSummary() {
        val items = Checks.items(allOk.copy(btOn = false, batteryUnrestricted = false))
        assertEquals(State.OFF, state(items, Id.BT_ON))
        assertEquals(State.OFF, state(items, Id.BATTERY))
        assertEquals("Не включено: 2 — Bluetooth включён, Батарея: без ограничений", Checks.summary(items))
    }

    @Test
    fun backgroundRestrictedIsOff() {
        assertEquals(State.OFF, state(Checks.items(allOk.copy(backgroundRestricted = true)), Id.BACKGROUND))
    }

    @Test
    fun autostartOnlyOnXiaomiAndUnknownWhenUndetectable() {
        assertFalse(Checks.items(allOk.copy(vendor = Checks.Vendor.OTHER)).any { it.id == Id.AUTOSTART })
        val items = Checks.items(allOk.copy(autostart = null))
        assertEquals(State.UNKNOWN, state(items, Id.AUTOSTART))
        assertEquals("Всё включено, кроме непроверяемого: Автозапуск (Xiaomi)", Checks.summary(items))
        assertEquals(State.OFF, state(Checks.items(allOk.copy(autostart = false)), Id.AUTOSTART))
    }

    @Test
    fun vivoShowsAutostartAndBackgroundPowerAsManual() {
        val items = Checks.items(allOk.copy(vendor = Checks.Vendor.VIVO, autostart = null))
        val auto = items.first { it.id == Id.AUTOSTART }
        val power = items.first { it.id == Id.VENDOR_POWER }
        assertEquals("Автозапуск (vivo)", auto.title)
        assertEquals(State.UNKNOWN, auto.state)
        assertEquals("Высокое энергопотребление в фоне (vivo)", power.title)
        assertEquals(State.UNKNOWN, power.state)
        assertTrue(power.note.contains("Батарея"))
        assertEquals("Всё включено, кроме непроверяемого: Автозапуск (vivo), Высокое энергопотребление в фоне (vivo)",
            Checks.summary(items))
        assertFalse(Checks.items(allOk).any { it.id == Id.VENDOR_POWER })
    }

    @Test
    fun vendorFromManufacturer() {
        assertEquals(Checks.Vendor.VIVO, Checks.vendorOf("vivo"))
        assertEquals(Checks.Vendor.VIVO, Checks.vendorOf("iQOO"))
        assertEquals(Checks.Vendor.XIAOMI, Checks.vendorOf("Xiaomi"))
        assertEquals(Checks.Vendor.XIAOMI, Checks.vendorOf("POCO"))
        assertEquals(Checks.Vendor.OTHER, Checks.vendorOf("Google"))
    }

    @Test
    fun syncOffWhenNotScheduled() {
        assertEquals(State.OFF, state(Checks.items(allOk.copy(syncState = null, nextRunMs = null)), Id.SYNC))
        assertEquals(State.OFF, state(Checks.items(allOk.copy(syncState = "CANCELLED")), Id.SYNC))
        assertEquals(State.OK, state(Checks.items(allOk.copy(syncState = "RUNNING")), Id.SYNC))
    }

    @Test
    fun nextRunText() {
        assertEquals("через 7 мин", Checks.nextRun("ENQUEUED", now + 7 * 60_000L, now))
        assertEquals("через 1 мин", Checks.nextRun("ENQUEUED", now + 20_000L, now))
        assertEquals("идёт сейчас", Checks.nextRun("RUNNING", null, now))
        assertEquals("не запланирована", Checks.nextRun(null, null, now))
        assertEquals("остановлена", Checks.nextRun("CANCELLED", null, now))
        assertEquals("ждёт условий", Checks.nextRun("ENQUEUED", Long.MAX_VALUE, now))
        assertEquals("ждёт условий", Checks.nextRun("ENQUEUED", null, now))
        // время прошло, а цикл не начался — система его не пускает
        assertEquals("опаздывает на 42 мин — система не запускает", Checks.nextRun("ENQUEUED", now - 42 * 60_000L, now))
        assertEquals("сейчас", Checks.nextRun("ENQUEUED", now - 2 * 60_000L, now))
    }
    @Test fun englishNextRun() {
        L10n.lang = Lang.EN
        assertEquals("not scheduled", Checks.nextRun(null, null, now))
    }
}
