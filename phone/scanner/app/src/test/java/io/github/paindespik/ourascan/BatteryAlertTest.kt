package io.github.paindespik.ourascan

import org.junit.Assert.assertEquals
import org.junit.Test

class BatteryAlertTest {
    @Test
    fun notifiesOnceBelow20() {
        var armed = true
        val first = BatteryAlert.decide(19, armed)
        assertEquals(Pair(true, false), first)
        armed = first.second
        // ещё ниже — повторно не уведомляем
        assertEquals(Pair(false, false), BatteryAlert.decide(15, armed))
        assertEquals(Pair(true, false), BatteryAlert.decide(20, true))   // ровно 20 — уведомить
        assertEquals(Pair(false, true), BatteryAlert.decide(21, true))
    }

    @Test
    fun rearmsAbove50() {
        assertEquals(Pair(false, true), BatteryAlert.decide(51, false))
        // после перезарядки снова уведомляем
        assertEquals(Pair(true, false), BatteryAlert.decide(18, BatteryAlert.decide(80, false).second))
    }

    @Test
    fun noRearmAt40() {
        assertEquals(Pair(false, false), BatteryAlert.decide(40, false))
        assertEquals(Pair(false, false), BatteryAlert.decide(50, false))   // 50 — ещё не «выше 50»
        assertEquals(Pair(false, false), BatteryAlert.decide(10, false))
    }

    @Test
    fun batteryFromCoreStatus() {
        assertEquals(87, batteryFromStatus("""{"state":"done","cursor":5,"battery":87}"""))
        assertEquals(100, batteryFromStatus("""{"battery": 100, "state":"done"}"""))
        // 0 — значение по умолчанию ядра: кольцо заряд не отдало
        assertEquals(null, batteryFromStatus("""{"state":"error","battery":0}"""))
        assertEquals(null, batteryFromStatus("""{"state":"idle"}"""))
        assertEquals(null, batteryFromStatus("""{"battery":250}"""))
    }
}
