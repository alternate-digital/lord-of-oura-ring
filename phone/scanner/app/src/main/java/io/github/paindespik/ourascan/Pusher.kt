package io.github.paindespik.ourascan

import android.app.usage.UsageEvents
import android.app.usage.UsageStatsManager
import android.content.Context
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONArray
import org.json.JSONObject
import java.util.concurrent.TimeUnit

/**
 * Push du delta vers serv (POST /ingest/events).
 *
 * Le serveur dédup sur UNIQUE(serial, tag, ring_timestamp, body) : repousser
 * des événements déjà reçus est inoffensif (c'est la v1 du « pushed » tracking).
 */
object Pusher {
    private const val TAG = "OuraPush"
    private val client = OkHttpClient.Builder()
        .connectTimeout(30, TimeUnit.SECONDS)
        .writeTimeout(60, TimeUnit.SECONDS)
        .readTimeout(60, TimeUnit.SECONDS)
        // Ne pas suivre les redirections : un portail d'authentification
        // (SSO) placé devant renvoie 302 vers une page de connexion qui
        // répond 200 en HTML — l'envoi paraîtrait réussi alors que rien n'est
        // ingéré. On veut un échec explicite.
        .followRedirects(false)
        .followSslRedirects(false)
        .build()

    /**
     * Envoie **tout** le retard, par lots, en mémorisant un repère de
     * progression (identifiant du dernier événement accepté par le serveur).
     *
     * L'ancienne approche « les N plus récents » laissait définitivement de
     * côté tout ce qui passait sous la limite dès qu'un cycle rattrapait
     * plusieurs heures de retard.
     */
    suspend fun pushPending(ctx: Context, cursor: Long): String {
        if (ServerPrefs.load(ctx) == null) return NOT_CONFIGURED
        val prefs = ctx.getSharedPreferences("oura", Context.MODE_PRIVATE)
        var mark = prefs.getLong("push_mark", 0L)
        var total = 0
        var lots = 0
        while (lots < MAX_LOTS) {
            val batch = runCatching { Core.eventsSince(mark, BATCH) }.getOrDefault("[]")
            val arr = runCatching { JSONArray(batch) }.getOrDefault(JSONArray())
            if (arr.length() == 0) break
            val res = push(ctx, batch, cursor)
            if (!res.startsWith("push OK")) {
                return if (total > 0) "$total événements envoyés puis $res" else res
            }
            mark = arr.getJSONObject(arr.length() - 1).optLong("id", mark)
            prefs.edit().putLong("push_mark", mark).apply()
            total += arr.length()
            lots++
            if (arr.length() < BATCH) break
        }
        return if (total == 0) "rien à envoyer" else "push OK ($total événements, repère $mark)"
    }

    /** Статус отправки, когда адрес или токен сервера не заданы в настройках. */
    const val NOT_CONFIGURED = "server not configured"

    /** Тело POST /ingest/settings, сохранённое без сети (prefs «oura»); досылает OuraWorker. */
    const val SETTINGS_PENDING = "settings_pending"
    /** prefs: мс последнего удачного обмена с сервером (phone или today) — пузырь «Кольцо». */
    const val SERVER_AT = "server_at"

    /** Эндпоинты активности (ru); пути — здесь, чтобы не трогать Config авторов. */
    private const val LABEL_PATH = "/ingest/activity/label"
    internal const val SETTINGS_PATH = "/ingest/settings"
    private const val ALERTS_PATH = "/ingest/alerts"
    private const val STRESS_PATH = "/ingest/stress?day="

    /** Запрос к серверу из настроек: адрес + путь и заголовок X-Oura-Token. */
    internal fun request(server: Server, path: String): Request.Builder =
        Request.Builder().url(server.url + path).header("X-Oura-Token", server.token)

    private const val SCREEN_LOOKBACK_MS = 3 * 24 * 3600_000L   // UsageStats хранит события несколько дней
    private const val SCREEN_ON_MARGIN_MS = 12 * 3600_000L      // чтобы найти ON до начала окна
    private const val SCREEN_MAX = 5000                          // предел сервера на запрос
    private const val SCREEN_MAX_S = 24 * 3600L                  // сервер не принимает интервал > 24 ч

    /** События экрана (ON/OFF) из UsageStatsManager; без доступа к истории — пусто. */
    private fun screenEvents(ctx: Context, fromMs: Long, toMs: Long): List<Pair<Long, Int>> {
        val usm = ctx.getSystemService(Context.USAGE_STATS_SERVICE) as? UsageStatsManager ?: return emptyList()
        val out = mutableListOf<Pair<Long, Int>>()
        val ev = runCatching { usm.queryEvents(fromMs, toMs) }.getOrNull() ?: return out
        val e = UsageEvents.Event()
        while (ev.hasNextEvent()) {
            ev.getNextEvent(e)
            if (e.eventType == EV_SCREEN_ON || e.eventType == EV_SCREEN_OFF) out.add(e.timeStamp to e.eventType)
        }
        return out
    }

    /**
     * POST /ingest/phone: закрытые интервалы экрана после `last_screen_sent` и заряд кольца.
     * Репер `last_screen_sent` (мс) двигается только после ответа сервера.
     */
    suspend fun pushPhone(ctx: Context, batteryPct: Int?): String = withContext(Dispatchers.IO) {
        val server = ServerPrefs.load(ctx) ?: return@withContext NOT_CONFIGURED
        val prefs = ctx.getSharedPreferences("oura", Context.MODE_PRIVATE)
        val now = System.currentTimeMillis()
        val since = maxOf(prefs.getLong("last_screen_sent", 0L), now - SCREEN_LOOKBACK_MS)
        val intervals = screenIntervals(screenEvents(ctx, since - SCREEN_ON_MARGIN_MS, now), since, now)
            .filter { it.second - it.first <= SCREEN_MAX_S }
            .take(SCREEN_MAX)
        val screen = JSONArray()
        intervals.forEach { screen.put(JSONObject().put("start_unix", it.first).put("end_unix", it.second)) }
        // шагомер телефона: прирост с прошлого замера → очередь до ответа сервера
        val stepQueue = sampleSteps(ctx, prefs)
        val steps = JSONArray()
        stepQueue.forEach { steps.put(JSONObject().put("start_unix", it.first).put("end_unix", it.second).put("steps", it.third)) }
        val payload = JSONObject()
            .put("screen", screen)
            .put("steps", steps)
            .put("ring_battery_pct", batteryPct ?: JSONObject.NULL)
            .put("captured_unix", now / 1000)
            .toString()
        val req = request(server, Config.PHONE_PATH)
            .post(payload.toRequestBody("application/json".toMediaType()))
            .build()
        try {
            client.newCall(req).execute().use { r ->
                val body = r.body?.string()?.take(300) ?: ""
                if (r.isSuccessful && body.contains("\"screen_added\"")) {
                    intervals.lastOrNull()?.let { prefs.edit().putLong("last_screen_sent", it.second * 1000).apply() }
                    prefs.edit().putLong(SERVER_AT, System.currentTimeMillis()).apply()
                    if (body.contains("\"steps_added\"")) stepLock.withLock {
                        val left = dropSent(decodeStepQueue(prefs.getString("steps_queue", null)), stepQueue)
                        prefs.edit().putString("steps_queue", encodeStepQueue(left)).apply()
                    }
                    AppLog.i(TAG, "phone OK: $body")
                    return@withContext L10n.t("push.ok", intervals.size, stepQueue.sumOf { it.third }, batteryPct?.toString() ?: "—")
                }
                AppLog.w(TAG, "phone KO: HTTP ${r.code} $body")
                return@withContext L10n.t("push.http", r.code)
            }
        } catch (e: Exception) {
            AppLog.w(TAG, "phone exception: $e")
            L10n.t("push.err", e.toString())
        }
    }

    /** Замеры из окна приложения и из цикла синхронизации не должны перетирать очередь друг друга. */
    private val stepLock = Mutex()

    /**
     * Замер шагомера, пока окно приложения на экране: Android (9+) не отдаёт события шагомера
     * приложению в фоне, а цикл синхронизации — фоновая работа; без этого замера интервалов нет.
     */
    fun recordStepsAsync(ctx: Context) {
        val app = ctx.applicationContext
        stepScope.launch { runCatching { sampleSteps(app, app.getSharedPreferences("oura", Context.MODE_PRIVATE)) } }
    }
    private val stepScope = CoroutineScope(SupervisorJob() + Dispatchers.IO)

    /** Замер TYPE_STEP_COUNTER; новый интервал — в очередь `steps_queue` (prefs), вернуть всю очередь. */
    private suspend fun sampleSteps(ctx: Context, prefs: android.content.SharedPreferences): List<Triple<Long, Long, Long>> {
        val cur = StepSensor.read(ctx)
        return stepLock.withLock { addSample(prefs, cur) }
    }

    private fun addSample(prefs: android.content.SharedPreferences, cur: StepSample?): List<Triple<Long, Long, Long>> {
        var queue = decodeStepQueue(prefs.getString("steps_queue", null))
        if (cur == null) return queue
        val prev = if (prefs.contains("step_prev_ms")) StepSample(prefs.getLong("step_prev_ms", 0), prefs.getLong("step_prev_count", 0)) else null
        // параллельный замер успел записать более поздний — этот устарел, базу не откатываем
        if (prev != null && cur.atMs <= prev.atMs) return queue
        stepInterval(prev, cur)?.let { queue = capStepQueue(queue + it) }
        prefs.edit().putLong("step_prev_ms", cur.atMs).putLong("step_prev_count", cur.count)
            .putString("steps_queue", encodeStepQueue(queue)).apply()
        return queue
    }

    /** Пересчёт ночи на сервере может идти дольше обычного запроса. */
    private val slowClient by lazy { client.newBuilder().readTimeout(180, TimeUnit.SECONDS).build() }
    /** Треки восстановления — десятки МБ: таймаут на чтение блока, не на весь файл. */
    private val trackClient by lazy { client.newBuilder().readTimeout(120, TimeUnit.SECONDS).build() }

    /** POST /ingest/diary: ответы вечернего дневника (Diary.body). true — сервер принял (2xx с "answered"). */
    /** POST /ingest/dictate: PCM s16le 16 кГц → распознанный текст; null — нет сервера, сети или STT. */
    suspend fun dictate(ctx: Context, pcm: ByteArray): String? = withContext(Dispatchers.IO) {
        val server = ServerPrefs.load(ctx) ?: return@withContext null
        val req = request(server, Config.DICTATE_PATH)
            .post(pcm.toRequestBody("application/octet-stream".toMediaType())).build()
        try {
            client.newCall(req).execute().use { r ->
                if (r.isSuccessful) Dictation.parse(r.body?.string())
                else { AppLog.w(TAG, "dictate KO: HTTP ${r.code}"); null }
            }
        } catch (e: Exception) {
            AppLog.w(TAG, "dictate exception: $e")
            null
        }
    }

    suspend fun postDiary(ctx: Context, body: String): Boolean = withContext(Dispatchers.IO) {
        val server = ServerPrefs.load(ctx) ?: return@withContext false
        val req = request(server, Config.DIARY_PATH)
            .post(body.toRequestBody("application/json".toMediaType()))
            .build()
        try {
            client.newCall(req).execute().use { r ->
                val resp = r.body?.string()?.take(300) ?: ""
                if (r.isSuccessful && resp.contains("\"answered\"")) return@withContext true
                AppLog.w(TAG, "diary KO: HTTP ${r.code} $resp")
                false
            }
        } catch (e: Exception) {
            AppLog.w(TAG, "diary exception: $e")
            false
        }
    }

    /** POST /ingest/activity/label: метка отрезка {start, kind}; true — сервер принял (2xx с "ok"). */
    suspend fun postLabel(ctx: Context, start: Long, kind: String): Boolean = withContext(Dispatchers.IO) {
        val server = ServerPrefs.load(ctx) ?: return@withContext false
        val body = JSONObject().put("start", start).put("kind", kind).toString()
        val req = request(server, LABEL_PATH)
            .post(body.toRequestBody("application/json".toMediaType()))
            .build()
        try {
            client.newCall(req).execute().use { r ->
                val resp = r.body?.string()?.take(300) ?: ""
                if (r.isSuccessful && resp.contains("\"ok\"")) return@withContext true
                AppLog.w(TAG, "label KO: HTTP ${r.code} $resp")
                false
            }
        } catch (e: Exception) {
            AppLog.w(TAG, "label exception: $e")
            false
        }
    }

    /** POST /ingest/settings: цель недели, возраст, tg_notify; тело строит вызывающий (ServerSettingsActivity). */
    suspend fun postSettings(ctx: Context, body: String): Boolean = withContext(Dispatchers.IO) {
        val server = ServerPrefs.load(ctx) ?: return@withContext false
        val req = request(server, SETTINGS_PATH)
            .post(body.toRequestBody("application/json".toMediaType()))
            .build()
        try {
            client.newCall(req).execute().use { r ->
                val resp = r.body?.string()?.take(300) ?: ""
                if (r.isSuccessful && resp.contains("\"week_goal\"")) return@withContext true
                AppLog.w(TAG, "settings KO: HTTP ${r.code} $resp")
                false
            }
        } catch (e: Exception) {
            AppLog.w(TAG, "settings exception: $e")
            false
        }
    }

    /** Пути питания (ru.food): отметки и вес; очередь — FoodQueue, досылка — OuraWorker. */
    internal const val FOOD_BODY_PATH = "/ingest/body"
    internal const val FOOD_MARK_PATH = "/ingest/food/mark"
    internal const val FOOD_SETTINGS_PATH = "/ingest/food/settings"

    /** Журнал приложения (ru.applog, 0.13.0): текст с шапкой, ответ {"name","bytes"}. */
    internal const val APPLOG_PATH = "/ingest/applog"

    /** Один запрос питания: текст ответа при 2xx, иначе null (сеть, 4xx, старый сервер). */
    private suspend fun foodCall(ctx: Context, method: String, path: String, body: String?): String? =
        foodExchange(ctx, method, path, body)?.let { (code, resp) -> resp.takeIf { code in 200..299 } }

    /** Запрос питания: (HTTP-код, тело) или null — нет сервера в настройках или сети. */
    private suspend fun foodExchange(ctx: Context, method: String, path: String, body: String?): Pair<Int, String>? =
        withContext(Dispatchers.IO) {
            val server = ServerPrefs.load(ctx) ?: return@withContext null
            val b = request(server, path)
            val req = when (method) {
                "GET" -> b.get()
                "DELETE" -> b.delete()
                else -> b.post((body ?: "").toRequestBody("application/json".toMediaType()))
            }.build()
            try {
                client.newCall(req).execute().use { r ->
                    val resp = r.body?.string() ?: ""
                    if (!r.isSuccessful) AppLog.w(TAG, "food KO: HTTP ${r.code} ${resp.take(200)}")
                    r.code to resp
                }
            } catch (e: Exception) {
                AppLog.w(TAG, "food exception: $e")
                null
            }
        }

    /** POST /ingest/body: ответ {stored, weight} или null — вызывающий кладёт тело в FoodQueue. */
    suspend fun postBody(ctx: Context, body: String): JSONObject? =
        foodJson(foodCall(ctx, "POST", FOOD_BODY_PATH, body))

    /** POST /ingest/food/mark: ответ add_mark {id, kind, text, treats} или null — в FoodQueue. */
    suspend fun postMark(ctx: Context, body: String): JSONObject? =
        foodJson(foodCall(ctx, "POST", FOOD_MARK_PATH, body))

    /** POST /ingest/food/mark/{id}: метка к уже записанной отметке «из запаса». */
    suspend fun postMarkWhat(ctx: Context, id: Long, what: String): JSONObject? =
        foodJson(foodCall(ctx, "POST", "$FOOD_MARK_PATH/$id", JSONObject().put("what", what).toString()))

    /** DELETE /ingest/food/mark/{id}: отмена ошибочного касания. */
    suspend fun deleteMark(ctx: Context, id: Long): JSONObject? =
        foodJson(foodCall(ctx, "DELETE", "$FOOD_MARK_PATH/$id", null))

    /** GET /ingest/food/settings: тело для экрана настроек; null — сбой или старый сервер. */
    suspend fun fetchFoodSettings(ctx: Context): String? =
        foodCall(ctx, "GET", FOOD_SETTINGS_PATH, null)?.takeIf { it.contains("\"rules\"") }

    /** POST /ingest/food/settings: ответ сервера или null — вызывающий кладёт тело в FoodQueue. */
    suspend fun postFoodSettings(ctx: Context, body: String): JSONObject? =
        foodJson(foodCall(ctx, "POST", FOOD_SETTINGS_PATH, body))

    /** Досылка записи FoodQueue по её пути; true — запись закрыта (принята или отвергнута навсегда, [FoodQueue.settled]). */
    suspend fun replayFood(ctx: Context, item: FoodQueue.Item): Boolean =
        FoodQueue.settled(foodExchange(ctx, "POST", item.path, item.body)?.first)

    private fun foodJson(s: String?): JSONObject? = s?.let { runCatching { JSONObject(it) }.getOrNull() }

    /**
     * POST /ingest/applog: журнал приложения по кнопке в настройках (text/plain, токен как у
     * остальных). HTTP-код ответа; null — сервер не настроен или нет сети.
     */
    suspend fun postAppLog(ctx: Context, text: String): Int? = withContext(Dispatchers.IO) {
        val server = ServerPrefs.load(ctx) ?: return@withContext null
        val req = request(server, APPLOG_PATH)
            .post(text.toRequestBody("text/plain; charset=utf-8".toMediaType()))
            .build()
        try {
            client.newCall(req).execute().use { r ->
                if (!r.isSuccessful) AppLog.w(TAG, "applog KO: HTTP ${r.code} ${r.body?.string()?.take(200) ?: ""}")
                r.code
            }
        } catch (e: Exception) {
            AppLog.w(TAG, "applog exception: $e")
            null
        }
    }

    /** GET /ingest/alerts?since=<id>: тело без обрезки для AppAlert.parse; null — сбой или старый сервер. */
    suspend fun fetchAlerts(ctx: Context, since: Long): String? = withContext(Dispatchers.IO) {
        val server = ServerPrefs.load(ctx) ?: return@withContext null
        val req = request(server, "$ALERTS_PATH?since=$since").get().build()
        try {
            client.newCall(req).execute().use { r ->
                val body = r.body?.string() ?: ""
                if (r.isSuccessful && body.contains("\"alerts\"")) return@withContext body
                AppLog.w(TAG, "alerts KO: HTTP ${r.code} ${body.take(200)}")
                null
            }
        } catch (e: Exception) {
            AppLog.w(TAG, "alerts exception: $e")
            null
        }
    }

    /** GET /ingest/today; ответ, который разобрался, — в prefs `today_json`/`today_at`. null — сбой. */
    suspend fun fetchToday(ctx: Context): String? = today(ctx, refresh = false)

    /** POST /ingest/refresh: пересчёт ночи на сервере, затем тот же JSON. */
    suspend fun refreshToday(ctx: Context): String? = today(ctx, refresh = true)

    private suspend fun today(ctx: Context, refresh: Boolean): String? = withContext(Dispatchers.IO) {
        val server = ServerPrefs.load(ctx) ?: return@withContext null
        val b = request(server, if (refresh) Config.REFRESH_PATH else Config.TODAY_PATH)
        val req = (if (refresh) b.post(ByteArray(0).toRequestBody(null)) else b.get()).build()
        try {
            (if (refresh) slowClient else client).newCall(req).execute().use { r ->
                val body = r.body?.string() ?: ""
                if (r.isSuccessful && TodayParser.parse(body) != null) {
                    ctx.getSharedPreferences("oura", Context.MODE_PRIVATE).edit()
                        .putString("today_json", body)
                        .putLong("today_at", System.currentTimeMillis())
                        .putLong(SERVER_AT, System.currentTimeMillis())
                        .apply()
                    return@withContext body
                }
                AppLog.w(TAG, "today KO: HTTP ${r.code} ${body.take(200)}")
                null
            }
        } catch (e: Exception) {
            AppLog.w(TAG, "today exception: $e")
            null
        }
    }

    /** GET /ingest/stress?day= — стресс прошлого дня для стрелок ‹ ›; сбой — null. */
    suspend fun fetchStress(ctx: Context, day: String): Stress? = withContext(Dispatchers.IO) {
        val server = ServerPrefs.load(ctx) ?: return@withContext null
        val req = request(server, STRESS_PATH + java.net.URLEncoder.encode(day, "UTF-8")).get().build()
        try {
            client.newCall(req).execute().use { r ->
                val body = r.body?.string() ?: ""
                val st = if (r.isSuccessful) TodayParser.stressOf(body) else null
                if (st == null) AppLog.w(TAG, "stress $day KO: HTTP ${r.code} ${body.take(200)}")
                st
            }
        } catch (e: Exception) {
            AppLog.w(TAG, "stress exception: $e")
            null
        }
    }

    /**
     * MP3 комментария [id] в cacheDir (voice-<id>.mp3); уже скачанный — сразу.
     * Не MP3 / HTTP-ошибка / сбой сети — null, в кэше ничего не остаётся.
     */
    suspend fun fetchVoice(ctx: Context, id: Long): java.io.File? = withContext(Dispatchers.IO) {
        val dst = java.io.File(ctx.cacheDir, VoiceNotice.fileName(id))
        if (dst.length() > 0) return@withContext dst
        val part = java.io.File(ctx.cacheDir, VoiceNotice.fileName(id) + ".part")
        val server = ServerPrefs.load(ctx) ?: return@withContext null
        val req = request(server, Config.VOICE_PATH + id).get().build()
        try {
            client.newCall(req).execute().use { r ->
                val body = r.body
                if (!r.isSuccessful || body == null) {
                    AppLog.w(TAG, "voice $id KO: HTTP ${r.code}")
                    return@withContext null
                }
                var total = 0L
                var head = ByteArray(0)
                body.byteStream().use { inp ->
                    part.outputStream().use { out ->
                        val buf = ByteArray(16 * 1024)
                        while (true) {
                            val n = inp.read(buf)
                            if (n < 0) break
                            if (head.size < 3) head += buf.copyOf(minOf(n, 3 - head.size))
                            total += n
                            if (total > VoiceNotice.MAX_BYTES) throw java.io.IOException("response too large")
                            out.write(buf, 0, n)
                        }
                    }
                }
                if (total == 0L || !VoiceNotice.isMp3(head)) throw java.io.IOException("not an MP3")
                if (!part.renameTo(dst)) throw java.io.IOException("rename")
                dst
            }
        } catch (e: Exception) {
            AppLog.w(TAG, "voice $id exception: $e")
            part.delete()
            dst.delete()
            null
        }
    }

    /**
     * Трек «Восстановления» в filesDir/recovery: уже есть с нужным размером — сразу файл.
     * Качает в .part, проверяет размер и sha256, переименовывает; progress — 0..100.
     * Сбой — null, недокачанное удаляется.
     */
    suspend fun fetchTrack(ctx: Context, t: Track, progress: (Int) -> Unit): java.io.File? = withContext(Dispatchers.IO) {
        val dir = java.io.File(ctx.filesDir, Recovery.DIR).apply { mkdirs() }
        val dst = java.io.File(dir, Recovery.fileName(t))
        if (dst.length() == t.size) return@withContext dst
        val part = java.io.File(dir, Recovery.fileName(t) + ".part")
        val server = ServerPrefs.load(ctx) ?: return@withContext null
        val req = request(server, Config.RECOVERY_PATH + t.id).get().build()
        try {
            trackClient.newCall(req).execute().use { r ->
                val body = r.body
                if (!r.isSuccessful || body == null) {
                    AppLog.w(TAG, "recovery ${t.id} KO: HTTP ${r.code}")
                    return@withContext null
                }
                var total = 0L
                var last = -1
                body.byteStream().use { inp ->
                    part.outputStream().use { out ->
                        val buf = ByteArray(64 * 1024)
                        while (true) {
                            val n = inp.read(buf)
                            if (n < 0) break
                            total += n
                            if (total > t.size) throw java.io.IOException("larger than declared")
                            out.write(buf, 0, n)
                            val pct = (total * 100 / t.size).toInt()
                            if (pct != last) { last = pct; progress(pct) }
                        }
                    }
                }
                if (total != t.size) throw java.io.IOException("size $total ≠ ${t.size}")
                if (Recovery.sha256Hex(part) != t.sha256) throw java.io.IOException("sha256 mismatch")
                dst.delete()
                if (!part.renameTo(dst)) throw java.io.IOException("rename")
                dst
            }
        } catch (e: Exception) {
            AppLog.w(TAG, "recovery ${t.id} exception: $e")
            part.delete()
            null
        }
    }

    /**
     * Удалить из filesDir/recovery файлы, которых нет в списке треков (список пуст — не трогаем: сбой сервера).
     * keep — имена, которые сейчас нужны (идущие загрузки .part).
     */
    fun cleanTracks(ctx: Context, tracks: List<Track>, keep: Set<String> = emptySet()) {
        if (tracks.isEmpty()) return
        val dir = java.io.File(ctx.filesDir, Recovery.DIR)
        val names = dir.list()?.toList() ?: return
        for (n in Recovery.stale(names, tracks)) if (n !in keep) java.io.File(dir, n).delete()
    }

    private const val BATCH = 2000
    private const val MAX_LOTS = 40   // 80 000 événements par cycle au maximum

    suspend fun push(ctx: Context, eventsJson: String, cursor: Long): String = withContext(Dispatchers.IO) {
        val payload = JSONObject()
            .put("source", "phone")
            .put("serial", Config.RING_SERIAL)
            .put("cursor", cursor)
            .put("pushed_unix", System.currentTimeMillis() / 1000)
            .put("events", JSONArray(eventsJson))
            .toString()
        val server = ServerPrefs.load(ctx) ?: return@withContext NOT_CONFIGURED
        val req = request(server, Config.INGEST_PATH)
            .post(payload.toRequestBody("application/json".toMediaType()))
            .build()
        var lastErr = ""
        for (attempt in 1..2) {
            try {
                client.newCall(req).execute().use { r ->
                    val body = r.body?.string()?.take(300) ?: ""
                    // Le serveur répond {"inserted":N,...} : l'exiger évite de
                    // prendre une page intermédiaire quelconque pour un succès.
                    if (r.isSuccessful && body.contains("\"inserted\"")) {
                        AppLog.i(TAG, "push OK: $body")
                        return@withContext "push OK (HTTP ${r.code})"
                    }
                    lastErr = if (r.isSuccessful) {
                        "HTTP ${r.code} mais réponse inattendue (portail d'authentification ?)"
                    } else {
                        "HTTP ${r.code} $body"
                    }
                    AppLog.w(TAG, "push KO (tentative $attempt): $lastErr")
                }
            } catch (e: Exception) {
                lastErr = e.toString()
                AppLog.w(TAG, "push exception (tentative $attempt): $lastErr")
            }
            Thread.sleep(5000)
        }
        "push KO ($lastErr)"
    }
}
