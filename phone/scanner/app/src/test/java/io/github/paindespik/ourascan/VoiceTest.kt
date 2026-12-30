package io.github.paindespik.ourascan

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class VoiceTest {
    @org.junit.Before fun ruLang() { L10n.lang = Lang.RU }
    @org.junit.After fun resetLang() { L10n.lang = Lang.EN }
    private val now = 1_796_700_000L
    private fun v(id: Long, created: Long, kind: String = "night") = Voice(id, kind, "2026-12-08", created, 60.0)

    @Test fun pickNewestUnseen() {
        val list = listOf(v(12, now - 60), v(11, now - 120), v(9, now - 600))
        assertEquals(12L, VoiceNotice.pick(list, 0L, now)!!.id)
        assertEquals(12L, VoiceNotice.pick(list.reversed(), 10L, now)!!.id)
        assertNull(VoiceNotice.pick(list, 12L, now))
    }

    @Test fun pickSkipsOlderThan12h() {
        assertNull(VoiceNotice.pick(listOf(v(5, now - 12 * 3600 - 1)), 0L, now))
        assertEquals(5L, VoiceNotice.pick(listOf(v(5, now - 12 * 3600)), 0L, now)!!.id)
        assertEquals(4L, VoiceNotice.pick(listOf(v(5, now - 13 * 3600), v(4, now - 3600)), 0L, now)!!.id)
    }

    @Test fun pickEmpty() {
        assertNull(VoiceNotice.pick(emptyList(), 0L, now))
    }

    @Test fun labels() {
        assertEquals("Утро — разбор ночи, 1 мин 5 с", TodayText.voiceLabel(Voice(1, "night", "d", 0, 65.0)))
        assertEquals("Вечер — итог дня, 45 с", TodayText.voiceLabel(Voice(1, "steps", "d", 0, 44.6)))
        assertEquals("Неделя — выводы, 3 мин", TodayText.voiceLabel(Voice(1, "week", "d", 0, 180.0)))
        assertEquals("Питание — разбор, 1 мин", TodayText.voiceLabel(Voice(1, "food", "d", 0, 60.0)))
        assertEquals("Комментарий", TodayText.voiceLabel(Voice(1, "other", "d", 0, 0.0)))
    }

    @Test fun mp3Header() {
        assertTrue(VoiceNotice.isMp3("ID3".toByteArray() + ByteArray(10)))
        assertTrue(VoiceNotice.isMp3(byteArrayOf(0xFF.toByte(), 0xFB.toByte(), 0x90.toByte())))
        assertFalse(VoiceNotice.isMp3(byteArrayOf(0xFF.toByte(), 0x1B)))
        assertFalse(VoiceNotice.isMp3("<html>".toByteArray()))
        assertFalse(VoiceNotice.isMp3(ByteArray(0)))
        assertFalse(VoiceNotice.isMp3(byteArrayOf(0xFF.toByte())))
    }

    @Test fun staleCacheFiles() {
        val names = listOf("voice-12.mp3", "voice-9.mp3", "voice-3.mp3", "voice-12.mp3.part", "other.bin", "voice-x.mp3")
        assertEquals(listOf("voice-3.mp3", "voice-12.mp3.part", "voice-x.mp3"),
            VoiceNotice.stale(names, listOf(v(12, now), v(9, now))))
        assertEquals(listOf("voice-12.mp3", "voice-9.mp3", "voice-3.mp3", "voice-12.mp3.part", "voice-x.mp3"),
            VoiceNotice.stale(names, emptyList()))
        assertEquals("voice-12.mp3", VoiceNotice.fileName(12L))
    }
}
