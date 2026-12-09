package io.github.paindespik.ourascan

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class TalkProtoTest {
    @Test
    fun parsesAllStates() {
        for (s in listOf("listening", "queued", "thinking", "speaking", "closed")) {
            assertEquals(ServerEvent(s, null, null), TalkProto.parse("""{"state":"$s"}"""))
        }
    }

    @Test
    fun parsesReasonAndWarn() {
        assertEquals(ServerEvent("closed", "offline", null), TalkProto.parse("""{"state": "closed", "reason": "offline"}"""))
        assertEquals(ServerEvent("listening", null, "stt"), TalkProto.parse("""{"state":"listening","warn":"stt"}"""))
        assertEquals(ServerEvent("listening", null, "busy"), TalkProto.parse("""{"warn":"busy","state":"listening"}"""))
    }

    @Test
    fun ignoresUnknownAndGarbage() {
        assertNull(TalkProto.parse("""{"state":"dancing"}"""))
        assertNull(TalkProto.parse("""{"code":0}"""))
        assertNull(TalkProto.parse("не json"))
        assertNull(TalkProto.parse(""))
    }

    @Test
    fun controlMessages() {
        assertEquals("""{"stop":true}""", TalkProto.STOP)
        assertEquals("""{"close":true}""", TalkProto.CLOSE)
    }

    @Test
    fun wsUrlFromServer() {
        assertEquals("wss://ring.example.org/oura/ingest/talk", TalkProto.wsUrl("https://ring.example.org/oura"))
        assertEquals("ws://10.0.2.2:8000/ingest/talk", TalkProto.wsUrl("http://10.0.2.2:8000/"))
    }
}
