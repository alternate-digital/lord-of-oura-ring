package io.github.paindespik.ourascan

import android.app.Activity
import android.Manifest
import android.app.TimePickerDialog
import android.content.Context
import android.graphics.Color
import android.content.pm.PackageManager
import android.graphics.Typeface
import android.media.AudioFormat
import android.media.AudioRecord
import android.media.MediaRecorder
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.text.InputFilter
import android.view.Gravity
import android.view.View
import android.view.WindowInsets
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast
import kotlinx.coroutines.runBlocking
import java.io.ByteArrayOutputStream

/**
 * Анкета вечернего дневника: кофеин, медитация, нагрузка мыслями, алкоголь,
 * поздний ужин, тренировка, прогулка и «что ещё». Сохранить → POST /ingest/diary;
 * без сети ответ лежит в prefs diary_pending и уходит со следующим циклом воркера.
 * Неотвеченный вопрос не отправляется (сервер не принимает пустые значения).
 * «Что ещё» можно надиктовать: PCM 16 кГц → POST /ingest/dictate → текст в поле.
 * Поле не прячется под клавиатурой: при targetSdk 36 окно edge-to-edge и adjustResize не
 * сжимает его — нижний отступ ScrollView берётся из insets клавиатуры.
 */
class DiaryActivity : Activity() {
    private val prefs by lazy { getSharedPreferences("oura", Context.MODE_PRIVATE) }
    private lateinit var day: String
    private val answers = mutableMapOf<String, String>()
    private val groups = mutableMapOf<String, List<Pair<Button, String>>>()
    private val chips = linkedSetOf<String>()
    private var chipButtons = listOf<Pair<Button, String>>()
    private lateinit var chipsBox: LinearLayout
    private lateinit var caffeineBtn: Button
    private lateinit var caffeineNoneBtn: Button
    private lateinit var workoutTimeBtn: Button
    private lateinit var note: EditText
    private lateinit var micBtn: Button
    private lateinit var scroll: ScrollView
    private val ui = Handler(Looper.getMainLooper())
    @Volatile private var recording = false
    private var recStart = 0L
    private var busy = false

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        day = Diary.dayFor(System.currentTimeMillis())
        val today = prefs.getString("today_json", null)?.let { TodayParser.parse(it) }
        today?.diary?.takeIf { it.day == day }?.let {
            answers.putAll(it.factors - "trigger")
            it.factors["trigger"]?.split(", ")?.filter { c -> c.isNotBlank() }?.let { c -> chips.addAll(c) }
        }

        val col = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(20), dp(24), dp(20), dp(24))
        }
        col.addView(text(L10n.t("d.title", "${day.substring(8, 10)}.${day.substring(5, 7)}"), 22f, bold = true))
        today?.food?.streak?.current?.takeIf { it > 0 }?.let {
            col.addView(text(L10n.t("d.streak", it), 15f, color = 0xFFB0B8D0.toInt()))
        }
        col.addView(text(L10n.t("d.sub"), 14f, color = 0xFFB0B8D0.toInt()))

        col.addView(label(L10n.t("d.caffeine")))
        val cRow = row()
        caffeineBtn = button("") { pickTime("caffeine_last") { refresh() } }
        caffeineNoneBtn = button(L10n.t("d.none")) {
            val v = Diary.toggleNone(answers["caffeine_last"])
            if (v == null) answers.remove("caffeine_last") else answers["caffeine_last"] = v
            refresh()
        }
        cRow.addView(caffeineNoneBtn, weight())
        cRow.addView(caffeineBtn, weight())
        col.addView(cRow)

        choice(col, L10n.t("d.meditation"), "meditation", listOf(L10n.t("d.no") to "0", L10n.t("d.yes") to "1"))
        choice(col, L10n.t("d.mind_load"), "mind_load", (1..5).map { "$it" to "$it" })
        choice(col, L10n.t("d.alcohol"), "alcohol", listOf(L10n.t("d.no") to "0", L10n.t("d.yes") to "1"))
        choice(col, L10n.t("d.late_meal"), "late_meal", listOf(L10n.t("d.no") to "0", L10n.t("d.yes") to "1"))
        choice(col, L10n.t("d.workout"), "workout", listOf(L10n.t("d.no") to "0", L10n.t("d.yes") to "1"))
        workoutTimeBtn = button("") { pickTime("workout") { refresh() } }
        col.addView(workoutTimeBtn)
        choice(col, L10n.t("d.walk"), "walk", listOf(L10n.t("d.no") to "0", L10n.t("d.yes") to "1"))

        choice(col, L10n.t("d.rules"), "rules", listOf(L10n.t("d.yes") to "1", L10n.t("d.rules_broke") to "0"))
        chipsBox = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        chipsBox.addView(label(L10n.t("d.trigger")))
        val chipRows = CHIPS.chunked(3)
        for (part in chipRows) {
            val r = row()
            for (chip in part) {
                val b = button(L10n.t(chip.second)) {
                    if (!chips.remove(chip.first)) chips.add(chip.first)
                    refresh()
                }
                r.addView(b, weight())
                chipButtons = chipButtons + (b to chip.first)
            }
            chipsBox.addView(r)
        }
        col.addView(chipsBox)

        col.addView(label(L10n.t("d.more")))
        note = EditText(this).apply {
            setTextColor(Color.WHITE); setHintTextColor(0xFF7A829A.toInt())
            hint = L10n.t("d.more_hint")
            filters = arrayOf(InputFilter.LengthFilter(500))
            minLines = 3; gravity = Gravity.TOP or Gravity.START
            setText(answers["note"] ?: "")
        }
        col.addView(note)
        note.setOnFocusChangeListener { _, has -> if (has) showNote() }
        micBtn = button(L10n.t("d.dictate")) { onMic() }
        col.addView(micBtn, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(6) })
        val save = button(L10n.t("d.save")) { save() }
        col.addView(save, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(20) })

        scroll = ScrollView(this).apply {
            setBackgroundColor(0xF20B1020.toInt())
            isFillViewport = true
            addView(col)
            setOnApplyWindowInsetsListener { v, ins ->
                val bars = ins.getInsets(WindowInsets.Type.systemBars())
                val ime = ins.getInsets(WindowInsets.Type.ime())
                v.setPadding(0, bars.top, 0, maxOf(bars.bottom, ime.bottom))
                if (ime.bottom > 0 && note.hasFocus()) showNote()
                ins
            }
        }
        setContentView(scroll)
        refresh()
    }

    private fun choice(col: LinearLayout, title: String, key: String, opts: List<Pair<String, String>>) {
        col.addView(label(title))
        val r = row()
        val list = opts.map { (t, v) ->
            val b = button(t) {
                if (answers[key] == v) answers.remove(key) else answers[key] = v
                refresh()
            }
            r.addView(b, weight())
            b to v
        }
        groups[key] = list
        col.addView(r)
    }

    private fun refresh() {
        for ((key, list) in groups) for ((b, v) in list) {
            val on = answers[key] == v || (key == "workout" && v == "1" && isTime(answers[key]))
            mark(b, on)
        }
        val c = answers["caffeine_last"]
        caffeineBtn.text = Diary.timeOf(c) ?: L10n.t("d.time")
        mark(caffeineBtn, Diary.timeOf(c) != null)
        mark(caffeineNoneBtn, c == "0")
        val w = answers["workout"]
        workoutTimeBtn.visibility = if (w == "1" || isTime(w)) View.VISIBLE else View.GONE
        workoutTimeBtn.text = if (isTime(w)) L10n.t("d.workout_at", w ?: "") else L10n.t("d.workout_time")
        chipsBox.visibility = if (answers["rules"] == "0") View.VISIBLE else View.GONE
        for ((b, v) in chipButtons) mark(b, chips.contains(v))
    }

    private fun isTime(v: String?) = v != null && v.length == 5 && v[2] == ':'

    private fun pickTime(key: String, done: () -> Unit) {
        val cur = answers[key]?.takeIf { isTime(it) }
        val h = cur?.substring(0, 2)?.toInt() ?: 15
        val m = cur?.substring(3, 5)?.toInt() ?: 0
        TimePickerDialog(this, { _, hh, mm ->
            answers[key] = String.format("%02d:%02d", hh, mm); done()
        }, h, m, true).show()
    }

    private fun save() {
        val factors = answers.filterKeys { it != "note" }.filterValues { it.isNotBlank() }
        val text = note.text.toString().trim()
        if (Diary.isEmpty(factors, text)) {
            Toast.makeText(this, L10n.t("d.empty"), Toast.LENGTH_SHORT).show(); return
        }
        val body = Diary.body(day, factors, text, chips.toList())
        prefs.edit().putString("diary_done", day).putString("diary_pending", body).apply()
        DiaryAlert.cancel(this)
        val app = applicationContext
        Thread {
            val ok = Config.configured(app) && runCatching { runBlocking { Pusher.postDiary(app, body) } }.getOrDefault(false)
            if (ok && prefs.getString("diary_pending", null) == body) prefs.edit().remove("diary_pending").apply()
            val msg = if (ok) streakSaved() ?: L10n.t("d.saved") else L10n.t("d.offline")
            runOnUiThread {
                Toast.makeText(app, msg, Toast.LENGTH_SHORT).show()
                finish()
            }
        }.start()
    }

    /** «Серия N дней 🔥» после сохранения: сегодняшний день закрывается прямо сейчас. */
    private fun streakSaved(): String? {
        val st = prefs.getString("today_json", null)?.let { TodayParser.parse(it) }?.food?.streak ?: return null
        return L10n.t("d.streak_saved", if (st.todayDone) st.current else st.current + 1)
    }

    /** Прокрутить так, чтобы поле «что ещё» и микрофон были над клавиатурой. */
    private fun showNote() = scroll.post {
        val bottom = micBtn.bottom + dp(12)
        val visible = scroll.height - scroll.paddingTop - scroll.paddingBottom
        scroll.smoothScrollTo(0, maxOf(0, minOf(note.top - dp(48), bottom - visible)))
    }

    // --- диктовка «что ещё»

    /** Тап: начать запись; тап во время записи — остановить и распознать (2 мин — стоп сам). */
    private fun onMic() {
        if (busy) return
        if (recording) { recording = false; return }
        if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED) startRec()
        else requestPermissions(arrayOf(Manifest.permission.RECORD_AUDIO), REQ_MIC)
    }

    override fun onRequestPermissionsResult(code: Int, perms: Array<out String>, res: IntArray) {
        super.onRequestPermissionsResult(code, perms, res)
        if (code != REQ_MIC) return
        if (res.firstOrNull() == PackageManager.PERMISSION_GRANTED) startRec()
        else toast(L10n.t("d.dictate_need_mic"))
    }

    private fun startRec() {
        val min = AudioRecord.getMinBufferSize(Dictation.RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT)
        val r = try {
            AudioRecord(MediaRecorder.AudioSource.VOICE_RECOGNITION, Dictation.RATE,
                AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT, maxOf(min, Dictation.RATE))
        } catch (e: SecurityException) { null }
        if (r == null || r.state != AudioRecord.STATE_INITIALIZED) {
            r?.release(); toast(L10n.t("d.dictate_mic_busy")); return
        }
        recording = true
        recStart = SystemClock.elapsedRealtime()
        r.startRecording()
        Thread {
            val out = ByteArrayOutputStream()
            val buf = ByteArray(3200)
            try {
                while (recording && out.size() < Dictation.MAX_BYTES) {
                    val n = r.read(buf, 0, minOf(buf.size, Dictation.MAX_BYTES - out.size()))
                    if (n > 0) out.write(buf, 0, n) else if (n < 0) break
                }
            } finally {
                runCatching { r.stop() }
                r.release()
            }
            recording = false
            runOnUiThread { onRecorded(out.toByteArray()) }
        }.start()
        tick()
    }

    private fun onRecorded(pcm: ByteArray) {
        if (isDestroyed) return
        ui.removeCallbacksAndMessages(TICK)
        if (pcm.size < Dictation.RATE) {             // меньше 0,5 с — нечего распознавать
            micIdle(); toast(L10n.t("d.dictate_short")); return
        }
        busy = true
        micBtn.text = L10n.t("d.dictate_wait")
        mark(micBtn, true)
        val app = applicationContext
        Thread {
            val text = if (!Config.configured(app)) null
                else runCatching { runBlocking { Pusher.dictate(app, pcm) } }.getOrNull()
            runOnUiThread {
                if (isDestroyed) return@runOnUiThread
                busy = false
                micIdle()
                when {
                    text == null -> toast(L10n.t("d.dictate_fail"))
                    text.isBlank() -> toast(L10n.t("d.dictate_empty"))
                    else -> {
                        note.setText(Dictation.append(note.text.toString(), text))
                        note.setSelection(note.text.length)
                    }
                }
            }
        }.start()
    }

    private fun micIdle() {
        micBtn.text = L10n.t("d.dictate")
        mark(micBtn, false)
    }

    private fun tick() {
        if (!recording) return
        val s = ((SystemClock.elapsedRealtime() - recStart) / 1000).toInt()
        micBtn.text = L10n.t("d.dictate_stop", String.format("%d:%02d", s / 60, s % 60))
        mark(micBtn, true)
        ui.postAtTime({ tick() }, TICK, SystemClock.uptimeMillis() + 500)
    }

    override fun onDestroy() {
        recording = false
        ui.removeCallbacksAndMessages(TICK)
        super.onDestroy()
    }

    private fun toast(t: String) = Toast.makeText(this, t, Toast.LENGTH_SHORT).show()

    private fun mark(b: Button, on: Boolean) {
        b.setBackgroundColor(if (on) 0xFF3D6BE0.toInt() else 0xFF222A44.toInt())
        b.setTextColor(Color.WHITE)
    }

    private fun row() = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
    private fun weight() = LinearLayout.LayoutParams(0, -2, 1f).apply { setMargins(dp(3), dp(3), dp(3), dp(3)) }
    private fun button(t: String, on: () -> Unit) = Button(this).apply {
        text = t; isAllCaps = false; typeface = AppFont.get(context); setOnClickListener { on() }; mark(this, false)
    }
    private fun label(t: String) = text(t, 16f, bold = true).apply { setPadding(0, dp(16), 0, dp(4)) }
    private fun text(t: String, sp: Float, bold: Boolean = false, color: Int = Color.WHITE) = TextView(this).apply {
        text = t; textSize = sp; setTextColor(color)
        if (bold) typeface = Typeface.DEFAULT_BOLD
    }
    private fun dp(v: Int) = (v * resources.displayMetrics.density).toInt()

    private companion object {
        const val REQ_MIC = 41
        val TICK = Any()

        /** Чипы «что подтолкнуло»: значение пишется в trigger как есть (его читает ассистент) → ключ строки. */
        val CHIPS = listOf(
            "голод" to "d.chip_hunger",
            "усталость" to "d.chip_tired",
            "компания" to "d.chip_company",
            "на виду" to "d.chip_watched",
            "вкусно приготовили" to "d.chip_tasty",
            "другое" to "d.chip_other",
        )
    }
}
