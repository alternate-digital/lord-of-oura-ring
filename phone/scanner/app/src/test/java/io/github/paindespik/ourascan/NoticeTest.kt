package io.github.paindespik.ourascan

import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File

/** NOTICE.md in the repository root lists every third-party part shipped in the APK and the disclaimer. */
class NoticeTest {
    private val notice: String by lazy {
        val f = generateSequence(File("").absoluteFile) { it.parentFile }.map { File(it, "NOTICE.md") }
            .first { it.isFile && it.parentFile.resolve("phone").isDirectory }
        f.readText()
    }

    @Test fun listsEveryComponentWithItsLicense() {
        for (s in listOf("Lord of Oura Ring", "paindespik", "open_oura", "Thomas Marchand", "AntV Infographic 0.2.20",
                "Comfortaa", "SIL Open Font License 1.1", "CC0", "40 CC0 water / splash / slime SFX",
                "Bubble Sound Effects", "lava_flow", "MIT"))
            assertTrue("NOTICE.md lacks: $s", notice.contains(s))
    }

    @Test fun keepsTheDisclaimer() {
        for (s in listOf("Ōura Health Oy", "not affiliated", "trademark", "warranty", "terms of"))
            assertTrue("NOTICE.md lacks: $s", notice.contains(s))
    }
}
