package io.github.paindespik.ourascan

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class ServerPrefsTest {
    @Test fun normalizeAddsHttpsAndDropsTrailingSlash() {
        assertEquals("https://host.example/oura", ServerPrefs.normalize("host.example/oura/").getOrThrow())
        assertEquals("https://h", ServerPrefs.normalize("https://h/").getOrThrow())
        assertEquals("http://192.168.1.10:8091", ServerPrefs.normalize("  http://192.168.1.10:8091  ").getOrThrow())
    }

    @Test fun normalizeRejectsOtherSchemesAndEmpty() {
        assertTrue(ServerPrefs.normalize("ftp://h").isFailure)
        assertTrue(ServerPrefs.normalize("").isFailure)
        assertTrue(ServerPrefs.normalize("   ").isFailure)
        assertTrue(ServerPrefs.normalize("https://").isFailure)
    }

    @Test fun activitySettingsBounds() {
        assertTrue(ServerPrefs.validGoal(50))
        assertTrue(ServerPrefs.validGoal(600))
        assertTrue(ServerPrefs.validGoal(3000))
        assertFalse(ServerPrefs.validGoal(49))
        assertFalse(ServerPrefs.validGoal(3001))
        assertTrue(ServerPrefs.validAge(10))
        assertTrue(ServerPrefs.validAge(100))
        assertFalse(ServerPrefs.validAge(9))
        assertFalse(ServerPrefs.validAge(101))
    }

    @Test fun warningOnlyForPlainHttpToPublicHost() {
        assertNotNull(ServerPrefs.warning("http://203.0.113.5"))
        assertNotNull(ServerPrefs.warning("http://host.example/oura"))
        assertNull(ServerPrefs.warning("http://192.168.1.10:8091"))
        assertNull(ServerPrefs.warning("http://10.0.0.2"))
        assertNull(ServerPrefs.warning("http://localhost:8091"))
        assertNull(ServerPrefs.warning("https://h"))
    }

    // 0.11.0-oss собрана без адреса: у установленного приложения seeded=true, а url пуст.
    // Значения сборки должны заполнить пустые настройки при любом запуске, не только первом.
    @Test fun resolveFillsEmptyStoredFromBuild() {
        assertEquals(Server("https://srv.example/oura", "tok"),
            ServerPrefs.resolve(null, null, "srv.example/oura/", "tok"))
        assertEquals(Server("https://srv.example/oura", "tok"),
            ServerPrefs.resolve("", "", "https://srv.example/oura", "tok"))
        assertEquals(Server("https://srv.example/oura", "tok"),
            ServerPrefs.resolve("https://old.example", "", "https://srv.example/oura", "tok"))
    }

    @Test fun resolveKeepsCompleteStored() {
        assertEquals(Server("https://mine.example", "my"),
            ServerPrefs.resolve("https://mine.example", "my", "https://srv.example/oura", "tok"))
    }

    @Test fun resolveNullWithoutStoredOrBuild() {
        assertNull(ServerPrefs.resolve(null, null, "", ""))
        assertNull(ServerPrefs.resolve("", "", "https://srv.example/oura", ""))
        assertNull(ServerPrefs.resolve(null, null, "ftp://x", "tok"))
    }
}
