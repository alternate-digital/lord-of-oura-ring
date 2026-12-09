package io.github.paindespik.ourascan

sealed class TalkEvent {
    data class Server(val ev: ServerEvent) : TalkEvent()
    object StopTapped : TalkEvent()
    object ScreenStopped : TalkEvent()
    object LinkLost : TalkEvent()
}

/** Состояние экрана разговора; reduce — чистая функция, Activity только исполняет flush. */
sealed class TalkState {
    data class Listening(val warn: String? = null) : TalkState()
    object Queued : TalkState()
    object Thinking : TalkState()
    object Speaking : TalkState()
    object NoLink : TalkState()
    data class Closed(val reason: String) : TalkState()

    /** flush — сбросить недоигранный звук ответа. */
    data class Step(val state: TalkState, val flush: Boolean = false)

    companion object {
        const val GUARD_MS = 300L
        private val RETRY = longArrayOf(1000, 2000, 5000)

        fun reduce(s: TalkState, e: TalkEvent): Step = when {
            e is TalkEvent.ScreenStopped -> Step(Closed("screen"), flush = true)
            s is Closed -> Step(s)
            e is TalkEvent.LinkLost -> Step(NoLink, flush = true)
            e is TalkEvent.StopTapped ->
                if (s is Speaking) Step(Listening(), flush = true) else Step(s)
            e is TalkEvent.Server -> Step(fromServer(e.ev), flush = e.ev.state == "closed")
            else -> Step(s)
        }

        private fun fromServer(ev: ServerEvent): TalkState = when (ev.state) {
            "queued" -> Queued
            "thinking" -> Thinking
            "speaking" -> Speaking
            "closed" -> Closed(ev.reason ?: "")
            else -> Listening(ev.warn)
        }

        /** Микрофон шлёт кадры только когда ассистент не говорит и после конца звука прошло ≥ 300 мс. */
        fun micOpen(s: TalkState, msSinceDrain: Long): Boolean =
            (s is Listening || s === Queued || s === Thinking) && msSinceDrain >= GUARD_MS

        /** Пауза перед попыткой переподключения n (с нуля); null — попытки кончились. */
        fun retryDelay(n: Int): Long? = RETRY.getOrNull(n)

        fun label(s: TalkState): String = when (s) {
            is Listening -> when (s.warn) {
                "stt" -> L10n.t("tk.stt")
                "busy" -> L10n.t("tk.busy")
                else -> L10n.t("tk.listening")
            }
            Queued -> L10n.t("tk.queued")
            Thinking -> L10n.t("tk.thinking")
            Speaking -> L10n.t("tk.speaking")
            NoLink -> L10n.t("tk.nolink")
            is Closed -> when (s.reason) {
                "offline" -> L10n.t("tk.offline")
                "replaced" -> L10n.t("tk.replaced")
                "silence" -> L10n.t("tk.silence")
                "auth" -> L10n.t("tk.auth")
                else -> L10n.t("tk.ended")
            }
        }
    }
}
