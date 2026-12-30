package io.github.paindespik.ourascan

import android.content.Context
import android.content.SharedPreferences
import androidx.health.connect.client.HealthConnectClient
import androidx.health.connect.client.HealthConnectFeatures
import androidx.health.connect.client.permission.HealthPermission
import androidx.health.connect.client.records.BodyFatRecord
import androidx.health.connect.client.records.LeanBodyMassRecord
import androidx.health.connect.client.records.Record
import androidx.health.connect.client.records.WeightRecord
import androidx.health.connect.client.request.ReadRecordsRequest
import androidx.health.connect.client.time.TimeRangeFilter
import java.time.Instant
import java.time.ZoneId
import java.time.temporal.ChronoUnit
import java.util.concurrent.atomic.AtomicBoolean
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch
import kotlin.reflect.KClass

/**
 * Вес и состав тела из Health Connect (Picooc связан с ним): читаем 30 дней истории до первой
 * полной синхронизации, дальше 48 часов; шлём последнюю запись дня МСК, только если она новее
 * уже отправленной. Ручной ввод приложения сервер не затирает.
 */
object HealthWeight {
    private const val TAG = "OuraHC"

    /** Метка времени последней отправленной записи веса (prefs `oura`; прежний ключ, не менять). */
    const val PREF_LAST = "hc_weight_last"

    /** То же для процента жира и сухой массы — свой момент на каждый вид. */
    const val PREF_FAT_LAST = "hc_fat_last"
    const val PREF_LEAN_LAST = "hc_lean_last"

    /** Первая полная синхронизация (30 дней истории) уже прошла. */
    const val PREF_HISTORY_DONE = "hc_history_done"

    /** `kind` в POST /ingest/body. */
    const val KIND_WEIGHT = "weight"
    const val KIND_FAT = "fat_pct"
    const val KIND_LEAN = "lean_kg"

    private val MSK: ZoneId = ZoneId.of("Europe/Moscow")

    /** Разрешение на чтение веса (объявлено в манифесте). */
    const val READ_WEIGHT = "android.permission.health.READ_WEIGHT"

    /** Процент жира и сухая масса с тех же весов. */
    const val READ_BODY_FAT = "android.permission.health.READ_BODY_FAT"
    const val READ_LEAN_BODY_MASS = "android.permission.health.READ_LEAN_BODY_MASS"

    /**
     * Чтение в фоне (воркер). Без него Health Connect отдаёт данные только приложению на экране:
     * из воркера read() падает SecurityException, и вес Picooc не уходил.
     */
    const val READ_BACKGROUND = "android.permission.health.READ_HEALTH_DATA_IN_BACKGROUND"

    /** Что просить: вес с составом тела и, если Health Connect это умеет, чтение в фоне. */
    fun permissions(bgAvailable: Boolean): List<String> {
        val base = listOf(READ_WEIGHT, READ_BODY_FAT, READ_LEAN_BODY_MASS)
        return if (bgAvailable) base + READ_BACKGROUND else base
    }

    /** Ключ строки статуса под кнопкой «Подключить». */
    fun statusKey(weight: Boolean, background: Boolean, bgAvailable: Boolean): String = when {
        !weight -> "srv.hc_off"
        background && bgAvailable -> "srv.hc_on"
        else -> "srv.hc_on_fg"
    }

    /** Умеет ли этот Health Connect читать в фоне (модуль обновляется отдельно от Android). */
    fun backgroundAvailable(client: HealthConnectClient): Boolean = runCatching {
        client.features.getFeatureStatus(HealthConnectFeatures.FEATURE_READ_HEALTH_DATA_IN_BACKGROUND) ==
            HealthConnectFeatures.FEATURE_STATUS_AVAILABLE
    }.getOrDefault(false)

    /**
     * Android 14+ — разрешения Health Connect платформенные: просим через Activity.requestPermissions.
     * Контракт androidx там отдаёт интент androidx.activity.result.contract.action.REQUEST_PERMISSIONS,
     * его понимает только ComponentActivity; из обычной Activity — ActivityNotFoundException.
     */
    fun usesRuntimeRequest(sdkInt: Int): Boolean = sdkInt >= 34

    /** Чем закончилась синхронизация — для строки в настройках (без журнала телефона не видно). */
    enum class Kind { UNAVAILABLE, NO_PERMISSION, ERROR, EMPTY, SENT, UP_TO_DATE, POST_FAILED }

    data class Outcome(
        val kind: Kind,
        val lastMs: Long = 0L,
        val lastKg: Double = 0.0,
        val sent: Int = 0,
        val err: String? = null,
    )

    /** Последний итог sync() в этом процессе. */
    @Volatile var lastOutcome: Outcome? = null
        private set

    /** Строка «что видит Health Connect». */
    fun outcomeLine(o: Outcome): String {
        val kg = String.format(java.util.Locale.ROOT, "%.1f", o.lastKg)
            .let { if (L10n.lang == Lang.RU) it.replace('.', ',') else it }
        val at = java.time.format.DateTimeFormatter.ofPattern("dd.MM HH:mm")
            .format(Instant.ofEpochMilli(o.lastMs).atZone(MSK))
        return when (o.kind) {
            Kind.UNAVAILABLE -> L10n.t("srv.hc_absent")
            Kind.NO_PERMISSION -> L10n.t("srv.hc_off")
            Kind.ERROR -> L10n.t("srv.hc_err", o.err ?: "?")
            Kind.EMPTY -> L10n.t("srv.hc_empty")
            Kind.SENT -> L10n.t("srv.hc_sent", kg, at)
            Kind.UP_TO_DATE -> L10n.t("srv.hc_uptodate", kg, at)
            Kind.POST_FAILED -> L10n.t("srv.hc_postfail", kg, at)
        }
    }

    /** Записи одного вида (время, значение) — только если на вид есть разрешение. */
    private suspend fun <T : Record> points(
        client: HealthConnectClient,
        grantedPermissions: Set<String>,
        type: KClass<T>,
        from: Instant,
        now: Instant,
        value: (T) -> Pair<Long, Double>,
    ): List<Pair<Long, Double>> {
        if (HealthPermission.getReadPermission(type) !in grantedPermissions) return emptyList()
        return client.readRecords(
            ReadRecordsRequest(recordType = type, timeRangeFilter = TimeRangeFilter.between(from, now))
        ).records.map(value)
    }

    /**
     * Записи трёх видов за [from]…[now] или итог, почему их нет. Вид без разрешения просто
     * пропускается — вес уходит и без жира с сухой массой.
     */
    private suspend fun read(
        ctx: Context,
        from: Instant,
        now: Instant,
    ): Pair<Outcome?, Map<String, List<Pair<Long, Double>>>> {
        if (HealthConnectClient.getSdkStatus(ctx) != HealthConnectClient.SDK_AVAILABLE) {
            return Outcome(Kind.UNAVAILABLE) to emptyMap()
        }
        val client = HealthConnectClient.getOrCreate(ctx)
        val granted = client.permissionController.getGrantedPermissions()
        val weightPerm = HealthPermission.getReadPermission(WeightRecord::class)
        if (weightPerm !in granted) {
            return Outcome(Kind.NO_PERMISSION) to emptyMap()
        }
        val out = LinkedHashMap<String, List<Pair<Long, Double>>>()
        out[KIND_WEIGHT] = points(client, granted, WeightRecord::class, from, now) {
            it.time.toEpochMilli() to it.weight.inKilograms
        }
        out[KIND_FAT] = points(client, granted, BodyFatRecord::class, from, now) {
            it.time.toEpochMilli() to it.percentage.value
        }
        out[KIND_LEAN] = points(client, granted, LeanBodyMassRecord::class, from, now) {
            it.time.toEpochMilli() to it.mass.inKilograms
        }
        return null to out
    }

    /**
     * Прочитать и отправить новые записи (шаг 4g воркера, открытие приложения, экран настроек).
     * Без фонового разрешения чтение проходит только при открытом окне — поэтому и onResume.
     * null — синхронизация уже идёт.
     */
    suspend fun sync(ctx: Context, prefs: SharedPreferences): Outcome? {
        if (!running.compareAndSet(false, true)) return null
        try {
            return syncOnce(ctx, prefs).also {
                lastOutcome = it
                AppLog.i(TAG, "hc: ${it.kind} sent=${it.sent} err=${it.err}")
            }
        } finally {
            running.set(false)
        }
    }

    private suspend fun syncOnce(ctx: Context, prefs: SharedPreferences): Outcome {
        val now = Instant.now()
        val firstDone = prefs.getBoolean(PREF_HISTORY_DONE, false)
        val (early, byKind) = try {
            read(ctx, historyFrom(now, firstDone), now)
        } catch (e: Exception) {
            return Outcome(Kind.ERROR, err = e.javaClass.simpleName)
        }
        if (early != null) return early
        // итог для строки в настройках — по весу, как в 0.12.4; состав тела на него не влияет
        val last = byKind[KIND_WEIGHT].orEmpty().maxByOrNull { it.first }
        val lastMs = last?.first ?: 0L
        val lastKg = last?.second ?: 0.0
        val lastSent = mapOf(
            KIND_WEIGHT to prefs.getLong(PREF_LAST, 0L),
            KIND_FAT to prefs.getLong(PREF_FAT_LAST, 0L),
            KIND_LEAN to prefs.getLong(PREF_LEAN_LAST, 0L),
        )
        val send = toSendAll(byKind, lastSent)
        if (send.isNotEmpty()) {
            var sent = 0
            for ((kind, day, value) in send) {
                val body = org.json.JSONObject().put("day", day).put("kind", kind)
                    .put("value", value).put("source", "hc").toString()
                if (Pusher.postBody(ctx, body) == null) {
                    return Outcome(Kind.POST_FAILED, lastMs, lastKg, sent)
                }
                sent++
            }
            val edit = prefs.edit()
            byKind[KIND_WEIGHT]?.maxOfOrNull { it.first }?.let { edit.putLong(PREF_LAST, it) }
            byKind[KIND_FAT]?.maxOfOrNull { it.first }?.let { edit.putLong(PREF_FAT_LAST, it) }
            byKind[KIND_LEAN]?.maxOfOrNull { it.first }?.let { edit.putLong(PREF_LEAN_LAST, it) }
            edit.putBoolean(PREF_HISTORY_DONE, true).apply()
            return Outcome(Kind.SENT, lastMs, lastKg, sent)
        }
        if (!firstDone) prefs.edit().putBoolean(PREF_HISTORY_DONE, true).apply()
        if (last == null) return Outcome(Kind.EMPTY)
        return Outcome(Kind.UP_TO_DATE, lastMs, lastKg)
    }

    /** Из onResume: окно открыто — Health Connect отдаёт вес и без фонового разрешения. */
    fun syncAsync(ctx: Context) {
        val app = ctx.applicationContext
        if (!Config.configured(app)) return
        scope.launch { sync(app, app.getSharedPreferences("oura", Context.MODE_PRIVATE)) }
    }

    private val running = AtomicBoolean(false)
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)

    /**
     * Что отправить: день МСК, последняя запись дня, только записи новее [lastSentMs].
     * Дни — от старых к новым.
     */
    fun toSend(records: List<Pair<Long, Double>>, lastSentMs: Long): List<Pair<String, Double>> =
        records.filter { it.first > lastSentMs }
            .groupBy { dayOf(it.first) }
            .map { (day, list) -> day to list.maxByOrNull { it.first }!!.second }
            .sortedBy { it.first }

    /**
     * То же сразу по трём видам: у каждого свой последний отправленный момент.
     * Результат — (вид, день, значение), дни от старых к новым, в дне — виды по алфавиту.
     */
    fun toSendAll(
        byKind: Map<String, List<Pair<Long, Double>>>,
        lastSent: Map<String, Long>,
    ): List<Triple<String, String, Double>> =
        byKind.flatMap { (kind, records) ->
            records.filter { it.first > (lastSent[kind] ?: 0L) }
                .groupBy { dayOf(it.first) }
                .map { (day, list) -> Triple(kind, day, list.maxByOrNull { it.first }!!.second) }
        }.sortedWith(compareBy({ it.second }, { it.first }))

    /**
     * С какого момента читать Health Connect: 30 дней истории, пока первая полная
     * синхронизация не прошла, дальше — 48 часов.
     */
    fun historyFrom(now: Instant, firstDone: Boolean): Instant =
        now.minus(if (firstDone) 2L else 30L, ChronoUnit.DAYS)

    private fun dayOf(ms: Long): String =
        Instant.ofEpochMilli(ms).atZone(MSK).toLocalDate().toString()
}
