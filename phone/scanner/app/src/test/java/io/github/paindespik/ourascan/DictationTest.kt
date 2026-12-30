package io.github.paindespik.ourascan

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class DictationTest {
    @Test fun appendToEmpty() = assertEquals("не пил кофе", Dictation.append("", " не пил кофе "))

    @Test fun appendAfterTextWithSpace() =
        assertEquals("гости. Не пил кофе", Dictation.append("гости.", "Не пил кофе"))

    @Test fun appendAfterTrailingSpaceOrNewline() {
        assertEquals("гости Не пил", Dictation.append("гости ", "Не пил"))
        assertEquals("гости\nНе пил", Dictation.append("гости\n", "Не пил"))
    }

    @Test fun appendEmptyKeepsText() = assertEquals("гости", Dictation.append("гости", "  "))

    @Test fun appendCutsToLimit() = assertEquals("абв где", Dictation.append("абв", "где ёжз", max = 7))

    @Test fun parsesServerText() {
        assertEquals("не пил кофе", Dictation.parse("{\"text\":\"не пил кофе\"}"))
        assertEquals("", Dictation.parse("{\"text\":\"\"}"))
        assertNull(Dictation.parse("{}"))
        assertNull(Dictation.parse("не json"))
        assertNull(Dictation.parse(null))
    }

    @Test fun limitIsTwoMinutesOf16kPcm() = assertEquals(16000 * 2 * 120, Dictation.MAX_BYTES)
}
