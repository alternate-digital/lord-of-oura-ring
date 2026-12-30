package io.github.paindespik.ourascan

import android.content.SharedPreferences

/**
 * Очередь неотправленного питания: prefs «oura», ключ [KEY] — JSON-массив [{path, body}],
 * body — текст тела запроса. Без сети отметки и вес копятся здесь, OuraWorker досылает.
 * Старые записи обрезаются: очередь на 50 записей — это уже недели без связи.
 */
object FoodQueue {
    const val KEY = "food_pending"
    const val MAX = 50

    data class Item(val path: String, val body: String)

    fun add(list: List<Item>, item: Item): List<Item> = (list + item).takeLast(MAX)

    fun drop(list: List<Item>, n: Int): List<Item> = list.drop(n.coerceAtLeast(0))

    /**
     * Ответ сервера на досылку закрывает запись: 2xx — принято; 400/404/409/422 — сервер её
     * не примет никогда (вес вне диапазона, отметка уже удалена), держать её — встанет вся очередь.
     * null (нет сети), 401/403/408/429 и 5xx — повторить позже.
     */
    fun settled(code: Int?): Boolean = code != null &&
        (code in 200..299 || code == 400 || code == 404 || code == 409 || code == 422)

    fun encode(list: List<Item>): String =
        list.joinToString(",", "[", "]") { "{\"path\":${q(it.path)},\"body\":${q(it.body)}}" }

    fun decode(json: String?): List<Item> {
        val arr = runCatching { MiniJson.parse(json ?: return emptyList()) }.getOrNull() as? List<*>
            ?: return emptyList()
        return arr.mapNotNull { v ->
            val m = v as? Map<*, *> ?: return@mapNotNull null
            val path = m["path"] as? String ?: return@mapNotNull null
            val body = m["body"] as? String ?: return@mapNotNull null
            Item(path, body)
        }
    }

    fun load(prefs: SharedPreferences): List<Item> = decode(prefs.getString(KEY, null))

    fun save(prefs: SharedPreferences, list: List<Item>) {
        if (list.isEmpty()) prefs.edit().remove(KEY).apply()
        else prefs.edit().putString(KEY, encode(list)).apply()
    }

    private fun q(s: String): String {
        val b = StringBuilder("\"")
        for (c in s) when {
            c == '"' -> b.append("\\\"")
            c == '\\' -> b.append("\\\\")
            c == '\n' -> b.append("\\n")
            c == '\r' -> b.append("\\r")
            c == '\t' -> b.append("\\t")
            c < ' ' -> b.append(String.format("\\u%04x", c.code))
            else -> b.append(c)
        }
        return b.append('"').toString()
    }
}
