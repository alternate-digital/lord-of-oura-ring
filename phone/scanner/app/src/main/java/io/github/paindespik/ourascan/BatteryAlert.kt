package io.github.paindespik.ourascan

/**
 * Уведомление о низком заряде кольца: один раз при падении до 20 % и ниже,
 * снова «взводится» только после заряда выше 50 % (без дребезга около порога).
 */
object BatteryAlert {
    const val LOW_PCT = 20
    const val REARM_PCT = 50

    /** @return (уведомить сейчас, новое значение armed) */
    fun decide(pct: Int, armed: Boolean): Pair<Boolean, Boolean> = when {
        pct > REARM_PCT -> Pair(false, true)
        armed && pct <= LOW_PCT -> Pair(true, false)
        else -> Pair(false, armed)
    }
}

private val BATTERY_RE = Regex("\"battery\"\\s*:\\s*(-?\\d+)")

/** Заряд кольца из JSON состояния ядра (Core.status()); 0 — ядро заряд не получило → null. */
fun batteryFromStatus(json: String): Int? =
    BATTERY_RE.find(json)?.groupValues?.get(1)?.toIntOrNull()?.takeIf { it in 1..100 }
