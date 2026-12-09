package io.github.paindespik.ourascan

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class TalkStateTest {
    @org.junit.Before fun ruLang() { L10n.lang = Lang.RU }
    @org.junit.After fun resetLang() { L10n.lang = Lang.EN }

    private fun srv(s: String, reason: String? = null, warn: String? = null) =
        TalkEvent.Server(ServerEvent(s, reason, warn))

    @Test
    fun serverStatesMapToPhases() {
        assertEquals(TalkState.Queued, TalkState.reduce(TalkState.Listening(), srv("queued")).state)
        assertEquals(TalkState.Thinking, TalkState.reduce(TalkState.Queued, srv("thinking")).state)
        assertEquals(TalkState.Speaking, TalkState.reduce(TalkState.Thinking, srv("speaking")).state)
        assertEquals(TalkState.Listening(), TalkState.reduce(TalkState.Speaking, srv("listening")).state)
        assertEquals(TalkState.Listening("stt"), TalkState.reduce(TalkState.Listening(), srv("listening", warn = "stt")).state)
        assertEquals(TalkState.Closed("offline"), TalkState.reduce(TalkState.Listening(), srv("closed", "offline")).state)
        assertEquals(TalkState.Closed(""), TalkState.reduce(TalkState.Thinking, srv("closed")).state)
    }

    @Test
    fun closedIsFinal() {
        val c = TalkState.Closed("silence")
        assertEquals(c, TalkState.reduce(c, srv("listening")).state)
        assertEquals(c, TalkState.reduce(c, TalkEvent.LinkLost).state)
        assertEquals(c, TalkState.reduce(c, TalkEvent.StopTapped).state)
    }

    @Test
    fun micClosedWhileSpeakingAndGuard() {
        assertFalse(TalkState.micOpen(TalkState.Speaking, 10_000))
        assertFalse(TalkState.micOpen(TalkState.Listening(), 299))
        assertTrue(TalkState.micOpen(TalkState.Listening(), 300))
        assertTrue(TalkState.micOpen(TalkState.Queued, 300))
        assertTrue(TalkState.micOpen(TalkState.Thinking, 5_000))
        assertFalse(TalkState.micOpen(TalkState.Closed("user"), 10_000))
        assertFalse(TalkState.micOpen(TalkState.NoLink, 10_000))
    }

    @Test
    fun stopInSpeakingFlushesAudio() {
        val step = TalkState.reduce(TalkState.Speaking, TalkEvent.StopTapped)
        assertEquals(TalkState.Listening(), step.state)
        assertTrue(step.flush)
        val idle = TalkState.reduce(TalkState.Thinking, TalkEvent.StopTapped)
        assertEquals(TalkState.Thinking, idle.state)
        assertFalse(idle.flush)
    }

    @Test
    fun screenStopClosesFromAnyState() {
        for (s in listOf(TalkState.Listening(), TalkState.Queued, TalkState.Thinking, TalkState.Speaking,
            TalkState.NoLink, TalkState.Closed("silence"))) {
            val step = TalkState.reduce(s, TalkEvent.ScreenStopped)
            assertEquals(TalkState.Closed("screen"), step.state)
            assertTrue(step.flush)
        }
    }

    @Test
    fun linkLostShowsNoLinkAndFlushes() {
        val step = TalkState.reduce(TalkState.Speaking, TalkEvent.LinkLost)
        assertEquals(TalkState.NoLink, step.state)
        assertTrue(step.flush)
        assertEquals(TalkState.Listening(), TalkState.reduce(TalkState.NoLink, srv("listening")).state)
    }

    @Test
    fun retryDelays() {
        assertEquals(1000L, TalkState.retryDelay(0))
        assertEquals(2000L, TalkState.retryDelay(1))
        assertEquals(5000L, TalkState.retryDelay(2))
        assertNull(TalkState.retryDelay(3))
    }

    @Test
    fun labels() {
        assertEquals("Слушаю", TalkState.label(TalkState.Listening()))
        assertEquals("Не разобрать, повтори", TalkState.label(TalkState.Listening("stt")))
        assertEquals("Ассистент занят, скажи ещё раз позже", TalkState.label(TalkState.Listening("busy")))
        assertEquals("Жду своей очереди", TalkState.label(TalkState.Queued))
        assertEquals("Думаю", TalkState.label(TalkState.Thinking))
        assertEquals("Говорю", TalkState.label(TalkState.Speaking))
        assertEquals("Нет связи", TalkState.label(TalkState.NoLink))
        assertEquals("Ассистент сейчас не на связи", TalkState.label(TalkState.Closed("offline")))
        assertEquals("Разговор открыт на другом устройстве", TalkState.label(TalkState.Closed("replaced")))
        assertEquals("Разговор закрыт: долго тихо", TalkState.label(TalkState.Closed("silence")))
        assertEquals("Нет доступа: проверь токен сборки", TalkState.label(TalkState.Closed("auth")))
        assertEquals("Разговор закончен", TalkState.label(TalkState.Closed("user")))
        assertEquals("Разговор закончен", TalkState.label(TalkState.Closed("")))
    }
}
