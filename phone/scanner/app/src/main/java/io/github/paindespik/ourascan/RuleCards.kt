package io.github.paindespik.ourascan

/**
 * Правило питания в настройках: свёрнутая карточка (номер, «если», «то») и тело `rules`
 * для `/ingest/food/settings` (0.13.0). Рисует ServerSettingsActivity, тесты — RuleCardsTest.
 */
object RuleCards {
    data class RuleRow(
        val ifText: String,
        val thenText: String,
        val active: Boolean,
        val deleted: Boolean = false,
    )

    /** Строки свёрнутой карточки: номер, «Если: …», «То: …»; пустое «если» — одна строка «Всегда: …». */
    fun lines(n: Int, ifText: String, thenText: String): List<String> {
        val a = ifText.trim()
        val b = thenText.trim()
        val head = "$n."
        if (a.isEmpty()) {
            return listOf(head, L10n.t("srv.food_rule_always") + " " + b)
        }
        return listOf(head, L10n.t("srv.food_rule_if") + " " + a, L10n.t("srv.food_rule_then") + " " + b)
    }

    /** Правила, которые уходят на сервер: без удалённых и без пустого «то». */
    fun kept(rows: List<RuleRow>): List<RuleRow> =
        rows.filter { !it.deleted && it.thenText.trim().isNotEmpty() }
            .map { RuleRow(it.ifText.trim(), it.thenText.trim(), it.active) }

    /** Тело `rules` (JSON-массив): пустое «то» и удалённые пропускаются, `active` сохраняется. */
    fun toJson(rows: List<RuleRow>): String =
        kept(rows).joinToString(",", "[", "]") {
            "{\"if\":${quote(it.ifText)},\"then\":${quote(it.thenText)},\"active\":${it.active}}"
        }

    private fun quote(s: String): String {
        val b = StringBuilder(s.length + 2).append('"')
        for (c in s) {
            when {
                c == '"' -> b.append("\\\"")
                c == '\\' -> b.append("\\\\")
                c == '\n' -> b.append("\\n")
                c == '\r' -> b.append("\\r")
                c == '\t' -> b.append("\\t")
                c < ' ' -> b.append(String.format("\\u%04x", c.code))
                else -> b.append(c)
            }
        }
        return b.append('"').toString()
    }
}
