package io.github.paindespik.ourascan

import kotlin.math.abs
import kotlin.math.floor
import kotlin.math.pow
import kotlin.math.sin

/**
 * Всплывающая надпись о синхронизации: поднимается из глубины лавы (RISE),
 * держится 5 с (HOLD) с лёгким покачиванием и тает (MELT) — буквы стекают вниз с разной
 * скоростью, вытягиваются и размываются. Время — секунды кадра GlassView; чистая логика без Android.
 */
class SyncToast(val text: String, val sub: String, val born: Float, seed: Int) {
    companion object {
        const val RISE = 0.7f
        const val HOLD = 5f
        const val MELT = 1.4f
    }

    private var meltAt = born + RISE + HOLD
    private val speeds = FloatArray(maxOf(text.length, sub.length, 1)) { i ->
        val v = sin(i * 12.9898f + seed * 78.233f) * 43758.547f
        0.6f + (v - floor(v))   // 0.6..1.6 — буквы стекают неравномерно
    }

    /** Новая надпись вытесняет старую: та начинает таять сейчас (не позже уже назначенного). */
    fun replace(now: Float) { if (now < meltAt) meltAt = now }

    private fun rise(t: Float): Float = ((t - born) / RISE).coerceIn(0f, 1f)

    /** 0..1 — доля таяния. */
    fun melt(t: Float): Float = ((t - meltAt) / MELT).coerceIn(0f, 1f)

    fun dead(t: Float): Boolean = t >= meltAt + MELT

    fun alpha(t: Float): Float {
        val r = rise(t)
        val m = melt(t)
        return (r * r * (3 - 2 * r)) * (1f - m * m * (3 - 2 * m))
    }

    /** Остаток подъёма в долях пути всплытия: из глубины (1.25) к поверхности (0) с лёгким перелётом. */
    fun lift(t: Float): Float {
        val r = rise(t)
        val e = 1f - (1f - r).pow(3)
        return 1.25f * (1f - e) - 0.08f * sin(r * Math.PI.toFloat()) * r
    }

    /** Покачивание на поверхности, в долях высоты буквы. */
    fun sway(t: Float): Float = 0.06f * sin((t - born) * 2.1f) * (1f - melt(t))

    private fun speed(i: Int): Float = speeds[abs(i) % speeds.size]

    /** Насколько буква i стекла вниз, в долях высоты строки. */
    fun drip(i: Int, t: Float): Float = melt(t).pow(1.5f) * speed(i)

    /** Вертикальное вытягивание буквы i. */
    fun stretch(i: Int, t: Float): Float = 1f + 0.75f * drip(i, t)

    /** Размытие 0..1: туман при всплытии и при таянии. */
    fun blur(t: Float): Float = maxOf(0.6f * (1f - rise(t)), melt(t))
}

/** Тексты статусов синхронизации и решение «шевеление лавы → синхронизация». */
object SyncStatus {
    fun start(): String = L10n.t("sync.start")
    const val STIR_PATH = 0.3f          // путь пальца в долях min(w, h)
    const val QUIET_MS = 60_000L        // минуту после результата шевеление лишь показывает его

    enum class Stir { NONE, START, SHOW }

    fun stir(path: Float, size: Float, syncing: Boolean, lastEnd: Long, now: Long): Stir = when {
        path < STIR_PATH * size -> Stir.NONE
        syncing -> Stir.SHOW
        lastEnd > 0 && now - lastEnd < QUIET_MS -> Stir.SHOW
        else -> Stir.START
    }

    /** code — статус OuraWorker; now, lastOk — «ЧЧ:ММ»; serverOk — сервер отдал свежую сводку. */
    fun text(code: String?, now: String, lastOk: String?, serverOk: Boolean): Pair<String, String> {
        val prev = lastOk?.let { L10n.t("sync.prev", it) } ?: ""
        return when (code) {
            "done" -> L10n.t("sync.done") to (L10n.t("sync.at", now) + if (serverOk) "" else L10n.t("sync.server_silent"))
            "no_server" -> L10n.t("sync.no_server") to L10n.t("sync.ring_synced", now)
            "bt_off" -> L10n.t("sync.bt_off") to prev
            "no_ring" -> L10n.t("sync.no_ring") to prev
            "no_key" -> L10n.t("sync.no_key") to prev
            "ring_error" -> L10n.t("sync.ring_error") to prev
            "later" -> L10n.t("sync.later") to prev
            "timeout" -> L10n.t("sync.timeout") to prev
            else -> L10n.t("sync.failed") to prev
        }
    }
}
