package io.github.paindespik.ourascan

/**
 * Шагомер телефона (TYPE_STEP_COUNTER): счётчик шагов с загрузки телефона. Между двумя замерами —
 * интервал (start_unix, end_unix, steps) для сервера; сервер раскладывает шаги по минутам кольца
 * и предпочитает их оценке по MET. Чистая логика без Android (тестируется на JVM).
 */
data class StepSample(val atMs: Long, val count: Long)

const val STEP_INTERVAL_MAX_S = 12 * 3600L
const val STEP_QUEUE_MAX = 5000

/** null — нет прежнего замера, время не выросло или разрыв длиннее 12 ч (сервер такой не примет). */
fun stepInterval(prev: StepSample?, cur: StepSample): Triple<Long, Long, Long>? {
    if (prev == null || cur.atMs <= prev.atMs) return null
    val start = prev.atMs / 1000
    val end = cur.atMs / 1000
    if (end <= start || end - start > STEP_INTERVAL_MAX_S) return null
    // счётчик меньше прежнего — телефон перезагружался, отсчёт с нуля
    val steps = if (cur.count >= prev.count) cur.count - prev.count else cur.count
    return Triple(start, end, steps)
}

/** Очередь неотправленных интервалов в prefs: "start,end,steps;…". */
fun encodeStepQueue(q: List<Triple<Long, Long, Long>>): String =
    q.joinToString(";") { "${it.first},${it.second},${it.third}" }

fun decodeStepQueue(s: String?): List<Triple<Long, Long, Long>> =
    s.orEmpty().split(';').mapNotNull { part ->
        val p = part.split(',').map { it.trim().toLongOrNull() }
        if (p.size == 3 && p.all { it != null }) Triple(p[0]!!, p[1]!!, p[2]!!) else null
    }

/** Не больше STEP_QUEUE_MAX: при долгом отсутствии сервера старые интервалы выбрасываются. */
fun capStepQueue(q: List<Triple<Long, Long, Long>>): List<Triple<Long, Long, Long>> = q.takeLast(STEP_QUEUE_MAX)

/** Очередь после ответа сервера: убрать отправленные интервалы, добавленные за время запроса — оставить. */
fun dropSent(queue: List<Triple<Long, Long, Long>>, sent: List<Triple<Long, Long, Long>>): List<Triple<Long, Long, Long>> {
    val s = sent.toSet()
    return queue.filterNot { it in s }
}
