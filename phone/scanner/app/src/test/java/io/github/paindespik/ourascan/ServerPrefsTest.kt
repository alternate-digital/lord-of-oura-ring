package io.github.paindespik.ourascan

import org.junit.Assert.assertEquals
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

    @Test fun warningOnlyForPlainHttpToPublicHost() {
        assertNotNull(ServerPrefs.warning("http://203.0.113.5"))
        assertNotNull(ServerPrefs.warning("http://host.example/oura"))
        assertNull(ServerPrefs.warning("http://192.168.1.10:8091"))
        assertNull(ServerPrefs.warning("http://10.0.0.2"))
        assertNull(ServerPrefs.warning("http://localhost:8091"))
        assertNull(ServerPrefs.warning("https://h"))
    }
}
