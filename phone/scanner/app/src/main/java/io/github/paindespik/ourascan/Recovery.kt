package io.github.paindespik.ourascan

import java.io.File
import java.security.MessageDigest

/**
 * Вкладка «Восстановление»: чистая логика (файлы, позиция, время).
 * Треки лежат в filesDir/recovery/<id>-<sha8>.mp3 — новый sha на сервере даёт новое имя.
 */
object Recovery {
    const val DIR = "recovery"
    /** Ближе 5 с к концу — следующий запуск с начала. */
    const val END_MARGIN_MS = 5_000

    fun fileName(t: Track): String = "${t.id}-${t.sha256.take(8)}.mp3"

    /** Имена в каталоге, которых нет среди нужных (старые версии, удалённые треки, недокачанные .part). */
    fun stale(names: List<String>, tracks: List<Track>): List<String> {
        val keep = tracks.map(::fileName).toSet()
        return names.filter { it !in keep }
    }

    /** С какой позиции играть: сохранённая, но 0 если она < 0 или почти в конце. */
    fun resumeAt(posMs: Int, durMs: Int): Int = when {
        posMs <= 0 -> 0
        durMs > 0 && posMs >= durMs - END_MARGIN_MS -> 0
        else -> posMs
    }

    /** «0:05», «5:12», «1:02:03». */
    fun clock(ms: Int): String {
        val s = (ms.coerceAtLeast(0) / 1000)
        val h = s / 3600
        val m = s % 3600 / 60
        val sec = s % 60
        return if (h > 0) "%d:%02d:%02d".format(h, m, sec) else "%d:%02d".format(m, sec)
    }

    /** Размер для кнопки «Скачать (N МБ)», не меньше 1. */
    fun sizeMb(bytes: Long): String = maxOf(1L, Math.round(bytes / 1048576.0)).toString()

    fun sha256Hex(f: File): String {
        val md = MessageDigest.getInstance("SHA-256")
        f.inputStream().use { inp ->
            val buf = ByteArray(64 * 1024)
            while (true) {
                val n = inp.read(buf)
                if (n < 0) break
                md.update(buf, 0, n)
            }
        }
        return md.digest().joinToString("") { "%02x".format(it) }
    }
}
