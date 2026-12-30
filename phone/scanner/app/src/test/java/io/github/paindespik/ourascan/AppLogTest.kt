package io.github.paindespik.ourascan

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.Instant

class AppLogTest {
    private fun ms(iso: String) = Instant.parse(iso).toEpochMilli()

    // токен не должен попадать в журнал ни из заголовка, ни из URL, ни из «Bearer»
    @Test fun redactTokenHeader() {
        assertEquals("X-Oura-Token: ***", AppLog.redact("X-Oura-Token: abcdefgh123"))
        assertEquals("x-oura-token: ***", AppLog.redact("x-oura-token: abcdefgh123"))
    }

    @Test fun redactTokenInUrl() {
        assertEquals("GET ?token=***&x=1", AppLog.redact("GET ?token=abc123&x=1"))
    }

    @Test fun redactBearer() {
        assertEquals(
            "Authorization: Bearer ***",
            AppLog.redact("Authorization: Bearer QUJDREVGR0hJSktMTU5PUFFSU1RVVldYWVo=")
        )
    }

    // строка из 24+ символов base64/hex — токен неизвестного вида
    @Test fun redactLongRun() {
        assertEquals("***", AppLog.redact("A".repeat(40)))
        assertEquals("token *** more", AppLog.redact("token " + "a".repeat(28) + " more"))
    }

    // обычный текст и числа не трогаем
    @Test fun redactKeepsPlainText() {
        assertEquals("weight 78.1 sent=3", AppLog.redact("weight 78.1 sent=3"))
        assertEquals("hc: SENT sent=3 err=null", AppLog.redact("hc: SENT sent=3 err=null"))
    }

    // строка журнала: ДД.ММ ЧЧ:ММ:СС.ммм уровень тег текст, время МСК
    @Test fun lineFormatMsk() {
        assertEquals(
            "12.12 08:15:03.123 I OuraPush weight 78.1",
            AppLog.line(ms("2026-12-12T05:15:03.123Z"), 'I', "OuraPush", "weight 78.1")
        )
    }

    // стек исключения — одной строкой, токен внутри — замаскирован
    @Test fun lineMultilineAndRedacts() {
        val l = AppLog.line(
            ms("2026-12-12T05:15:03.123Z"), 'E', "CRASH",
            "line a\nline b token=secret12345"
        )
        assertEquals("12.12 08:15:03.123 E CRASH line a⏎line b token=***", l)
    }

    @Test fun trimKeepsLastHalf() {
        val lines = (1..10).map { "line%02d".format(it) }   // 6 байт каждая, всего 60
        assertEquals(lines, AppLog.trim(lines, 60))
        assertEquals(listOf("line09", "line10"), AppLog.trim(lines, 30))
    }

    // размер считается в байтах UTF-8, а не в символах
    @Test fun trimCountsUtf8Bytes() {
        assertTrue(AppLog.trim(listOf("ж".repeat(20)), 30).isEmpty())
    }

    @Test fun recentDropsOlderThanSevenDays() {
        val now = ms("2026-12-12T09:00:00Z")                // 12:00 МСК
        val lines = listOf(
            "04.12 10:00:00.000 I T old",
            "10.12 10:00:00.000 I OuraPush fresh",
            "12.12 08:00:00.000 I OuraPush today",
        )
        assertEquals(lines.drop(1), AppLog.recent(lines, now))
    }

    // строка «из будущего» — прошлый год (журнал переживает Новый год)
    @Test fun recentTreatsFutureAsLastYear() {
        val now = ms("2026-12-12T09:00:00Z")
        assertTrue(AppLog.recent(listOf("31.12 23:00:00.000 I T x"), now).isEmpty())
    }

    // шапка отправляемого журнала: версия приложения, Android, модель, разрешения Health Connect
    @Test fun headerHasVersionAndPermissions() {
        val h = AppLog.header(
            "0.13.0-oss", 34, "Example Phone",
            listOf(HealthWeight.READ_WEIGHT, HealthWeight.READ_BODY_FAT, HealthWeight.READ_LEAN_BODY_MASS),
            ms("2026-12-12T06:15:00Z")
        )
        assertTrue(h, h.contains("0.13.0-oss"))
        assertTrue(h, h.contains("Android 34"))
        assertTrue(h, h.contains("Example Phone"))
        assertTrue(h, h.contains("READ_WEIGHT"))
        assertTrue(h, h.contains("READ_BODY_FAT"))
        assertTrue(h, h.contains("READ_LEAN_BODY_MASS"))
        assertTrue(h, h.contains("12.12.2026 09:15"))
    }

    @Test fun headerWithoutPermissions() {
        val h = AppLog.header("0.13.0-oss", 31, "Pixel", emptyList(), ms("2026-12-12T06:15:00Z"))
        assertTrue(h, h.contains("HC -"))
    }
}
