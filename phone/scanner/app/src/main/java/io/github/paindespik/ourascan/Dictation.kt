package io.github.paindespik.ourascan

/** Диктовка комментария дневника: PCM 16 кГц → POST /ingest/dictate → текст в поле. */
object Dictation {
    const val RATE = 16000
    /** 2 минуты PCM s16le моно — как MAX_BYTES на сервере (ru/dictate.py). */
    const val MAX_BYTES = RATE * 2 * 120

    /** Дописывает распознанное к тексту поля через пробел; не длиннее max (лимит поля). */
    fun append(cur: String, add: String, max: Int = 500): String {
        val a = add.trim()
        if (a.isEmpty()) return cur
        val sep = if (cur.isEmpty() || cur.last().isWhitespace()) "" else " "
        return (cur + sep + a).take(max)
    }

    /** Ответ сервера {"text": "..."} → текст; null — ответа нет или он не тот. */
    fun parse(body: String?): String? = try {
        ((body?.let { MiniJson.parse(it) } as? Map<*, *>)?.get("text")) as? String
    } catch (e: Exception) { null }
}
