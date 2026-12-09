package io.github.paindespik.ourascan

import org.junit.Assert.assertEquals
import org.junit.Test
import java.io.File

class RecoveryTest {
    private val sha = "0123456789abcdef" + "0".repeat(48)
    private val t = Track("golovin", "Т", "", 1097.0, 10L, sha)

    @Test fun fileName() {
        assertEquals("golovin-01234567.mp3", Recovery.fileName(t))
    }

    @Test fun stale() {
        val keep = Recovery.fileName(t)
        assertEquals(setOf("golovin-ffffffff.mp3", "old-01234567.mp3", "x.part"),
            Recovery.stale(listOf(keep, "golovin-ffffffff.mp3", "old-01234567.mp3", "x.part"), listOf(t)).toSet())
        assertEquals(emptyList<String>(), Recovery.stale(listOf(keep), listOf(t)))
    }

    @Test fun resumeAt() {
        assertEquals(0, Recovery.resumeAt(0, 600_000))
        assertEquals(312_000, Recovery.resumeAt(312_000, 600_000))
        assertEquals(0, Recovery.resumeAt(595_000, 600_000))      // ≥ dur − 5 с — с начала
        assertEquals(594_999, Recovery.resumeAt(594_999, 600_000))
        assertEquals(0, Recovery.resumeAt(-5, 600_000))
        assertEquals(1000, Recovery.resumeAt(1000, 0))             // длительность неизвестна
    }

    @Test fun clock() {
        assertEquals("0:00", Recovery.clock(0))
        assertEquals("0:05", Recovery.clock(5_400))
        assertEquals("5:12", Recovery.clock(312_000))
        assertEquals("18:17", Recovery.clock(1_097_482))
        assertEquals("1:02:03", Recovery.clock(3_723_000))
        assertEquals("0:00", Recovery.clock(-1))
    }

    @Test fun sizeMb() {
        assertEquals("17", Recovery.sizeMb(17_564_360))
        assertEquals("1", Recovery.sizeMb(10))
    }

    @Test fun sha256Hex() {
        val f = File.createTempFile("rec", ".bin")
        try {
            f.writeText("abc")
            assertEquals("ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad", Recovery.sha256Hex(f))
        } finally { f.delete() }
    }
}
