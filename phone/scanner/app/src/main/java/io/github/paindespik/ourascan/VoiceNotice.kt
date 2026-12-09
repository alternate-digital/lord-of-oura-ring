package io.github.paindespik.ourascan

/** Голос ассистента: выбор комментария для уведомления, проверка MP3, имена файлов кэша. */
object VoiceNotice {
    const val MAX_AGE_S = 12 * 3600L
    const val MAX_BYTES = 10 * 1024 * 1024
    private const val PREFIX = "voice-"

    /** Самый новый (по id) комментарий с id > seen и created не старше 12 ч; иначе null. */
    fun pick(voices: List<Voice>, seen: Long, nowS: Long): Voice? =
        voices.filter { it.id > seen && it.created >= nowS - MAX_AGE_S }.maxByOrNull { it.id }

    /** Начало MP3: «ID3» или кадр 0xFF, затем байт с тремя старшими битами синхронизации. */
    fun isMp3(b: ByteArray): Boolean =
        (b.size >= 3 && b[0] == 'I'.code.toByte() && b[1] == 'D'.code.toByte() && b[2] == '3'.code.toByte()) ||
            (b.size >= 2 && b[0] == 0xFF.toByte() && (b[1].toInt() and 0xE0) == 0xE0)

    fun fileName(id: Long) = "$PREFIX$id.mp3"

    /** Файлы кэша голоса (voice-*), которых нет в текущем списке, включая недокачанные .part. */
    fun stale(names: List<String>, voices: List<Voice>): List<String> {
        val keep = voices.map { fileName(it.id) }.toSet()
        return names.filter { it.startsWith(PREFIX) && it !in keep }
    }
}
