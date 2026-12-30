package io.github.paindespik.ourascan

import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.TimeZone
import kotlin.math.abs
import kotlin.math.roundToInt

/** Texts of the «Today» screen (language — [L10n]). Pure functions — проверяются unit-тестами; null in data — «—» or the line is skipped. */
object TodayText {
    fun hm(min: Int?): String {
        if (min == null) return "—"
        val h = min / 60
        val m = min % 60
        return when {
            h == 0 -> L10n.t("t.min", m)
            m == 0 -> L10n.t("t.h", h)
            else -> L10n.t("t.hmin", h, m)
        }
    }

    private fun hm(min: Double): String = hm(min.roundToInt())

    fun scores(sc: Scores): List<String> {
        val out = ArrayList<String>()
        when {
            sc.sleep != null -> out += L10n.t("t.sleep_score", sc.sleep) + (sc.sleepRating?.let { " ($it)" } ?: "")
            sc.sleepCalibration != null -> out += L10n.t("t.sleep_score_cal", sc.sleepCalibration)
        }
        when {
            sc.readiness != null -> {
                var s = L10n.t("t.readiness", sc.readiness) + (sc.readinessRating?.let { " ($it)" } ?: "")
                if (sc.provisional) s += L10n.t("t.provisional")
                if (sc.weak.isNotEmpty()) s += L10n.t("t.weak") + sc.weak.joinToString(", ")
                out += s
            }
            sc.readinessCalibration != null -> out += L10n.t("t.readiness_cal", sc.readinessCalibration)
        }
        return out
    }

    fun sleep(s: Sleep): List<String> {
        val out = ArrayList<String>()
        val first = listOfNotNull(
            s.bedtime?.let { L10n.t("t.bedtime", it) + (s.normBedtime?.let { n -> L10n.t("t.usually", n) } ?: "") },
            s.wakeTime?.let { L10n.t("t.wake", it) },
        ).joinToString(", ")
        if (first.isNotEmpty()) out += first.replaceFirstChar { it.uppercase() }
        if (s.totalMin != null) {
            var t = L10n.t("t.total", hm(s.totalMin))
            val norm = s.normTotalMin
            if (norm != null) {
                val d = s.totalMin - norm.roundToInt()      // разница с округлённой нормой — цифры на экране сходятся
                t += when {
                    abs(d) < 15 -> L10n.t("t.near_norm")
                    d < 0 -> L10n.t("t.below", hm(-d))
                    else -> L10n.t("t.above", hm(d))
                } + L10n.t("t.norm", hm(norm))
            }
            out += t
        }
        val eff = listOfNotNull(
            s.efficiency?.let { L10n.t("t.efficiency", it.roundToInt()) },
            s.awakenings?.let { L10n.t("t.awakenings", it) },
        ).joinToString(", ")
        if (eff.isNotEmpty()) out += eff.replaceFirstChar { it.uppercase() }
        if (s.wakes.isNotEmpty()) out += L10n.t("t.long_wakes") + s.wakes.joinToString(", ") { "${it.start}–${it.end}" }
        val st = listOfNotNull(
            s.deep?.let { L10n.t("t.deep", hm(it)) }, s.rem?.let { L10n.t("t.rem", hm(it)) },
            s.light?.let { L10n.t("t.light", hm(it)) }, s.awake?.let { L10n.t("t.awake", hm(it)) },
        ).joinToString(", ")
        if (st.isNotEmpty()) out += st.replaceFirstChar { it.uppercase() }
        return out
    }

    /** Пузырь «Сон»: строка на фазу — длительность и доля от времени сна; бодрствование без доли. */
    fun stageLines(s: Sleep): List<String> {
        val asleep = listOfNotNull(s.deep, s.rem, s.light).sum()
        fun share(m: Int) = if (asleep > 0) " · ${(m * 100.0 / asleep).roundToInt()} %" else ""
        return listOfNotNull(
            s.deep?.let { L10n.t("t.deep", hm(it)) + share(it) },
            s.rem?.let { L10n.t("t.rem", hm(it)) + share(it) },
            s.light?.let { L10n.t("t.light", hm(it)) + share(it) },
            s.awake?.let { L10n.t("t.awake", hm(it)) },
        )
    }

    fun vitals(v: Vitals): List<String> {
        fun n(x: Double?) = x?.let { L10n.t("t.norm", it.roundToInt()) } ?: ""
        return listOfNotNull(
            v.hrMin?.let { L10n.t("t.hr_min", it.roundToInt()) + n(v.normHrMin) },
            v.hrv?.let { L10n.t("t.hrv", it.roundToInt()) + n(v.normHrv) },
            v.tempDev?.let { L10n.t("t.temp", signed1(it)) },
        )
    }

    /** −0,1 / +0,4 / 0,0 — minus sign U+2212, decimal separator of the language (num.dec). */
    fun signed1(x: Double): String {
        val r = (x * 10).roundToInt()
        val body = "${abs(r) / 10}${L10n.t("num.dec")}${abs(r) % 10}"
        return when {
            r < 0 -> "−$body"
            r > 0 -> "+$body"
            else -> body
        }
    }

    fun plan(p: Plan): List<String> {
        val out = ArrayList<String>()
        if (p.steps.isNotEmpty()) out += L10n.t("t.plan") + p.steps.joinToString("; ")
        if (!p.reason.isNullOrBlank()) out += L10n.t("t.why", p.reason)
        return out
    }

    fun stress(st: Stress?): String {
        if (st == null) return L10n.t("t.stress_none")
        if (st.status != "ok") return L10n.t("t.stress_little")
        val parts = listOfNotNull(
            st.stressMin?.let { L10n.t("t.stress", hm(it)) }, st.recoveryMin?.let { L10n.t("t.recovery", hm(it)) },
            st.moveMin?.let { L10n.t("t.move", hm(it)) }, st.noneMin?.let { L10n.t("t.nodata", hm(it)) },
        )
        return if (parts.isEmpty()) L10n.t("t.stress_none") else parts.joinToString(", ").replaceFirstChar { it.uppercase() }
    }

    fun activity(a: Activity?): String {
        if (a == null) return L10n.t("t.steps_none")
        var s = L10n.t("t.steps", a.steps ?: "—") + ringK(a.stepsK)
        if (a.lowMin != null || a.mediumMin != null || a.highMin != null)
            s += L10n.t("t.activity", hm(a.lowMin), hm(a.mediumMin), hm(a.highMin))
        if (a.activeKcal != null) s += L10n.t("t.kcal", a.activeKcal)
        return s
    }

    /** «12 баллов сегодня · неделя 340 из 600»; null — сервер без баллов или недели (старый). */
    fun activityPoints(a: Activity?): String? {
        val w = a?.week ?: return null
        val pts = a.points ?: return null
        return L10n.t("t.act_points", pts, w.points, w.goal)
    }

    /** Название метки отрезка; неизвестный вид (сервер новее) — null. */
    fun actLabel(kind: String?): String? = when (kind) {
        "house" -> L10n.t("act.house")
        "walk" -> L10n.t("act.walk")
        "workout" -> L10n.t("act.workout")
        "other" -> L10n.t("act.other")
        else -> null
    }

    /** «17:33–18:46 · 73 мин · MET 4,5 · пульс 96 · дом»; без метки — «что это было?». */
    fun segment(s: ActSegment, tz: TimeZone = TimeZone.getDefault()): String {
        val parts = ArrayList<String>()
        parts += "${clock(s.start, tz)}–${clock(s.end, tz)}"
        parts += L10n.t("t.seg_min", s.min)
        s.met?.let { parts += L10n.t("t.seg_met", dec1(it)) }
        s.hr?.let { parts += L10n.t("t.seg_hr", it) }
        parts += actLabel(s.label) ?: L10n.t("t.seg_what")
        return parts.joinToString(" · ")
    }

    /** 4,5 / 12,0 — один знак после запятой языка, без знака. */
    private fun dec1(x: Double): String {
        val r = (x * 10).roundToInt()
        return "${abs(r) / 10}${L10n.t("num.dec")}${abs(r) % 10}"
    }

    /** « (кольцо ×1,6)» / « (ring ×1.6)» or "", если k нет или округлённое до 0,1 равно 1,0 (как oura_core.ring_k_label). */
    fun ringK(k: Double?): String {
        if (k == null || !k.isFinite()) return ""
        val t = Math.round(k * 10).toInt()
        return if (t == 10) "" else L10n.t("t.ring_k", "${t / 10}${L10n.t("num.dec")}${t % 10}")
    }

    fun battery(pct: Int?): String? = pct?.let { L10n.t("t.battery", it) + if (it < 30) L10n.t("t.charge") else "" }

    fun updated(atMs: Long, nowMs: Long, tz: TimeZone = TimeZone.getDefault()): String =
        stamp(atMs, nowMs, tz)?.let { L10n.t("t.updated", it) } ?: L10n.t("t.never_updated")

    /** Момент atMs: «ЧЧ:ММ» сегодня, «ДД.ММ ЧЧ:ММ» в другой день; atMs ≤ 0 — null. */
    fun stamp(atMs: Long, nowMs: Long, tz: TimeZone = TimeZone.getDefault()): String? {
        if (atMs <= 0) return null
        val day = SimpleDateFormat("yyyyMMdd", Locale.ROOT).apply { timeZone = tz }
        val same = day.format(Date(atMs)) == day.format(Date(nowMs))
        return SimpleDateFormat(if (same) "HH:mm" else "dd.MM HH:mm", Locale.ROOT).apply { timeZone = tz }.format(Date(atMs))
    }

    /** unix-секунды → ЧЧ:ММ. */
    fun clock(unix: Long, tz: TimeZone = TimeZone.getDefault()): String =
        SimpleDateFormat("HH:mm", Locale.ROOT).apply { timeZone = tz }.format(Date(unix * 1000))

    /** Подпись кнопки комментария: «Утро — разбор ночи, 1 мин 5 с»; длительность < 1 с не пишется. */
    fun voiceLabel(v: Voice): String {
        val name = when (v.kind) {
            "night" -> L10n.t("t.v_night")
            "steps" -> L10n.t("t.v_steps")
            "week" -> L10n.t("t.v_week")
            "food" -> L10n.t("t.v_food")
            else -> L10n.t("t.v_other")
        }
        val sec = v.durationS.roundToInt()
        if (sec < 1) return name
        val m = sec / 60
        val r = sec % 60
        val d = when {
            m == 0 -> L10n.t("t.sec", r)
            r == 0 -> L10n.t("t.min", m)
            else -> L10n.t("t.min_sec", m, r)
        }
        return "$name, $d"
    }
}
