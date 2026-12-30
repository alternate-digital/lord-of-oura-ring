package io.github.paindespik.ourascan

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** Лента событий приложения: разбор JSON и каналы уведомлений (GET /ingest/alerts). */
class AppAlertTest {
    private val feed = """
    {"alerts": [
      {"id": 11, "kind": "night", "title": "Утренний разбор готов", "text": "оценка сна 74, готовность 80",
       "created": 1796700000},
      {"id": 12, "kind": "act_goal", "title": "Цель недели", "text": "Цель недели выполнена: 612 баллов. Молодец!",
       "created": 1796700300},
      {"id": 13, "kind": "walk", "title": "Пора прогуляться", "text": "два часа без движения",
       "created": 1796703600}
    ], "last": 13}
    """

    @Test fun parsesAlerts() {
        val (items, last) = AppAlert.parse(feed)!!
        assertEquals(3, items.size)
        assertEquals(11L, items[0].id)
        assertEquals("night", items[0].kind)
        assertEquals("Утренний разбор готов", items[0].title)
        assertEquals("оценка сна 74, готовность 80", items[0].text)
        assertEquals(1796700000L, items[0].created)
        assertEquals("walk", items[2].kind)
        assertEquals(13L, last)
    }

    @Test fun unknownKindIgnored() {
        val json = """
        {"alerts": [
          {"id": 20, "kind": "stress", "title": "Стресс", "text": "пульс 96 при норме 61", "created": 1796700000},
          {"id": 21, "kind": "solar_flare", "title": "?", "text": "?", "created": 1796700300}
        ], "last": 21}
        """
        val (items, last) = AppAlert.parse(json)!!
        assertEquals(1, items.size)
        assertEquals("stress", items[0].kind)
        assertEquals(21L, last)
    }

    @Test fun lastIdAdvances() {
        val json = """{"alerts": [{"id": 12, "kind": "break", "title": "Перерыв", "text": "нидра 20 мин",
                      "created": 1796700000}], "last": 9}"""
        assertEquals(12L, AppAlert.parse(json)!!.second)
    }

    @Test fun badJsonGivesNull() {
        assertNull(AppAlert.parse("{"))
        assertNull(AppAlert.parse("""{"alerts": []}"""))
        assertNull(AppAlert.parse("""{"last": 3}"""))
    }

    @Test fun channelForKinds() {
        assertEquals("alerts_day", AppAlert.channelFor("night"))
        assertEquals("alerts_day", AppAlert.channelFor("steps"))
        assertEquals("alerts_stress", AppAlert.channelFor("stress"))
        assertEquals("alerts_stress", AppAlert.channelFor("break"))
        assertEquals("alerts_activity", AppAlert.channelFor("act_goal"))
        assertEquals("alerts_activity", AppAlert.channelFor("act_behind"))
        assertEquals("alerts_activity", AppAlert.channelFor("walk"))
        assertNotEquals(AppAlert.channelFor("walk"), AppAlert.channelFor("stress"))
        assertTrue(AppAlert.NOTIF_IDS.values.all { it in 46..59 })
    }

    /** Подсказки про еду и серию — в канал «Питание», свои id 53…58. */
    @Test fun foodChannelsAndIds() {
        val food = listOf("food_guests", "food_risk", "food_party", "food_weight", "streak_wait", "streak_milestone")
        for (k in food) assertEquals("food", AppAlert.channelFor(k))
        assertEquals(53, AppAlert.NOTIF_IDS["food_guests"])
        assertEquals(58, AppAlert.NOTIF_IDS["streak_milestone"])
        assertEquals(food.map { AppAlert.NOTIF_IDS[it] }.distinct().size, food.size)
        assertEquals(14, AppAlert.NOTIF_IDS.size)
    }

    @Test fun parsesFoodAlert() {
        val json = """{"alerts": [{"id": 30, "kind": "food_party", "title": "Застолье",
                      "text": "План — 2, как идёт?", "created": 1796700000}], "last": 30}"""
        val (items, last) = AppAlert.parse(json)!!
        assertEquals(1, items.size)
        assertEquals("food_party", items[0].kind)
        assertEquals("План — 2, как идёт?", items[0].text)
        assertEquals(30L, last)
    }

    /** Вечерний дневник 19:04 приходит лентой: канал «Питание», id 59. */
    @Test fun diaryAskFromFeed() {
        val json = """{"alerts": [{"id": 40, "kind": "diary_ask", "title": "Вечерний дневник",
                      "text": "Как прошёл вечер? Пара ответов для сна", "created": 1796700000}], "last": 40}"""
        val (items, last) = AppAlert.parse(json)!!
        assertEquals(listOf("diary_ask"), items.map { it.kind })
        assertEquals(40L, last)
        assertEquals("food", AppAlert.channelFor("diary_ask"))
        assertEquals(59, AppAlert.NOTIF_IDS["diary_ask"])
    }

    /** Дневник уже заполнен на телефоне за тот же вечер — напоминание из ленты не показываем. */
    @Test fun diaryAskDroppedWhenDone() {
        val msk = java.time.ZoneId.of("Europe/Moscow")
        val at1904 = java.time.LocalDateTime.parse("2026-12-13T19:04").atZone(msk).toEpochSecond()
        val ask = AppAlertItem(40, "diary_ask", "", "", at1904)
        val night = AppAlertItem(41, "night", "", "", at1904)
        assertEquals(listOf(night), AppAlert.dropDone(listOf(ask, night), "2026-12-13", msk))
        assertEquals(listOf(ask, night), AppAlert.dropDone(listOf(ask, night), "2026-12-12", msk))
        assertEquals(listOf(ask, night), AppAlert.dropDone(listOf(ask, night), null, msk))
    }
}
