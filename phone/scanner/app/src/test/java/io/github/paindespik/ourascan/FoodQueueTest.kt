package io.github.paindespik.ourascan

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class FoodQueueTest {
    private fun item(n: Int) = FoodQueue.Item("/ingest/food/mark", """{"n":$n}""")

    @Test fun keepsOrder() {
        var q = emptyList<FoodQueue.Item>()
        for (n in 1..3) q = FoodQueue.add(q, item(n))
        assertEquals(listOf("""{"n":1}""", """{"n":2}""", """{"n":3}"""), q.map { it.body })
        assertEquals("/ingest/food/mark", q[0].path)
    }

    @Test fun dropFirstTwo() {
        val q = listOf(item(1), item(2), item(3))
        assertEquals(listOf(item(3)), FoodQueue.drop(q, 2))
        assertTrue(FoodQueue.drop(q, 0) == q)
        assertTrue(FoodQueue.drop(q, 5).isEmpty())
    }

    @Test fun capDropsOldest() {
        var q = emptyList<FoodQueue.Item>()
        for (n in 1..60) q = FoodQueue.add(q, item(n))
        assertEquals(FoodQueue.MAX, q.size)
        assertEquals("""{"n":11}""", q.first().body)
        assertEquals("""{"n":60}""", q.last().body)
    }

    @Test fun encodeDecodeRoundTrip() {
        val q = listOf(item(1), FoodQueue.Item("/ingest/body", """{"day":"2026-12-10","value":78.5}"""))
        assertEquals(q, FoodQueue.decode(FoodQueue.encode(q)))
    }

    @Test fun decodeBrokenGivesEmpty() {
        assertTrue(FoodQueue.decode(null).isEmpty())
        assertTrue(FoodQueue.decode("<html>").isEmpty())
        assertTrue(FoodQueue.decode("""[1, {"path": 5}, {"path": "/x"}]""").isEmpty())
    }

    // постоянный отказ сервера (422 вне диапазона, 409, 404) — запись убрать, иначе очередь встанет навсегда
    @Test fun settledDropsPermanentRejects() {
        for (c in listOf(200, 201, 400, 404, 409, 422)) assertTrue("code $c", FoodQueue.settled(c))
    }

    @Test fun settledKeepsRetryable() {
        for (c in listOf(null, 401, 403, 408, 429, 500, 502, 503))
            assertTrue("code $c", !FoodQueue.settled(c))
    }
}
