package io.github.paindespik.ourascan

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File

class AppFontTest {
    @Test fun regularMatchesSyncToast() {
        // «Синхронизация началась» — Comfortaa wght 600
        assertEquals("fonts/Comfortaa.ttf", AppFont.ASSET)
        assertEquals(600, AppFont.weight(bold = false))
    }

    @Test fun boldIsHeavierWithinAxis() {
        // ось wght у Comfortaa — 300…700
        assertEquals(700, AppFont.weight(bold = true))
    }

    @Test fun assetShipsWithApp() {
        assertTrue(File("src/main/assets/" + AppFont.ASSET).isFile)
    }
}
