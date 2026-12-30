package io.github.paindespik.ourascan

import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Test

class RuleCardsTest {
    @After fun reset() { L10n.lang = Lang.EN }

    // карточка свёрнута: номер, «если», «то» — пробелы по краям обрезаны
    @Test fun cardLinesWithBothHalves() {
        L10n.lang = Lang.RU
        assertEquals(
            listOf("1.", "Если: вечером после 21:00 хочется сладкого", "То: чай с мятой и 10 минут подождать"),
            RuleCards.lines(1, " вечером после 21:00 хочется сладкого ", " чай с мятой и 10 минут подождать ")
        )
    }

    // пустое «если» — правило действует всегда, вместо двух строк одна
    @Test fun blankIfShowsAlways() {
        L10n.lang = Lang.RU
        assertEquals(listOf("2.", "Всегда: прогулка 20 минут"), RuleCards.lines(2, "   ", " прогулка 20 минут "))
    }

    @Test fun englishPrefixes() {
        L10n.lang = Lang.EN
        assertEquals(listOf("3.", "If: sweet", "Then: tea"), RuleCards.lines(3, "sweet", "tea"))
        assertEquals(listOf("4.", "Always: walk"), RuleCards.lines(4, "", "walk"))
    }

    private fun rules(json: String) = (MiniJson.parse(json) as List<*>).map { it as Map<*, *> }

    // выключенное правило остаётся в списке и уходит на сервер с active: false
    @Test fun disabledRuleGoesWithActiveFalse() {
        assertEquals(
            listOf(mapOf("if" to "хочется сладкого", "then" to "чай", "active" to false)),
            rules(RuleCards.toJson(listOf(RuleCards.RuleRow("хочется сладкого", "чай", active = false))))
        )
    }

    // пустое «то» и удалённое правило не уходят; пустое «если» — уходит (правило «всегда»)
    @Test fun emptyThenAndDeletedAreSkipped() {
        assertEquals(
            listOf(mapOf("if" to "", "then" to "всегда", "active" to true)),
            rules(
                RuleCards.toJson(
                    listOf(
                        RuleCards.RuleRow("если", "  ", active = true),
                        RuleCards.RuleRow("удалённое", "то", active = true, deleted = true),
                        RuleCards.RuleRow("", " всегда ", active = true),
                    )
                )
            )
        )
    }

    @Test fun noRulesIsEmptyArray() {
        assertEquals(emptyList<Any>(), rules(RuleCards.toJson(emptyList())))
    }

    // кавычки и переводы строк в тексте правила не ломают JSON
    @Test fun quotesAndNewlinesAreEscaped() {
        val m = rules(RuleCards.toJson(listOf(RuleCards.RuleRow("a \"b\"", "c\n\t\\d", active = true))))[0]
        assertEquals("a \"b\"", m["if"])
        assertEquals("c\n\t\\d", m["then"])
    }
}
