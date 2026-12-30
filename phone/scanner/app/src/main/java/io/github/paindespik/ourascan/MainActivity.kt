package io.github.paindespik.ourascan

import android.Manifest
import android.annotation.SuppressLint
import android.app.Activity
import android.app.ActivityManager
import android.app.AppOpsManager
import android.app.NotificationManager
import android.bluetooth.BluetoothAdapter
import android.bluetooth.BluetoothManager
import android.content.ComponentName
import android.content.Intent
import android.content.SharedPreferences
import android.content.pm.PackageManager
import android.graphics.Color
import android.media.MediaPlayer
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.os.PowerManager
import android.os.Process
import android.view.Gravity
import android.provider.Settings
import android.widget.Button
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.SeekBar
import android.widget.TextView
import androidx.core.app.NotificationCompat
import androidx.core.view.ViewCompat
import androidx.core.view.WindowInsetsCompat
import androidx.work.BackoffPolicy
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.ExistingWorkPolicy
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import kotlinx.coroutines.runBlocking
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.concurrent.TimeUnit

/**
 * UI minimale : état de la dernière sync + boutons.
 *
 * - « Sync maintenant » : enfile un work one-shot.
 * - « Periodic 15 min » : (ré)enregistre le PeriodicWorkRequest unique — il est
 *   aussi armé automatiquement à l'ouverture de l'app.
 * - La clé 16 o (hex) doit être posée dans filesDir/ring.key.hex
 *   (adb install puis : run-as io.github.paindespik.ourascan sh -c 'cat > files/ring.key.hex').
 */
class MainActivity : Activity() {

    companion object {
        private const val TAB_TODAY = "today"
        private const val TAB_RECOVERY = "recovery"

        /** Периодический цикл и «сердцебиение»; общий для MainActivity и GlassActivity. */
        fun armWork(ctx: android.content.Context, policy: ExistingPeriodicWorkPolicy) {
            val req = PeriodicWorkRequestBuilder<OuraWorker>(Config.WORK_PERIOD_MIN, TimeUnit.MINUTES)
                // backoff borné : sans ça, des échecs répétés poussent le
                // prochain essai jusqu'à 5 h (exponentiel par défaut)
                .setBackoffCriteria(BackoffPolicy.LINEAR, 2, TimeUnit.MINUTES)
                .build()
            WorkManager.getInstance(ctx).enqueueUniquePeriodicWork(Config.WORK_NAME, policy, req)
            Heartbeat.schedule(ctx)
        }
    }

    private lateinit var statusView: TextView
    private lateinit var detailView: TextView
    private lateinit var checksSummary: TextView
    private lateinit var checksBox: LinearLayout
    private lateinit var todayBox: LinearLayout
    private lateinit var todayStatus: TextView
    private lateinit var btnRefresh: Button
    @Volatile private var refreshing = false
    // Стресс по дням: выбранный день (null — авто: сегодня или вчера), загруженный и его статус
    private var stressDay: String? = null
    private var stressSel: Stress? = null
    private var stressErr = false
    private var stressGen = 0

    // голос ассистента: один плеер на экран, состояние кнопок переживает перерисовку
    private var player: MediaPlayer? = null
    private var playerId = -1L
    private var wantedId = -1L
    private val voiceLoading = HashSet<Long>()
    private val voiceFailed = HashSet<Long>()
    private val voiceItems = LinkedHashMap<Long, Voice>()
    private val voiceButtons = HashMap<Long, Button>()
    // вкладка «Восстановление» (spec 2026-12-08-oura-recovery-tab-design)
    private lateinit var todayTab: LinearLayout
    private lateinit var recoveryTab: LinearLayout
    private lateinit var tabToday: Button
    private lateinit var tabRecovery: Button
    private var tab = TAB_TODAY
    private var resumed = false
    private var tracks: List<Track> = emptyList()
    private val trackLoading = HashMap<String, Int>()      // id → %
    private val loadingParts = HashSet<String>()           // имена .part идущих загрузок
    private val trackFailed = HashSet<String>()
    private val trackRows = HashMap<String, TrackRow>()
    private var dragging: String? = null
    private class TrackRow(val btn: Button, val seek: SeekBar, val time: TextView)
    private val ui = Handler(Looper.getMainLooper())
    private val ticker = object : Runnable {
        override fun run() {
            updateTracks()
            if (resumed && tab == TAB_RECOVERY) ui.postDelayed(this, 500)
        }
    }
    private val todayListener = SharedPreferences.OnSharedPreferenceChangeListener { _, key ->
        if (key == "today_at") runOnUiThread { if (!isFinishing && !isDestroyed) renderToday() }
    }
    private val fmt = SimpleDateFormat("dd/MM HH:mm:ss", Locale.FRANCE)
    private val logBuf = StringBuilder()

    private fun appendLog(msg: String) {
        logBuf.appendLine(msg)
        refreshStatus()
    }

    @SuppressLint("MissingPermission")
    override fun attachBaseContext(base: android.content.Context) = super.attachBaseContext(AppLang.wrap(base))

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)

        statusView = TextView(this)
        checksSummary = TextView(this).apply { setPadding(0, 0, 0, 8) }
        checksBox = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        todayBox = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        todayStatus = TextView(this).apply { setTextColor(0xFF757575.toInt()); setPadding(0, 8, 0, 0) }
        btnRefresh = Button(this).apply {
            text = L10n.t("m.refresh")
            setOnClickListener { refreshToday() }
        }
        detailView = TextView(this).apply {
            setPadding(0, 16, 0, 16)
            setTextIsSelectable(true)
        }
        val btnNow = Button(this).apply {
            text = L10n.t("m.sync_now")
            setOnClickListener {
                WorkManager.getInstance(this@MainActivity)
                    .enqueueUniqueWork(
                        "oura-sync-now",
                        androidx.work.ExistingWorkPolicy.REPLACE,
                        OneTimeWorkRequestBuilder<OuraWorker>().build()
                    )
                refreshStatus()
            }
        }
        val btnShare = Button(this).apply {
            text = L10n.t("m.share")
            setOnClickListener {
                val err = runCatching { DbShare.share(this@MainActivity) }
                    .getOrElse { L10n.t("m.error", it.message ?: "") }
                if (err != null) appendLog(err)
            }
        }
        val btnStop = Button(this).apply {
            text = L10n.t("m.stop_bg")
            setOnClickListener {
                WorkManager.getInstance(this@MainActivity).cancelAllWork()
                appendLog(L10n.t("m.bg_stopped"))
            }
        }
        val btnCeremony = Button(this).apply {
            text = L10n.t("m.pair")
            setOnClickListener {
                val req = OneTimeWorkRequestBuilder<OuraWorker>()
                    .setInputData(androidx.work.Data.Builder().putInt("ceremony", 1).build())
                    .build()
                WorkManager.getInstance(this@MainActivity)
                    .enqueueUniqueWork("oura-ceremony", ExistingWorkPolicy.REPLACE, req)
                refreshStatus()
            }
        }
        val btnServer = Button(this).apply {
            text = L10n.t("m.server")
            setOnClickListener { startActivity(android.content.Intent(this@MainActivity, ServerSettingsActivity::class.java)) }
        }
        val btnPeriodic = Button(this).apply {
            text = L10n.t("m.enable_bg")
            setOnClickListener {
                armWork(this@MainActivity, ExistingPeriodicWorkPolicy.UPDATE)
                appendLog(L10n.t("m.bg_enabled"))
            }
        }
        // ru: заголовок свой, без ActionBar — при targetSdk 35+ окно рисуется во весь экран,
        // и ActionBar накрывал первую строку статуса (07.12)
        val title = TextView(this).apply {
            text = L10n.t("m.tab_ring")
            textSize = 24f
            setPadding(0, 8, 0, 24)
        }
        tabToday = tabButton(L10n.t("m.tab_today")) { selectTab(TAB_TODAY) }
        tabRecovery = tabButton(L10n.t("m.tab_recovery")) { selectTab(TAB_RECOVERY) }
        val tabs = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            setPadding(0, 0, 0, 16)
            addView(tabToday)
            addView(tabRecovery)
        }
        recoveryTab = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        todayTab = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            addView(todayBox)
            addView(todayStatus)
            addView(btnRefresh)
            addView(statusView)
            addView(TextView(this@MainActivity).apply {
                text = L10n.t("m.tab_checks")
                textSize = 20f
                setPadding(0, 24, 0, 8)
            })
            addView(checksSummary)
            addView(checksBox)
            addView(detailView)
            addView(btnNow)
            addView(btnCeremony)
            addView(btnPeriodic)
            addView(btnServer)
            addView(btnShare)
            addView(btnStop)
        }
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(32, 32, 32, 32)
            addView(title)
            addView(tabs)
            addView(todayTab)
            addView(recoveryTab)
        }
        val scroll = ScrollView(this).apply {
            addView(root)
            clipToPadding = false
        }
        // ru: отступы под строку состояния, вырез камеры и панель навигации
        ViewCompat.setOnApplyWindowInsetsListener(scroll) { v, insets ->
            val bars = insets.getInsets(
                WindowInsetsCompat.Type.systemBars() or WindowInsetsCompat.Type.displayCutout())
            v.setPadding(bars.left, bars.top, bars.right, bars.bottom)
            WindowInsetsCompat.CONSUMED
        }
        setContentView(scroll)
        selectTab(getSharedPreferences("oura", MODE_PRIVATE).getString("tab", TAB_TODAY) ?: TAB_TODAY)

        ensurePermissions()
        // Cycle périodique armé dès l'ouverture (KEEP : ne replanifie pas un
        // cycle existant) — une réinstallation n'exige plus de toucher le bouton.
        // Le battement se réarme tout seul à chaque déclenchement ; on le
        // (re)pose aussi par sécurité.
        armWork(this@MainActivity, ExistingPeriodicWorkPolicy.KEEP)
        refreshStatus()
    }

    override fun onResume() {
        super.onResume()
        Pusher.recordStepsAsync(this)   // шагомер читается только при открытом окне
        HealthWeight.syncAsync(this)    // вес Picooc: без фонового разрешения Health Connect отдаёт его только сейчас
        resumed = true
        getSharedPreferences("oura", MODE_PRIVATE).registerOnSharedPreferenceChangeListener(todayListener)
        renderToday()
        refreshStatus()
        refreshChecks()
        startTicker()
    }

    override fun onStop() {
        player?.let { if (it.isPlaying) it.pause() }
        updateVoiceButtons()
        super.onStop()
    }

    override fun onDestroy() {
        stopVoice()
        super.onDestroy()
    }

    override fun onPause() {
        resumed = false
        ui.removeCallbacks(ticker)
        getSharedPreferences("oura", MODE_PRIVATE).unregisterOnSharedPreferenceChangeListener(todayListener)
        super.onPause()
    }

    // ---- ru: экран «Сегодня» (spec 2026-12-08-oura-app-today-design) ----

    private fun header(t: String) = TextView(this).apply {
        text = t
        textSize = 18f
        setPadding(0, 20, 0, 4)
    }

    /** Строка событий под графиком (glass12): «Пробуждения: …», «Стресс: …»; событий нет — ничего. */
    private fun eventsUnder(v: ChartView) {
        val ev = v.eventsLine()
        if (ev.isNotEmpty()) todayBox.addView(lines(ev).apply { textSize = 12f; setTextColor(0xFF757575.toInt()) })
    }

    private fun lines(ls: List<String>) = TextView(this).apply {
        text = ls.joinToString("\n")
        textSize = 15f
        setLineSpacing(0f, 1.15f)
    }

    /** Рисует последнюю копию из prefs; нет копии или она битая — «нет данных». */
    private fun renderToday() {
        val prefs = getSharedPreferences("oura", MODE_PRIVATE)
        val at = prefs.getLong("today_at", 0L)
        val t = prefs.getString("today_json", null)?.let { TodayParser.parse(it) }
        renderRecovery(t?.recovery ?: emptyList())
        todayBox.removeAllViews()
        val upd = TodayText.updated(if (t == null) 0L else at, System.currentTimeMillis())
        todayStatus.text = if (refreshing) L10n.t("m.refreshing") else upd
        if (t == null) {
            todayBox.addView(lines(listOf(L10n.t("m.today_none"))))
            return
        }
        if (t.illnessAlert && !t.illnessText.isNullOrBlank()) {
            todayBox.addView(TextView(this).apply {
                text = t.illnessText
                textSize = 15f
                setTextColor(Color.WHITE)
                setBackgroundColor(0xFFC62828.toInt())
                setPadding(24, 16, 24, 16)
            })
        }
        t.scores?.let { todayBox.addView(lines(TodayText.scores(it)).apply { textSize = 17f; setPadding(0, 8, 0, 0) }) }
        renderVoice(t.voice)
        todayBox.addView(header(L10n.t("sleep")))
        val s = t.sleep
        if (s == null) todayBox.addView(lines(listOf(L10n.t("m.no_night"))))
        else {
            todayBox.addView(lines(TodayText.sleep(s)))
            if (s.hypStages.isNotEmpty()) {
                val hv = HypnogramView(this).apply { set(s) }
                todayBox.addView(hv)
                eventsUnder(hv)
            }
        }
        t.stress?.hrLast?.let { todayBox.addView(lines(listOf(L10n.t("c.hr_now", it.bpm, hm(it.t))))) }
        t.vitals?.let { todayBox.addView(lines(TodayText.vitals(it))) }
        t.plan?.let { p -> TodayText.plan(p).takeIf { it.isNotEmpty() }?.let {
            todayBox.addView(header(L10n.t("m.plan"))); todayBox.addView(lines(it)) } }
        todayBox.addView(header(L10n.t("c.stress")))
        val sd = stressDay
        val shown = if (sd == null) StressDays.pick(t) else StressDays.local(t, sd) ?: stressSel?.takeIf { it.day == sd }
        val day = sd ?: shown?.day?.takeIf { it.isNotEmpty() }
        if (day != null) todayBox.addView(stressNav(day, t.day))
        val note = when {
            shown != null -> TodayText.stress(shown)
            sd != null && stressErr -> L10n.t("sd.failed")
            sd != null -> L10n.t("sd.loading")
            else -> TodayText.stress(null)
        }
        todayBox.addView(lines(listOf(note)))
        shown?.takeIf { StressDays.usable(it) }?.let { st ->
            val sv = StressView(this).apply { set(st) }
            todayBox.addView(sv)
            eventsUnder(sv)
            todayBox.addView(lines(listOf(L10n.t("glass.stress_legend")))
                .apply { textSize = 12f; setTextColor(0xFF757575.toInt()) })
        }
        todayBox.addView(header(L10n.t("m.activity")))
        TodayText.activityPoints(t.activity)?.let {
            todayBox.addView(lines(listOf(it)).apply { textSize = 17f })
        }
        t.activity?.week?.let { todayBox.addView(ActWeekView(this).apply { set(it) }) }
        todayBox.addView(lines(listOfNotNull(TodayText.activity(t.activity), TodayText.battery(t.battery))))
        t.activity?.segments?.takeIf { it.isNotEmpty() }?.let { segs ->
            todayBox.addView(header(L10n.t("m.segments")))
            todayBox.addView(ActivitySegmentsView(this, segs) { start, kind -> labelSegment(start, kind) })
        }
        if (t.week.isNotEmpty()) {
            todayBox.addView(header(L10n.t("glass.week_sleep")))
            todayBox.addView(WeekView(this).apply { set(t.week, t.weekNormMin) })
        }
    }

    /** Ряд «‹  Вчера, 11.12  ›»: стрелка недоступна — тусклая и не нажимается. */
    private fun stressNav(day: String, today: String) = LinearLayout(this).apply {
        orientation = LinearLayout.HORIZONTAL
        gravity = Gravity.CENTER_VERTICAL
        fun arrow(glyph: String, to: String?) = Button(this@MainActivity).apply {
            text = glyph
            textSize = 20f
            isEnabled = to != null
            alpha = if (to != null) 1f else 0.3f
            setOnClickListener { to?.let { stressGo(it) } }
        }
        addView(arrow("‹", StressDays.prev(day, today)))
        addView(TextView(this@MainActivity).apply {
            text = StressDays.label(day, today)
            textSize = 15f
            gravity = Gravity.CENTER
        }, LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f))
        addView(arrow("›", StressDays.next(day, today)))
    }

    /** Переход к дню стресса: день из today — сразу; иначе GET /ingest/stress?day=, «загружаю…» до ответа. */
    private fun stressGo(day: String) {
        val t = getSharedPreferences("oura", MODE_PRIVATE).getString("today_json", null)?.let { TodayParser.parse(it) }
        val gen = ++stressGen
        stressDay = day
        stressErr = false
        if (StressDays.local(t, day) != null || stressSel?.day == day) {
            renderToday()
            return
        }
        renderToday()
        val app = applicationContext
        Thread {
            val st = runCatching { runBlocking { Pusher.fetchStress(app, day) } }.getOrNull()
            runOnUiThread {
                if (isFinishing || isDestroyed || gen != stressGen) return@runOnUiThread
                if (st != null) stressSel = st else stressErr = true
                renderToday()
            }
        }.start()
    }

    /** Метка отрезка: POST, затем свежий today — отрезок перерисуется уже с меткой. */
    private fun labelSegment(start: Long, kind: String) {
        val app = applicationContext
        todayStatus.text = L10n.t("m.refreshing")
        Thread {
            val ok = runCatching { runBlocking { Pusher.postLabel(app, start, kind) } }.getOrDefault(false)
            if (ok) runCatching { runBlocking { Pusher.refreshToday(app) } }
            runOnUiThread {
                if (isFinishing || isDestroyed) return@runOnUiThread
                renderToday()
                if (!ok) todayStatus.text = L10n.t("m.label_failed")
            }
        }.start()
    }

    /** Блок «Послушать ассистента»: кнопка на комментарий; MP3 из кэша, которых нет в списке, удаляются. */
    private fun renderVoice(list: List<Voice>) {
        voiceItems.clear()
        voiceButtons.clear()
        list.forEach { voiceItems[it.id] = it }
        val busy = voiceLoading.map { VoiceNotice.fileName(it) + ".part" }.toSet()
        VoiceNotice.stale(cacheDir.list()?.toList() ?: emptyList(), list)
            .filter { it !in busy }
            .forEach { java.io.File(cacheDir, it).delete() }
        if (list.isEmpty()) return
        todayBox.addView(header(L10n.t("m.listen")))
        for (v in list) {
            val b = Button(this).apply {
                isAllCaps = false
                gravity = Gravity.START or Gravity.CENTER_VERTICAL
                setOnClickListener { onVoice(v.id) }
            }
            voiceButtons[v.id] = b
            todayBox.addView(b)
        }
        updateVoiceButtons()
    }

    private fun updateVoiceButtons() {
        for ((id, b) in voiceButtons) {
            val label = voiceItems[id]?.let { TodayText.voiceLabel(it) } ?: continue
            b.text = when {
                id in voiceLoading -> L10n.t("c.loading") + label
                id == playerId && player?.isPlaying == true -> "❚❚  $label"
                id in voiceFailed -> L10n.t("c.failed") + label
                else -> "▶  $label"
            }
        }
    }

    /** Нажатие: та же кнопка — пауза/продолжение; другая — остановить первую, скачать и играть. */
    private fun onVoice(id: Long) {
        val p = player
        if (p != null && playerId == id) {
            runCatching {
                if (p.isPlaying) p.pause()
                else { RecoveryPlayerService.send(this, RecoveryPlayerService.ACTION_PAUSE); p.start() }
            }
            updateVoiceButtons()
            return
        }
        stopVoice()
        wantedId = id
        voiceFailed.remove(id)
        if (id in voiceLoading) { updateVoiceButtons(); return }
        voiceLoading.add(id)
        updateVoiceButtons()
        val app = applicationContext
        Thread {
            val f = runCatching { runBlocking { Pusher.fetchVoice(app, id) } }.getOrNull()
            runOnUiThread {
                voiceLoading.remove(id)
                if (isFinishing || isDestroyed) return@runOnUiThread
                if (f == null) voiceFailed.add(id)
                else if (wantedId == id) playVoice(id, f)
                updateVoiceButtons()
            }
        }.start()
    }

    private fun playVoice(id: Long, f: java.io.File) {
        stopVoice()
        val mp = MediaPlayer()
        try {
            mp.setDataSource(f.path)
            mp.setOnCompletionListener { stopVoice(); updateVoiceButtons() }
            mp.prepare()
            RecoveryPlayerService.send(this, RecoveryPlayerService.ACTION_PAUSE)
            mp.start()
            player = mp
            playerId = id
            val pr = getSharedPreferences("oura", MODE_PRIVATE)   // пузырь «Самочувствие» на стекле — прослушано (glass16)
            if (id > pr.getLong("voice_heard", 0L)) pr.edit().putLong("voice_heard", id).apply()
        } catch (e: Exception) {
            mp.release()
            f.delete()
            voiceFailed.add(id)
        }
    }

    private fun stopVoice() {
        player?.let { runCatching { it.stop() }; it.release() }
        player = null
        playerId = -1L
    }

    // ---- ru: вкладка «Восстановление» ----

    private fun tabButton(label: String, onClick: () -> Unit) = Button(this).apply {
        text = label
        isAllCaps = false
        layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
        setOnClickListener { onClick() }
    }

    private fun selectTab(t: String) {
        tab = if (t == TAB_RECOVERY) TAB_RECOVERY else TAB_TODAY
        getSharedPreferences("oura", MODE_PRIVATE).edit().putString("tab", tab).apply()
        val rec = tab == TAB_RECOVERY
        todayTab.visibility = if (rec) android.view.View.GONE else android.view.View.VISIBLE
        recoveryTab.visibility = if (rec) android.view.View.VISIBLE else android.view.View.GONE
        tabToday.alpha = if (rec) 0.5f else 1f
        tabRecovery.alpha = if (rec) 1f else 0.5f
        startTicker()
    }

    private fun startTicker() {
        ui.removeCallbacks(ticker)
        if (resumed && tab == TAB_RECOVERY) ui.post(ticker)
    }

    private fun trackFile(t: Track) = java.io.File(java.io.File(filesDir, Recovery.DIR), Recovery.fileName(t))

    private fun downloaded(t: Track) = trackFile(t).length() == t.size

    /** Карточки треков; файлы, которых нет в списке, удаляются (кроме идущих загрузок). */
    private fun renderRecovery(list: List<Track>) {
        tracks = list
        recoveryTab.removeAllViews()
        trackRows.clear()
        recoveryTab.addView(lines(listOf(L10n.t("m.nidra_about")))
            .apply { textSize = 13f; setTextColor(0xFF757575.toInt()) })
        if (list.isEmpty()) {
            recoveryTab.addView(lines(listOf(L10n.t("m.no_tracks"))).apply { setPadding(0, 16, 0, 0) })
            return
        }
        runCatching { Pusher.cleanTracks(this, list, loadingParts.toSet()) }
        for (t in list) {
            recoveryTab.addView(header(t.title))
            if (t.subtitle.isNotBlank()) recoveryTab.addView(lines(listOf(t.subtitle)).apply { setTextColor(0xFF757575.toInt()) })
            val btn = Button(this).apply {
                isAllCaps = false
                setOnClickListener { onTrack(t) }
            }
            val time = TextView(this).apply { textSize = 13f; setTextColor(0xFF757575.toInt()) }
            val seek = SeekBar(this).apply {
                setPadding(0, 8, 0, 8)
                setOnSeekBarChangeListener(object : SeekBar.OnSeekBarChangeListener {
                    override fun onProgressChanged(sb: SeekBar, v: Int, fromUser: Boolean) {
                        if (fromUser) time.text = "${Recovery.clock(v)} / ${Recovery.clock(sb.max)}"
                    }
                    override fun onStartTrackingTouch(sb: SeekBar) { dragging = t.id }
                    override fun onStopTrackingTouch(sb: SeekBar) {
                        dragging = null
                        onSeek(t, sb.progress)
                    }
                })
            }
            recoveryTab.addView(btn)
            recoveryTab.addView(seek)
            recoveryTab.addView(time)
            trackRows[t.id] = TrackRow(btn, seek, time)
        }
        updateTracks()
    }

    /** Кнопки и ползунки по состоянию плеера (опрос раз в 500 мс, пока открыта вкладка). */
    private fun updateTracks() {
        val snap = RecoveryPlayerService.snapshot()
        for (t in tracks) {
            val row = trackRows[t.id] ?: continue
            val here = snap?.takeIf { it.id == t.id }
            val dur = here?.durMs?.takeIf { it > 0 } ?: (t.durationS * 1000).toInt()
            val pos = here?.posMs ?: Recovery.resumeAt(RecoveryPlayerService.savedPos(this, t.id), dur)
            val have = here != null || downloaded(t)
            row.btn.text = when {
                t.id in trackLoading -> L10n.t("tr.loading", trackLoading[t.id] ?: 0)
                here?.playing == true -> L10n.t("tr.pause")
                here != null -> L10n.t("tr.resume")
                !have && t.id in trackFailed -> L10n.t("tr.failed")
                !have -> L10n.t("tr.download", Recovery.sizeMb(t.size))
                pos > 0 -> L10n.t("tr.resume_from", Recovery.clock(pos))
                else -> L10n.t("tr.listen")
            }
            row.seek.isEnabled = have
            row.seek.max = dur.coerceAtLeast(1)
            if (dragging != t.id) {
                row.seek.progress = pos
                row.time.text = "${Recovery.clock(pos)} / ${Recovery.clock(dur)}"
            }
        }
    }

    /** Нажатие: играющий трек — пауза/продолжение; скачанный — играть; нет файла — скачать. */
    private fun onTrack(t: Track) {
        if (RecoveryPlayerService.snapshot()?.id == t.id) {
            RecoveryPlayerService.send(this, RecoveryPlayerService.ACTION_TOGGLE)
            ui.postDelayed({ updateTracks() }, 200)
            return
        }
        if (t.id in trackLoading) return
        if (downloaded(t)) {
            stopVoice()
            updateVoiceButtons()
            RecoveryPlayerService.play(this, t, trackFile(t))
            ui.postDelayed({ updateTracks() }, 300)
            return
        }
        val part = Recovery.fileName(t) + ".part"
        trackFailed.remove(t.id)
        trackLoading[t.id] = 0
        loadingParts.add(part)
        updateTracks()
        val app = applicationContext
        Thread {
            val f = runCatching {
                runBlocking {
                    Pusher.fetchTrack(app, t) { pct ->
                        runOnUiThread { if (t.id in trackLoading) { trackLoading[t.id] = pct; updateTracks() } }
                    }
                }
            }.getOrNull()
            runOnUiThread {
                trackLoading.remove(t.id)
                loadingParts.remove(part)
                if (f == null) trackFailed.add(t.id)
                if (!isFinishing && !isDestroyed) updateTracks()
            }
        }.start()
    }

    /** Ползунок: играющий трек — перемотка; скачанный, но не играющий — новое место старта. */
    private fun onSeek(t: Track, ms: Int) {
        if (RecoveryPlayerService.snapshot()?.id == t.id)
            RecoveryPlayerService.send(this, RecoveryPlayerService.ACTION_SEEK, ms)
        else if (downloaded(t)) RecoveryPlayerService.savePos(this, t.id, ms)
        ui.postDelayed({ updateTracks() }, 200)
    }

    /** Кнопка: сначала синхронизация кольца (ждём до 4 мин), затем пересчёт на сервере и новая копия. */
    private fun refreshToday() {
        if (refreshing) return
        refreshing = true
        btnRefresh.isEnabled = false
        todayStatus.text = L10n.t("m.refreshing")
        val app = applicationContext
        Thread {
            val wm = WorkManager.getInstance(app)
            val req = OneTimeWorkRequestBuilder<OuraWorker>().build()
            wm.enqueueUniqueWork("oura-sync-now", ExistingWorkPolicy.REPLACE, req)
            val deadline = System.currentTimeMillis() + 4 * 60_000L
            while (System.currentTimeMillis() < deadline) {
                val st = runCatching { wm.getWorkInfoById(req.id).get(5, TimeUnit.SECONDS)?.state }.getOrNull()
                if (st != null && st.isFinished) break
                Thread.sleep(2000)
            }
            val json = runCatching { runBlocking { Pusher.refreshToday(app) } }.getOrNull()
            val ok = json != null
            runCatching { VoiceAlert.check(app, json) }
            runOnUiThread {
                refreshing = false
                if (isFinishing || isDestroyed) return@runOnUiThread
                btnRefresh.isEnabled = true
                renderToday()
                if (!ok) todayStatus.text = todayStatus.text.toString() + L10n.t("sync.server_silent")
                refreshStatus()
            }
        }.start()
    }

    private fun ensurePermissions() {
        val needed = mutableListOf<String>()
        if (checkSelfPermission(Manifest.permission.BLUETOOTH_SCAN) != PackageManager.PERMISSION_GRANTED)
            needed.add(Manifest.permission.BLUETOOTH_SCAN)
        if (checkSelfPermission(Manifest.permission.BLUETOOTH_CONNECT) != PackageManager.PERMISSION_GRANTED)
            needed.add(Manifest.permission.BLUETOOTH_CONNECT)
        if (checkSelfPermission(Manifest.permission.ACTIVITY_RECOGNITION) != PackageManager.PERMISSION_GRANTED)
            needed.add(Manifest.permission.ACTIVITY_RECOGNITION)   // шагомер телефона
        if (Build.VERSION.SDK_INT >= 33 &&
            checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
        ) {
            needed.add(Manifest.permission.POST_NOTIFICATIONS)
        }
        if (needed.isNotEmpty()) {
            markAsked(needed)
            requestPermissions(needed.toTypedArray(), 1)
        }
    }

    override fun onRequestPermissionsResult(requestCode: Int, permissions: Array<out String>, grantResults: IntArray) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        refreshChecks()
    }

    // ---- ru: экран проверки ----

    private fun granted(p: String) = checkSelfPermission(p) == PackageManager.PERMISSION_GRANTED

    private fun markAsked(perms: List<String>) {
        val e = getSharedPreferences("oura", MODE_PRIVATE).edit()
        perms.forEach { e.putBoolean("asked_$it", true) }
        e.apply()
    }

    /** Системный запрос; если пользователь уже дважды отказал («больше не спрашивать») — экран приложения. */
    private fun requestRuntime(perms: List<String>) {
        val missing = perms.filter { !granted(it) }
        if (missing.isEmpty()) return refreshChecks()
        val prefs = getSharedPreferences("oura", MODE_PRIVATE)
        val blocked = missing.any { prefs.getBoolean("asked_$it", false) && !shouldShowRequestPermissionRationale(it) }
        if (blocked) return openAppDetails()
        markAsked(missing)
        requestPermissions(missing.toTypedArray(), 2)
    }

    private fun open(intent: Intent, fallback: Intent? = null) {
        runCatching { startActivity(intent) }.onFailure {
            if (fallback != null) runCatching { startActivity(fallback) }
                .onFailure { e -> appendLog(L10n.t("m.open_failed", e.message ?: "")) }
            else appendLog(L10n.t("m.open_failed", it.message ?: ""))
        }
    }

    private fun appDetails() = Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.parse("package:$packageName"))
    private fun openAppDetails() = open(appDetails())

    private val vendor get() = Checks.vendorOf(Build.MANUFACTURER)

    /** Первое окно, которое открылось; иначе — карточка приложения. */
    private fun openFirst(vararg intents: Intent) {
        for (it in intents) if (runCatching { startActivity(it) }.isSuccess) return
        openAppDetails()
    }

    private fun comp(pkg: String, cls: String) = Intent().setComponent(ComponentName(pkg, cls))

    /** MIUI: скрытая операция 10008 «автозапуск»; 0 — разрешён, 1 — запрещён, иначе не знаем. */
    private fun miuiAutostart(): Boolean? = runCatching {
        val ops = getSystemService(AppOpsManager::class.java)
        val m = AppOpsManager::class.java.getMethod("checkOpNoThrow",
            Int::class.javaPrimitiveType, Int::class.javaPrimitiveType, String::class.java)
        when (m.invoke(ops, 10008, Process.myUid(), packageName) as Int) {
            AppOpsManager.MODE_ALLOWED -> true
            AppOpsManager.MODE_IGNORED -> false
            else -> null
        }
    }.getOrNull()

    private fun usageAccess(): Boolean {
        val ops = getSystemService(AppOpsManager::class.java)
        val mode = ops.unsafeCheckOpNoThrow(AppOpsManager.OPSTR_GET_USAGE_STATS, Process.myUid(), packageName)
        return if (mode == AppOpsManager.MODE_DEFAULT) granted(Manifest.permission.PACKAGE_USAGE_STATS)
        else mode == AppOpsManager.MODE_ALLOWED
    }

    @SuppressLint("MissingPermission")
    private fun gather(syncState: String?, nextMs: Long?): Checks.Inputs {
        val btPerms = granted(Manifest.permission.BLUETOOTH_SCAN) && granted(Manifest.permission.BLUETOOTH_CONNECT)
        val btOn = runCatching { getSystemService(BluetoothManager::class.java).adapter?.isEnabled == true }
            .getOrDefault(false)
        val notif = (Build.VERSION.SDK_INT < 33 || granted(Manifest.permission.POST_NOTIFICATIONS)) &&
            getSystemService(NotificationManager::class.java).areNotificationsEnabled()
        return Checks.Inputs(
            btPerms = btPerms,
            btOn = btOn,
            notifications = notif,
            batteryUnrestricted = getSystemService(PowerManager::class.java).isIgnoringBatteryOptimizations(packageName),
            backgroundRestricted = getSystemService(ActivityManager::class.java).isBackgroundRestricted,
            usageAccess = runCatching { usageAccess() }.getOrDefault(false),
            vendor = vendor,
            autostart = if (vendor == Checks.Vendor.XIAOMI) miuiAutostart() else null,
            syncState = syncState,
            nextRunMs = nextMs,
            nowMs = System.currentTimeMillis(),
        )
    }

    /** WorkInfo читается в фоне (get() блокирует), рисуем в главном потоке. */
    private fun refreshChecks() {
        Thread {
            val infos = runCatching {
                WorkManager.getInstance(this).getWorkInfosForUniqueWork(Config.WORK_NAME).get(3, TimeUnit.SECONDS)
            }.getOrNull().orEmpty()
            val wi = infos.firstOrNull { !it.state.isFinished } ?: infos.firstOrNull()
            val state = wi?.state?.name
            val next = wi?.nextScheduleTimeMillis
            runOnUiThread { if (!isFinishing && !isDestroyed) renderChecks(gather(state, next)) }
        }.start()
    }

    private fun renderChecks(inputs: Checks.Inputs) {
        val items = Checks.items(inputs)
        checksSummary.text = Checks.summary(items)
        checksBox.removeAllViews()
        val hm = SimpleDateFormat("HH:mm", Locale.ROOT)
        for (it in items) {
            val mark = when (it.state) { Checks.State.OK -> "✓"; Checks.State.OFF -> "✗"; Checks.State.UNKNOWN -> "?" }
            var note = it.note
            if (it.id == Checks.Id.SYNC && inputs.nextRunMs != null && inputs.nextRunMs != Long.MAX_VALUE)
                note += " (${hm.format(Date(inputs.nextRunMs))})"
            val label = TextView(this).apply {
                text = "$mark ${it.title}" + if (note.isNotBlank()) "\n   $note" else ""
                setTextColor(when (it.state) {
                    Checks.State.OK -> 0xFF2E7D32.toInt()
                    Checks.State.OFF -> 0xFFC62828.toInt()
                    Checks.State.UNKNOWN -> 0xFFE65100.toInt()
                })
                layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
            }
            val row = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
                setPadding(0, 4, 0, 4)
                addView(label)
            }
            if (it.state != Checks.State.OK) {
                val id = it.id
                row.addView(Button(this).apply {
                    text = if (it.state == Checks.State.UNKNOWN) L10n.t("m.open") else L10n.t("m.enable")
                    setOnClickListener { fix(id, inputs) }
                })
            }
            checksBox.addView(row)
        }
    }

    @SuppressLint("MissingPermission", "BatteryLife")
    private fun fix(id: Checks.Id, i: Checks.Inputs) {
        val bt = listOf(Manifest.permission.BLUETOOTH_SCAN, Manifest.permission.BLUETOOTH_CONNECT)
        when (id) {
            Checks.Id.BT_PERM -> requestRuntime(bt)
            Checks.Id.BT_ON ->
                if (!i.btPerms) requestRuntime(bt)
                else open(Intent(BluetoothAdapter.ACTION_REQUEST_ENABLE), Intent(Settings.ACTION_BLUETOOTH_SETTINGS))
            Checks.Id.NOTIF ->
                if (Build.VERSION.SDK_INT >= 33 && !granted(Manifest.permission.POST_NOTIFICATIONS))
                    requestRuntime(listOf(Manifest.permission.POST_NOTIFICATIONS))
                else open(Intent(Settings.ACTION_APP_NOTIFICATION_SETTINGS)
                    .putExtra(Settings.EXTRA_APP_PACKAGE, packageName), appDetails())
            Checks.Id.BATTERY -> open(Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS,
                Uri.parse("package:$packageName")), appDetails())
            Checks.Id.BACKGROUND -> openAppDetails()
            Checks.Id.USAGE -> open(Intent(Settings.ACTION_USAGE_ACCESS_SETTINGS), appDetails())
            Checks.Id.AUTOSTART -> when (i.vendor) {
                Checks.Vendor.VIVO -> openFirst(
                    comp("com.vivo.permissionmanager", "com.vivo.permissionmanager.activity.BgStartUpManagerActivity"),
                    comp("com.iqoo.secure", "com.iqoo.secure.ui.phoneoptimize.BgStartUpManager"),
                    comp("com.iqoo.secure", "com.iqoo.secure.ui.phoneoptimize.AddWhiteListActivity"),
                    comp("com.iqoo.secure", "com.iqoo.secure.MainActivity"))
                else -> openFirst(comp("com.miui.securitycenter",
                    "com.miui.permcenter.autostart.AutoStartManagementActivity"))
            }
            Checks.Id.VENDOR_POWER -> openFirst(
                comp("com.vivo.abe", "com.vivo.applicationbehaviorengine.ui.ExcessivePowerManagerActivity"),
                comp("com.iqoo.powersaving", "com.iqoo.powersaving.PowerSavingManagerActivity"),
                Intent(Intent.ACTION_POWER_USAGE_SUMMARY))
            Checks.Id.SYNC -> {
                armWork(this@MainActivity, ExistingPeriodicWorkPolicy.UPDATE)
                appendLog(L10n.t("m.bg_enabled"))
                refreshChecks()
            }
        }
    }

    private fun refreshStatus() {
        val prefs = getSharedPreferences("oura", MODE_PRIVATE)
        val state = prefs.getString("last_state", null) ?: L10n.t("m.never")
        val detail = prefs.getString("last_detail", "") ?: ""
        val push = prefs.getString("last_push", "") ?: ""
        val unix = prefs.getLong("last_unix", 0)
        val whenTxt = if (unix > 0) " — ${fmt.format(Date(unix * 1000))}" else ""
        statusView.text = L10n.t("m.last_sync", state, whenTxt)
        val keyFile = java.io.File(filesDir, Config.KEY_FILE)
        val keyTxt = if (keyFile.exists()) L10n.t("m.key_yes", keyFile.length()) else L10n.t("m.key_no")
        val dbFile = java.io.File(filesDir, Config.DB_FILE)
        val dbTxt = if (dbFile.exists()) L10n.t("m.db_kb", dbFile.length() / 1024) else L10n.t("m.db_none")
        detailView.text = buildString {
            if (logBuf.isNotEmpty()) {
                append(logBuf)
                appendLine()
            }
            appendLine(L10n.t("m.detail", detail))
            if (push.isNotBlank()) appendLine("push   : $push")
            appendLine(L10n.t("m.key", keyTxt))
            appendLine(L10n.t("m.db", dbTxt))
        }
    }
}
