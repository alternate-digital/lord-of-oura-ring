package io.github.paindespik.ourascan

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.Instant
import java.time.temporal.ChronoUnit

class HealthWeightTest {
    // Android 14+: интент контракта androidx — внутренний action ComponentActivity
    // (androidx.activity.result.contract.action.REQUEST_PERMISSIONS); обычная Activity его не
    // запустит (ActivityNotFoundException, выход из настроек), поэтому — платформенный requestPermissions.
    @Test fun runtimeRequestFromAndroid14() {
        assertTrue(HealthWeight.usesRuntimeRequest(34))
        assertTrue(HealthWeight.usesRuntimeRequest(36))
        assertEquals(false, HealthWeight.usesRuntimeRequest(33))
    }

    // строка разрешения совпадает с той, что выдаёт библиотека, и объявлена в манифесте
    @Test fun readWeightPermissionName() {
        assertEquals(
            androidx.health.connect.client.permission.HealthPermission
                .getReadPermission(androidx.health.connect.client.records.WeightRecord::class),
            HealthWeight.READ_WEIGHT
        )
        assertEquals("android.permission.health.READ_WEIGHT", HealthWeight.READ_WEIGHT)
    }

    private fun ms(iso: String) = Instant.parse(iso).toEpochMilli()

    // вес за день вводится дважды (Picooc + ручная правка) — уходит только поздняя запись
    @Test fun lastRecordOfDayWins() {
        val t1 = ms("2026-12-10T06:00:00Z")
        val t2 = ms("2026-12-10T07:30:00Z")
        assertEquals(
            listOf("2026-12-10" to 78.1),
            HealthWeight.toSend(listOf(t1 to 77.9, t2 to 78.1), 0L)
        )
    }

    // уже отправленное не повторяется: сравнение строгое, по времени записи
    @Test fun alreadySentNotRepeated() {
        val t = ms("2026-12-10T06:00:00Z")
        assertTrue(HealthWeight.toSend(listOf(t to 78.1), t).isEmpty())
        assertTrue(HealthWeight.toSend(listOf(t to 78.1), t + 1).isEmpty())
    }

    // день — по Москве: 23:30 UTC — это 02:30 следующего дня МСК
    @Test fun lateUtcRecordIsNextMskDay() {
        val t = ms("2026-12-09T23:30:00Z")
        assertEquals(listOf("2026-12-10" to 77.6), HealthWeight.toSend(listOf(t to 77.6), 0L))
    }

    @Test fun daysSortedOldestFirst() {
        val a = ms("2026-12-08T06:00:00Z")
        val b = ms("2026-12-09T06:00:00Z")
        assertEquals(
            listOf("2026-12-08" to 78.4, "2026-12-09" to 78.0),
            HealthWeight.toSend(listOf(b to 78.0, a to 78.4), 0L)
        )
    }

    // Health Connect читает в фоне (воркер) только с READ_HEALTH_DATA_IN_BACKGROUND:
    // без него чтение из воркера падает SecurityException, и вес Picooc не уходит
    @Test fun backgroundPermissionName() {
        assertEquals(
            androidx.health.connect.client.permission.HealthPermission.PERMISSION_READ_HEALTH_DATA_IN_BACKGROUND,
            HealthWeight.READ_BACKGROUND
        )
    }

    // 0.13.0: тот же проход чтения — вес, процент жира и сухая масса; фон по-прежнему по возможности
    @Test fun requestBackgroundWhenAvailable() {
        assertEquals(
            listOf(
                HealthWeight.READ_WEIGHT, HealthWeight.READ_BODY_FAT, HealthWeight.READ_LEAN_BODY_MASS,
                HealthWeight.READ_BACKGROUND
            ),
            HealthWeight.permissions(true)
        )
        assertEquals(
            listOf(HealthWeight.READ_WEIGHT, HealthWeight.READ_BODY_FAT, HealthWeight.READ_LEAN_BODY_MASS),
            HealthWeight.permissions(false)
        )
    }

    @Test fun compositionPermissionNames() {
        assertEquals(
            androidx.health.connect.client.permission.HealthPermission
                .getReadPermission(androidx.health.connect.client.records.BodyFatRecord::class),
            HealthWeight.READ_BODY_FAT
        )
        assertEquals("android.permission.health.READ_BODY_FAT", HealthWeight.READ_BODY_FAT)
        assertEquals(
            androidx.health.connect.client.permission.HealthPermission
                .getReadPermission(androidx.health.connect.client.records.LeanBodyMassRecord::class),
            HealthWeight.READ_LEAN_BODY_MASS
        )
        assertEquals("android.permission.health.READ_LEAN_BODY_MASS", HealthWeight.READ_LEAN_BODY_MASS)
    }

    // ключ веса — прежний: после обновления уже отправленный вес не уходит заново
    @Test fun prefsKeys() {
        assertEquals("hc_weight_last", HealthWeight.PREF_LAST)
        assertEquals("hc_fat_last", HealthWeight.PREF_FAT_LAST)
        assertEquals("hc_lean_last", HealthWeight.PREF_LEAN_LAST)
        assertEquals("hc_history_done", HealthWeight.PREF_HISTORY_DONE)
    }

    // три вида за один проход: у каждого свой последний отправленный момент,
    // в дне — поздняя запись, дни от старых к новым
    @Test fun toSendAllThreeKinds() {
        val w1 = ms("2026-12-08T05:00:00Z")
        val w2 = ms("2026-12-08T07:00:00Z")
        val f = ms("2026-12-09T05:00:00Z")
        val l = ms("2026-12-07T05:00:00Z")
        val byKind = linkedMapOf(
            "weight" to listOf(w1 to 78.0, w2 to 77.8),
            "fat_pct" to listOf(f to 24.2),
            "lean_kg" to listOf(l to 58.8),
        )
        assertEquals(
            listOf(
                Triple("lean_kg", "2026-12-07", 58.8),
                Triple("weight", "2026-12-08", 77.8),
                Triple("fat_pct", "2026-12-09", 24.2),
            ),
            HealthWeight.toSendAll(byKind, mapOf("weight" to w1))
        )
    }

    // вид, у которого всё уже отправлено, не даёт событий вовсе
    @Test fun toSendAllSkipsSentKind() {
        val f = ms("2026-12-09T05:00:00Z")
        assertTrue(
            HealthWeight.toSendAll(
                mapOf("fat_pct" to listOf(f to 24.2)),
                mapOf("fat_pct" to f)
            ).isEmpty()
        )
    }

    // история 30 дней — пока не сделана первая полная синхронизация, дальше 48 часов
    @Test fun historyThirtyDaysUntilFirstDone() {
        val now = Instant.parse("2026-12-11T10:00:00Z")
        assertEquals(now.minus(30, ChronoUnit.DAYS), HealthWeight.historyFrom(now, firstDone = false))
        assertEquals(now.minus(2, ChronoUnit.DAYS), HealthWeight.historyFrom(now, firstDone = true))
    }

    // статус под кнопкой: вес без фона — «только при открытом приложении»
    @Test fun statusKeys() {
        assertEquals("srv.hc_off", HealthWeight.statusKey(weight = false, background = true, bgAvailable = true))
        assertEquals("srv.hc_on", HealthWeight.statusKey(weight = true, background = true, bgAvailable = true))
        assertEquals("srv.hc_on_fg", HealthWeight.statusKey(weight = true, background = false, bgAvailable = true))
        assertEquals("srv.hc_on_fg", HealthWeight.statusKey(weight = true, background = false, bgAvailable = false))
    }

    // 0.12.4: строка «что видит Health Connect» в настройках — без журнала телефона
    // иначе не понять, где теряется вес
    private fun ru(o: HealthWeight.Outcome): String {
        val was = L10n.lang
        L10n.lang = Lang.RU
        try { return HealthWeight.outcomeLine(o) } finally { L10n.lang = was }
    }

    @Test fun outcomeEmpty() {
        assertEquals("Health Connect: за 48 ч записей веса нет",
            ru(HealthWeight.Outcome(HealthWeight.Kind.EMPTY)))
    }

    @Test fun outcomeSentShowsWeightAndMskTime() {
        val line = ru(HealthWeight.Outcome(HealthWeight.Kind.SENT, ms("2026-12-11T05:05:00Z"), 78.1, 1))
        assertTrue(line, line.contains("78,1 кг"))
        assertTrue(line, line.contains("11.12 08:05"))
        assertTrue(line, line.contains("отправлен"))
    }

    @Test fun outcomeUpToDate() {
        val line = ru(HealthWeight.Outcome(HealthWeight.Kind.UP_TO_DATE, ms("2026-12-11T05:05:00Z"), 78.1))
        assertTrue(line, line.contains("уже на сервере"))
    }

    @Test fun outcomeErrorNamesException() {
        val line = ru(HealthWeight.Outcome(HealthWeight.Kind.ERROR, err = "SecurityException"))
        assertTrue(line, line.contains("SecurityException"))
    }

    @Test fun outcomePostFailed() {
        val line = ru(HealthWeight.Outcome(HealthWeight.Kind.POST_FAILED, ms("2026-12-11T05:05:00Z"), 78.1))
        assertTrue(line, line.contains("сервер не принял"))
    }
}
