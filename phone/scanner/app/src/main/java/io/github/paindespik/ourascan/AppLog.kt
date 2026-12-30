package io.github.paindespik.ourascan

import android.content.Context
import android.util.Log
import java.io.File
import java.io.PrintWriter
import java.io.StringWriter
import java.time.Instant
import java.time.LocalDateTime
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.util.concurrent.Executors
import java.util.concurrent.atomic.AtomicBoolean

/**
 * Журнал приложения в `filesDir/applog.txt` и отправка его на сервер по кнопке
 * «Отправить журнал» (0.13.0). Строки — те же, что идут в logcat; падения сохраняются
 * обработчиком необработанных исключений. Токен и пароли вырезаются перед записью.
 */
object AppLog {
    private const val NAME = "applog.txt"
    const val MAX_BYTES = 1_048_576

    private val MSK: ZoneId = ZoneId.of("Europe/Moscow")
    private val STAMP = Regex("^(\\d{2})\\.(\\d{2}) (\\d{2}):(\\d{2}):(\\d{2})\\.(\\d{3})")
    private val SECRET = Regex(
        "(x-oura-token:\\s*|token=\\s*|bearer\\s+)[^\\s,;&\"']*",
        RegexOption.IGNORE_CASE
    )
    private val LONG_RUN = Regex("[A-Za-z0-9+/_=-]{24,}")

    @Volatile private var file: File? = null
    private val crashHandler = AtomicBoolean(false)
    private val writer = Executors.newSingleThreadExecutor { r ->
        Thread(r, "applog").apply { isDaemon = true }
    }

    /** Запоминает файл журнала и ставит обработчик падений (один раз, из Application). */
    fun init(ctx: Context) {
        file = File(ctx.applicationContext.filesDir, NAME)
        installCrashHandler()
    }

    /**
     * Маскирование перед записью: значения после `X-Oura-Token:`, `token=` и `Bearer `,
     * а также любые строки из 24+ символов base64/hex — `***`.
     */
    fun redact(s: String): String =
        LONG_RUN.replace(SECRET.replace(s) { it.groupValues[1] + "***" }, "***")

    /** Строка журнала: `ДД.ММ ЧЧ:ММ:СС.ммм L TAG текст` по Москве, переводы строк — `⏎`. */
    fun line(tsMs: Long, level: Char, tag: String, msg: String): String {
        val at = DateTimeFormatter.ofPattern("dd.MM HH:mm:ss.SSS").format(Instant.ofEpochMilli(tsMs).atZone(MSK))
        return "$at $level $tag " + redact(msg).replace("\r\n", "⏎").replace('\n', '⏎').replace('\r', '⏎')
    }

    /** Переполнение: если суммарно больше [maxBytes], остаются последние строки суммой ≤ max/2. */
    fun trim(lines: List<String>, maxBytes: Int): List<String> {
        if (lines.sumOf { it.toByteArray().size } <= maxBytes) return lines
        val half = maxBytes / 2
        var sum = 0
        var from = lines.size
        while (from > 0) {
            val size = lines[from - 1].toByteArray().size
            if (sum + size > half) break
            sum += size
            from--
        }
        return lines.subList(from, lines.size)
    }

    /**
     * Строки моложе [days] суток. Год в строке не пишется — берём текущий; строка, которая
     * окажется в будущем, — с прошлого года.
     */
    fun recent(lines: List<String>, nowMs: Long, days: Int = 7): List<String> {
        val limit = nowMs - days * 86_400_000L
        return lines.filter { l ->
            val ts = stamp(l, nowMs) ?: return@filter true
            ts >= limit
        }
    }

    /** Шапка отправляемого журнала: версия, Android, модель, разрешения Health Connect, время МСК. */
    fun header(version: String, sdk: Int, model: String, hcPerms: List<String>, nowMs: Long): String {
        val perms = hcPerms.map { it.substringAfterLast('.') }.sorted().joinToString(",").ifEmpty { "-" }
        val at = DateTimeFormatter.ofPattern("dd.MM.yyyy HH:mm")
            .format(Instant.ofEpochMilli(nowMs).atZone(MSK))
        return "=== oura $version · Android $sdk · $model · HC $perms · $at MSK"
    }

    /** Что отправляет кнопка: шапка и строки за 7 дней; null — журнал пуст. */
    fun body(ctx: Context, hcPerms: List<String>, nowMs: Long): String? {
        val f = File(ctx.applicationContext.filesDir, NAME)
        val lines = runCatching { if (f.exists()) f.readLines() else emptyList() }.getOrDefault(emptyList())
        val kept = recent(lines, nowMs)
        if (kept.isEmpty()) return null
        return header(BuildConfig.VERSION_NAME, android.os.Build.VERSION.SDK_INT, android.os.Build.MODEL, hcPerms, nowMs) +
            "\n" + kept.joinToString("\n") + "\n"
    }

    fun i(tag: String, msg: String) {
        Log.i(tag, msg)
        append('I', tag, msg)
    }

    fun w(tag: String, msg: String) {
        Log.w(tag, msg)
        append('W', tag, msg)
    }

    fun e(tag: String, msg: String) {
        Log.e(tag, msg)
        append('E', tag, msg)
    }

    private fun append(level: Char, tag: String, msg: String) {
        val f = file ?: return
        val text = line(System.currentTimeMillis(), level, tag, msg)
        runCatching { writer.execute { write(f, text) } }
    }

    private fun write(f: File, text: String) {
        runCatching {
            f.appendText(text + "\n")
            if (f.length() > MAX_BYTES) {
                val kept = trim(f.readLines(), MAX_BYTES)
                f.writeText(if (kept.isEmpty()) "" else kept.joinToString("\n") + "\n")
            }
        }
    }

    /** Обработчик падений: стек пишется сразу (executor может не успеть), затем — прежний обработчик. */
    private fun installCrashHandler() {
        if (!crashHandler.compareAndSet(false, true)) return
        val prev = Thread.getDefaultUncaughtExceptionHandler()
        Thread.setDefaultUncaughtExceptionHandler { t, e ->
            val f = file
            if (f != null) runCatching {
                val sw = StringWriter()
                e.printStackTrace(PrintWriter(sw))
                f.appendText(line(System.currentTimeMillis(), 'E', "CRASH", sw.toString()) + "\n")
            }
            prev?.uncaughtException(t, e)
        }
    }

    private fun stamp(line: String, nowMs: Long): Long? = runCatching {
        val m = STAMP.find(line) ?: return null
        val (d, mo, h, mi, s, msPart) = m.destructured
        fun at(year: Int) = LocalDateTime.of(
            year, mo.toInt(), d.toInt(), h.toInt(), mi.toInt(), s.toInt(), msPart.toInt() * 1_000_000
        ).atZone(MSK).toInstant().toEpochMilli()
        val year = Instant.ofEpochMilli(nowMs).atZone(MSK).year
        val ts = at(year)
        if (ts > nowMs) at(year - 1) else ts
    }.getOrNull()
}
