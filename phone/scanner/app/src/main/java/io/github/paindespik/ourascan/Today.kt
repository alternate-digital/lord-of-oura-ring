package io.github.paindespik.ourascan

/**
 * Экран «Сегодня» (ru): модель ответа GET /ingest/today и его разбор.
 *
 * org.json в unit-тестах — заглушка, поэтому свой маленький парсер [MiniJson].
 * Любой сбой разбора — null (экран пишет «нет данных»), не исключение.
 * Внутри блока неверный тип поля — null у поля, блок остаётся.
 */
data class Scores(
    val sleep: Int?, val sleepRating: String?, val sleepCalibration: String?,
    val readiness: Int?, val readinessRating: String?, val provisional: Boolean,
    val weak: List<String>, val readinessCalibration: String?,
)

data class Wake(val start: String, val end: String, val min: Double?)

data class Sleep(
    val bedtime: String?, val wakeTime: String?, val totalMin: Int?, val normTotalMin: Double?,
    val normBedtime: String?, val efficiency: Double?, val wakes: List<Wake>, val awakenings: Int?,
    val deep: Int?, val rem: Int?, val light: Int?, val awake: Int?,
    val hypStart: Long?, val epochS: Int, val hypStages: String,
)

data class Vitals(val hrMin: Double?, val normHrMin: Double?, val hrv: Double?, val normHrv: Double?, val tempDev: Double?)

data class Plan(val level: Int?, val nap: Boolean, val reason: String?, val steps: List<String>)

/** Окно 5 мин: зона 0–3 (0 восстановление … 3 стресс) или null; state ok|move|none. */
data class StressWindow(val t: Long, val zone: Int?, val state: String)

/** Дневной пульс кольца (glass14): начало окна 5 мин или минута замера, уд/мин. */
data class HrPoint(val t: Long, val bpm: Int)

data class Stress(
    val status: String, val t0: Long, val t1: Long, val windows: List<StressWindow>,
    val stressMin: Int?, val recoveryMin: Int?, val noneMin: Int?, val moveMin: Int?, val hrvShare: Double?,
    val hr: List<HrPoint> = emptyList(), val hrLast: HrPoint? = null,
    /** День стресса ГГГГ-ММ-ДД (подъём → начало следующей ночи). */
    val day: String = "",
)

/** Неделя активности: status — on_track|done|behind|idle2, gap 0…1 — отставание от графика. */
data class ActWeek(
    val start: String, val goal: Int, val points: Int, val days: List<Int?>,
    val share: Double, val status: String, val gap: Double,
) {
    companion object { val STATUSES = setOf("on_track", "done", "behind", "idle2") }
}

/** Отрезок нагрузки ≥ 15 мин; label null — метки нет, приложение спрашивает «что это было?». */
data class ActSegment(
    val start: Long, val end: Long, val min: Int, val met: Double?, val hr: Int?, val hrMax: Int?,
    val points: Int, val label: String?,
)

data class Activity(
    val steps: Int?, val lowMin: Int?, val mediumMin: Int?, val highMin: Int?,
    val activeKcal: Int?, val totalKcal: Int?,
    /** Множитель шагов кольца (автокалибровка по телефону); null — сервер старый. */
    val stepsK: Double? = null,
    /** Баллы дня и пульсовая добавка; null — сервер до задачи «активность». */
    val points: Int? = null, val hrBonus: Int? = null,
    /** Неделя с целью; null — сервер старый или неизвестный статус. */
    val week: ActWeek? = null,
    val segments: List<ActSegment> = emptyList(),
)

data class WeekNight(val night: String, val totalMin: Int?, val sleepScore: Int?, val source: String?)

/** Голосовой комментарий ассистента: kind night|steps|week|food, created — unix-секунды, durationS — секунды (0 — неизвестно). */
data class Voice(val id: Long, val kind: String, val day: String, val created: Long, val durationS: Double) {
    companion object { val KINDS = setOf("night", "steps", "week", "food") }
}

/** Вес и линия к цели (блок food.weight): avg — средняя 7 дней, sparse — меньше 3 замеров; line, zone, d — без плана null. */
data class Weight(
    val avg: Double?, val last: Double?, val lastDay: String?, val sparse: Boolean?,
    val line: Double?, val zone: String?, val d: Double?,
)

/** Состав тела (блок food.body): средние за неделю и дельта к прошлой; sparse — меньше 3 замеров. */
data class Body(
    val fatPct: Double?, val fatDelta: Double?, val leanKg: Double?, val leanDelta: Double?,
    val sparse: Boolean, val muscleWarning: Boolean,
)

/** Запас удовольствий на неделю пн–вс: left = week − used, но не меньше 0. */
data class Treats(val week: Int, val used: Int, val left: Int)

/** Отметка «гости»: at — ЧЧ:ММ или null («не знаю»); limit — план на вечер; count — «+1» после отметки. */
data class Guests(val at: String?, val plan: String?, val limit: Int?, val count: Int)

/** Риск трудного дня: level low|mid|high, reasons — по-русски, от сервера. */
data class Risk(val level: String, val reasons: List<String>)

/** Своё правило «если…, то…»: ifText может быть пустым, thenText — нет. */
data class Rule(val id: Long, val ifText: String, val thenText: String, val active: Boolean)

/** Серия по вечернему дневнику: заморозки уже учтены в current, frozen — дни, закрытые заморозкой. */
data class Streak(
    val current: Int, val best: Int, val freezesLeft: Int, val todayDone: Boolean, val frozen: List<String>,
)

/** Блок food в /ingest/today: null — плана нет, раздел выключен (сборка открытая). */
data class Food(
    val weight: Weight?, val goalKg: Double?, val goalDay: String?, val treats: Treats?,
    /** "ЧЧ:ММ" отметки «гости»; "" — гости без времени; null — записи нет. */
    val guestsToday: String?, val guests: Guests?, val rules: List<Rule>, val risk: Risk?,
    val lateMealShow: Boolean, val lateMealSig: Boolean?, val streak: Streak?,
    /** Жир и сухая масса; null — замеров нет или сервер старее блока. */
    val body: Body?,
)

/** Трек вкладки «Восстановление»: файл на сервере GET /ingest/recovery/{id}; size — байты, sha256 — hex. */
data class Track(val id: String, val title: String, val subtitle: String, val durationS: Double, val size: Long, val sha256: String) {
    companion object {
        val ID_RE = Regex("^[a-z0-9-]{1,32}$")
        val SHA_RE = Regex("^[0-9a-f]{64}$")
    }
}

data class Today(
    val generated: Long, val day: String, val illnessAlert: Boolean, val illnessText: String?,
    val scores: Scores?, val sleep: Sleep?, val vitals: Vitals?, val plan: Plan?, val stress: Stress?,
    val activity: Activity?, val battery: Int?, val week: List<WeekNight>, val weekNormMin: Double?,
    val voice: List<Voice> = emptyList(),
    val recovery: List<Track> = emptyList(),
    val diary: DiaryInfo? = null,
    val food: Food? = null,
    /** Вчерашний стресс: сервер шлёт его, пока сегодня мало данных (утро). */
    val stressPrev: Stress? = null,
) {
    companion object {
        const val FETCH_EVERY_MS = 30 * 60_000L

        /** Пора ли спрашивать сервер из цикла воркера: прошло ≥ 30 мин (или часы ушли назад). */
        fun dueForFetch(lastMs: Long, nowMs: Long): Boolean =
            nowMs - lastMs >= FETCH_EVERY_MS || nowMs < lastMs
    }
}

object TodayParser {
    fun parse(json: String): Today? {
        val root = runCatching { MiniJson.parse(json) }.getOrNull() as? Map<*, *> ?: return null
        val generated = num(root["generated"])?.toLong() ?: return null
        val ill = root["illness"] as? Map<*, *>
        val week = root["week"] as? Map<*, *>
        return Today(
            generated = generated,
            day = str(root["day"]) ?: "",
            illnessAlert = ill?.get("alert") == true,
            illnessText = str(ill?.get("text")),
            scores = (root["scores"] as? Map<*, *>)?.let(::scores),
            sleep = (root["sleep"] as? Map<*, *>)?.let(::sleep),
            vitals = (root["vitals"] as? Map<*, *>)?.let {
                Vitals(dbl(it["hr_min"]), dbl(it["norm_hr_min"]), dbl(it["hrv"]), dbl(it["norm_hrv"]), dbl(it["temp_dev"]))
            },
            plan = (root["plan"] as? Map<*, *>)?.let {
                Plan(int(it["level"]), it["nap"] == true, str(it["reason"]), strs(it["steps"]))
            },
            stress = (root["stress"] as? Map<*, *>)?.let(::stress),
            stressPrev = (root["stress_prev"] as? Map<*, *>)?.let(::stress),
            activity = (root["activity"] as? Map<*, *>)?.let {
                Activity(int(it["steps"]), int(it["low_min"]), int(it["medium_min"]), int(it["high_min"]),
                    int(it["active_kcal"]), int(it["total_kcal"]), dbl(it["steps_k"]),
                    int(it["points"]), int(it["hr_bonus"]),
                    (it["week"] as? Map<*, *>)?.let(::actWeek),
                    ((it["segments"] as? List<*>) ?: emptyList<Any?>()).mapNotNull(::actSegment))
            },
            battery = int(root["battery"]),
            week = ((week?.get("nights") as? List<*>) ?: emptyList<Any?>()).mapNotNull { n ->
                val m = n as? Map<*, *> ?: return@mapNotNull null
                WeekNight(str(m["night"]) ?: return@mapNotNull null, int(m["total_min"]), int(m["sleep_score"]), str(m["source"]))
            },
            weekNormMin = dbl(week?.get("norm_total_min")),
            voice = ((root["voice"] as? List<*>) ?: emptyList<Any?>()).mapNotNull(::voice),
            recovery = ((root["recovery"] as? List<*>) ?: emptyList<Any?>()).mapNotNull(::track),
            diary = (root["diary"] as? Map<*, *>)?.let(::diary),
            food = (root["food"] as? Map<*, *>)?.let(::food),
        )
    }

    /** Блок food; неверное поле — null у поля, блок остаётся. */
    private fun food(m: Map<*, *>): Food {
        val w = m["weight"] as? Map<*, *>
        val plan = m["plan"] as? Map<*, *>
        val late = m["late_meal"] as? Map<*, *>
        return Food(
            weight = w?.let {
                Weight(dbl(it["avg"]), dbl(it["last"]), str(it["last_day"]), it["sparse"] as? Boolean,
                    dbl(it["line"]), str(it["zone"]), dbl(it["d"]))
            },
            goalKg = dbl(plan?.get("goal_kg")),
            goalDay = str(plan?.get("goal_day")),
            treats = treats(m["treats"] as? Map<*, *>),
            guestsToday = when (val g = m["guests_today"]) {
                is String -> g
                true -> ""
                else -> null
            },
            guests = (m["guests"] as? Map<*, *>)?.let {
                Guests(str(it["at"]), str(it["plan"]), int(it["limit"]), int(it["count"]) ?: 0)
            },
            rules = ((m["rules"] as? List<*>) ?: emptyList<Any?>()).mapNotNull(::rule),
            risk = (m["risk"] as? Map<*, *>)?.let {
                str(it["level"])?.let { level -> Risk(level, strs(it["reasons"])) }
            },
            lateMealShow = late?.get("show") == true,
            lateMealSig = late?.get("sig") as? Boolean,
            streak = (m["streak"] as? Map<*, *>)?.let {
                int(it["current"])?.let { cur ->
                    Streak(cur, int(it["best"]) ?: 0, int(it["freezes_left"]) ?: 0,
                        it["today_done"] == true, strs(it["frozen"]))
                }
            },
            body = (m["body"] as? Map<*, *>)?.let(::body),
        )
    }

    /** Блок body; окно без замеров — null у поля. */
    private fun body(m: Map<*, *>): Body {
        fun win(key: String, field: String) = (m[key] as? Map<*, *>)?.let { dbl(it[field]) }
        return Body(win("fat_pct", "avg"), win("fat_pct", "delta"),
            win("lean_kg", "avg"), win("lean_kg", "delta"),
            m["sparse"] == true, m["muscle_warning"] == true)
    }

    /** Запас недели; без всех трёх чисел — null (сервер старее поля). */
    private fun treats(m: Map<*, *>?): Treats? {
        if (m == null) return null
        return Treats(int(m["week"]) ?: return null, int(m["used"]) ?: return null,
            int(m["left"]) ?: return null)
    }

    /** Элемент rules; без id или then — пропуск, пустой if допустим. */
    private fun rule(v: Any?): Rule? {
        val m = v as? Map<*, *> ?: return null
        return Rule(num(m["id"])?.toLong() ?: return null, str(m["if"]) ?: "",
            str(m["then"]) ?: return null, m["active"] != false)
    }

    /** Неделя активности; неизвестный статус (сервер новее) — null, чтобы приложение не рисовало чужое. */
    private fun actWeek(m: Map<*, *>): ActWeek? {
        val status = str(m["status"])?.takeIf { it in ActWeek.STATUSES } ?: return null
        return ActWeek(str(m["start"]) ?: return null, int(m["goal"]) ?: return null,
            int(m["points"]) ?: return null, (m["days"] as? List<*>)?.map(::int) ?: emptyList(),
            dbl(m["share"]) ?: return null, status, dbl(m["gap"]) ?: return null)
    }

    /** Элемент segments; без начала/конца/минут/баллов — пропуск, остальное необязательно. */
    private fun actSegment(v: Any?): ActSegment? {
        val m = v as? Map<*, *> ?: return null
        return ActSegment(num(m["start"])?.toLong() ?: return null, num(m["end"])?.toLong() ?: return null,
            int(m["min"]) ?: return null, dbl(m["met"]), int(m["hr"]), int(m["hr_max"]),
            int(m["points"]) ?: return null, str(m["label"]))
    }

    /** Блок diary; без day — null, нестроковые значения факторов — пропуск. */
    private fun diary(m: Map<*, *>): DiaryInfo? {
        val day = str(m["day"]) ?: return null
        val f = (m["factors"] as? Map<*, *>)?.entries
            ?.mapNotNull { (k, v) -> (k as? String)?.let { key -> (v as? String)?.let { key to it } } }
            ?.toMap() ?: emptyMap()
        return DiaryInfo(day, m["answered"] == true, f)
    }

    /** Элемент voice; без id/kind/created или с неизвестным kind — пропуск. */
    private fun voice(v: Any?): Voice? {
        val m = v as? Map<*, *> ?: return null
        val kind = str(m["kind"])?.takeIf { it in Voice.KINDS } ?: return null
        return Voice(num(m["id"])?.toLong() ?: return null, kind, str(m["day"]) ?: "",
            num(m["created"])?.toLong() ?: return null, dbl(m["duration_s"]) ?: 0.0)
    }

    /** Элемент recovery; плохой id, нет title, size ≤ 0 или не sha256 — пропуск. */
    private fun track(v: Any?): Track? {
        val m = v as? Map<*, *> ?: return null
        val id = str(m["id"])?.takeIf { Track.ID_RE.matches(it) } ?: return null
        val size = num(m["size"])?.toLong()?.takeIf { it > 0 } ?: return null
        val sha = str(m["sha256"])?.takeIf { Track.SHA_RE.matches(it) } ?: return null
        return Track(id, str(m["title"]) ?: return null, str(m["subtitle"]) ?: "", dbl(m["duration_s"]) ?: 0.0, size, sha)
    }

    private fun scores(m: Map<*, *>): Scores {
        val s = m["sleep"] as? Map<*, *> ?: emptyMap<Any, Any>()
        val r = m["readiness"] as? Map<*, *> ?: emptyMap<Any, Any>()
        return Scores(int(s["score"]), str(s["rating"]), str(s["calibration"]),
            int(r["score"]), str(r["rating"]), r["provisional"] == true, strs(r["weak"]), str(r["calibration"]))
    }

    private fun sleep(m: Map<*, *>): Sleep {
        val st = m["stages"] as? Map<*, *> ?: emptyMap<Any, Any>()
        val hyp = m["hypnogram"] as? Map<*, *> ?: emptyMap<Any, Any>()
        val wakes = ((m["wakes"] as? List<*>) ?: emptyList<Any?>()).mapNotNull { w ->
            val x = w as? Map<*, *> ?: return@mapNotNull null
            Wake(str(x["start"]) ?: return@mapNotNull null, str(x["end"]) ?: "", dbl(x["min"]))
        }
        return Sleep(str(m["bedtime"]), str(m["wake_time"]), int(m["total_min"]), dbl(m["norm_total_min"]),
            str(m["norm_bedtime"]), dbl(m["efficiency"]), wakes, int(m["awakenings"]),
            int(st["deep"]), int(st["rem"]), int(st["light"]), int(st["awake"]),
            num(hyp["start"])?.toLong(), int(hyp["epoch_s"]) ?: 30, str(hyp["stages"]) ?: "")
    }

    /** Ответ GET /ingest/stress?day= — один день стресса; не JSON-объект — null. */
    fun stressOf(json: String): Stress? =
        (runCatching { MiniJson.parse(json) }.getOrNull() as? Map<*, *>)?.let(::stress)

    private fun stress(m: Map<*, *>): Stress {
        val win = ((m["windows"] as? List<*>) ?: emptyList<Any?>()).mapNotNull { w ->
            val a = w as? List<*> ?: return@mapNotNull null
            if (a.size < 3) return@mapNotNull null
            StressWindow(num(a[0])?.toLong() ?: return@mapNotNull null, int(a[1]), str(a[2]) ?: "none")
        }
        val mins = m["minutes"] as? Map<*, *> ?: emptyMap<Any, Any>()
        val hr = ((m["hr"] as? List<*>) ?: emptyList<Any?>()).mapNotNull { p ->
            val a = p as? List<*> ?: return@mapNotNull null
            if (a.size < 2) return@mapNotNull null
            HrPoint(num(a[0])?.toLong() ?: return@mapNotNull null, int(a[1]) ?: return@mapNotNull null)
        }
        val last = (m["hr_last"] as? Map<*, *>)?.let { l ->
            val t = num(l["t"])?.toLong(); val b = int(l["bpm"])
            if (t != null && b != null) HrPoint(t, b) else null
        }
        return Stress(str(m["status"]) ?: "no_day_data", num(m["t0"])?.toLong() ?: 0L, num(m["t1"])?.toLong() ?: 0L,
            win, int(mins["stress"]), int(mins["recovery"]), int(mins["none"]), int(mins["move"]), dbl(m["hrv_share"]),
            hr, last, str(m["day"]) ?: "")
    }

    private fun num(v: Any?): Double? = (v as? Double)?.takeIf { it.isFinite() }
    private fun dbl(v: Any?): Double? = num(v)
    private fun int(v: Any?): Int? = num(v)?.let { Math.round(it).toInt() }
    private fun str(v: Any?): String? = v as? String
    private fun strs(v: Any?): List<String> = (v as? List<*>)?.mapNotNull { it as? String } ?: emptyList()
}

/** Маленький строгий JSON-парсер: Map / List / Double / String / Boolean / null. Ошибка — исключение. */
object MiniJson {
    private const val MAX_DEPTH = 64

    fun parse(s: String): Any? {
        val p = P(s)
        p.ws()
        val v = p.value(0)
        p.ws()
        if (p.i != s.length) throw IllegalArgumentException("trailing data after JSON at position ${p.i}")
        return v
    }

    private class P(val s: String) {
        var i = 0

        fun ws() { while (i < s.length && s[i] in " \t\r\n") i++ }

        fun fail(msg: String): Nothing = throw IllegalArgumentException("$msg at position $i")

        fun value(depth: Int): Any? {
            if (depth > MAX_DEPTH) fail("nested too deep")
            if (i >= s.length) fail("unexpected end of input")
            return when (val c = s[i]) {
                '{' -> obj(depth)
                '[' -> arr(depth)
                '"' -> string()
                't' -> lit("true", true)
                'f' -> lit("false", false)
                'n' -> lit("null", null)
                else -> if (c == '-' || c in '0'..'9') number() else fail("unexpected character")
            }
        }

        fun lit(word: String, v: Any?): Any? {
            if (!s.startsWith(word, i)) fail("expected $word")
            i += word.length
            return v
        }

        fun obj(depth: Int): Map<String, Any?> {
            i++
            val m = LinkedHashMap<String, Any?>()
            ws()
            if (i < s.length && s[i] == '}') { i++; return m }
            while (true) {
                ws()
                if (i >= s.length || s[i] != '"') fail("expected a key")
                val k = string()
                ws()
                if (i >= s.length || s[i] != ':') fail("expected :")
                i++
                ws()
                m[k] = value(depth + 1)
                ws()
                if (i >= s.length) fail("unexpected end of input")
                when (s[i++]) {
                    ',' -> continue
                    '}' -> return m
                    else -> { i--; fail("expected , or }") }
                }
            }
        }

        fun arr(depth: Int): List<Any?> {
            i++
            val a = ArrayList<Any?>()
            ws()
            if (i < s.length && s[i] == ']') { i++; return a }
            while (true) {
                ws()
                a.add(value(depth + 1))
                ws()
                if (i >= s.length) fail("unexpected end of input")
                when (s[i++]) {
                    ',' -> continue
                    ']' -> return a
                    else -> { i--; fail("expected , or ]") }
                }
            }
        }

        fun string(): String {
            i++
            val b = StringBuilder()
            while (true) {
                if (i >= s.length) fail("unterminated string")
                val c = s[i++]
                when {
                    c == '"' -> return b.toString()
                    c == '\\' -> {
                        if (i >= s.length) fail("unterminated string")
                        when (val e = s[i++]) {
                            '"', '\\', '/' -> b.append(e)
                            'b' -> b.append('\b')
                            'f' -> b.append('\u000c')
                            'n' -> b.append('\n')
                            'r' -> b.append('\r')
                            't' -> b.append('\t')
                            'u' -> {
                                if (i + 4 > s.length) fail("short \\u")
                                val h = s.substring(i, i + 4).toIntOrNull(16) ?: fail("bad \\u")
                                b.append(h.toChar())
                                i += 4
                            }
                            else -> fail("bad escape")
                        }
                    }
                    c < ' ' -> fail("control character in string")
                    else -> b.append(c)
                }
            }
        }

        fun number(): Double {
            val start = i
            if (s[i] == '-') i++
            while (i < s.length && (s[i] in '0'..'9' || s[i] in ".eE+-")) i++
            return s.substring(start, i).toDoubleOrNull() ?: run { i = start; fail("bad number") }
        }
    }
}
