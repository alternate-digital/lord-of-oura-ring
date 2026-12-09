package io.github.paindespik.ourascan

/** Кадр состояния от oura-talkd (через /ingest/talk): {"state", "reason"?, "warn"?}. */
data class ServerEvent(val state: String, val reason: String?, val warn: String?)

/** «Восьмёрка»: текстовые кадры WS /ingest/talk. org.json в модульных тестах — заглушка, поэтому regex. */
object TalkProto {
    const val STOP = """{"stop":true}"""
    const val CLOSE = """{"close":true}"""
    private val STATES = setOf("listening", "queued", "thinking", "speaking", "closed")

    private fun field(text: String, name: String): String? =
        Regex("\"$name\"\\s*:\\s*\"([a-z_]+)\"").find(text)?.groupValues?.get(1)

    /** Известное состояние → событие; неизвестное или не JSON — null (игнор). */
    fun parse(text: String): ServerEvent? {
        val st = field(text, "state")?.takeIf { it in STATES } ?: return null
        return ServerEvent(st, field(text, "reason"), field(text, "warn"))
    }

    /** https://host/oura → wss://host/oura/ingest/talk. */
    fun wsUrl(server: String): String =
        server.trimEnd('/').replaceFirst(Regex("^http"), "ws") + "/ingest/talk"
}
