package io.github.paindespik.ourascan

import android.app.Activity
import android.app.TimePickerDialog
import android.content.Context
import android.graphics.Color
import android.graphics.Typeface
import android.os.Bundle
import android.text.InputFilter
import android.view.Gravity
import android.view.View
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast
import kotlinx.coroutines.runBlocking

/**
 * Анкета вечернего дневника: кофеин, медитация, нагрузка мыслями, алкоголь,
 * поздний ужин, тренировка, прогулка и «что ещё». Сохранить → POST /ingest/diary;
 * без сети ответ лежит в prefs diary_pending и уходит со следующим циклом воркера.
 * Неотвеченный вопрос не отправляется (сервер не принимает пустые значения).
 */
class DiaryActivity : Activity() {
    private val prefs by lazy { getSharedPreferences("oura", Context.MODE_PRIVATE) }
    private lateinit var day: String
    private val answers = mutableMapOf<String, String>()
    private val groups = mutableMapOf<String, List<Pair<Button, String>>>()
    private lateinit var caffeineBtn: Button
    private lateinit var workoutTimeBtn: Button
    private lateinit var note: EditText

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        day = Diary.dayFor(System.currentTimeMillis())
        prefs.getString("today_json", null)?.let { TodayParser.parse(it) }?.diary
            ?.takeIf { it.day == day }?.let { answers.putAll(it.factors) }

        val col = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(20), dp(24), dp(20), dp(24))
        }
        col.addView(text(L10n.t("d.title", "${day.substring(8, 10)}.${day.substring(5, 7)}"), 22f, bold = true))
        col.addView(text(L10n.t("d.sub"), 14f, color = 0xFFB0B8D0.toInt()))

        col.addView(label(L10n.t("d.caffeine")))
        val cRow = row()
        caffeineBtn = button("") { pickTime("caffeine_last") { refresh() } }
        cRow.addView(button(L10n.t("d.none")) { answers.remove("caffeine_last"); refresh() }, weight())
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

        col.addView(label(L10n.t("d.more")))
        note = EditText(this).apply {
            setTextColor(Color.WHITE); setHintTextColor(0xFF7A829A.toInt())
            hint = L10n.t("d.more_hint")
            filters = arrayOf(InputFilter.LengthFilter(500))
            minLines = 3; gravity = Gravity.TOP or Gravity.START
            setText(answers["note"] ?: "")
        }
        col.addView(note)
        val save = button(L10n.t("d.save")) { save() }
        col.addView(save, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(20) })

        setContentView(ScrollView(this).apply {
            setBackgroundColor(0xF20B1020.toInt())
            isFillViewport = true
            addView(col)
        })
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
        caffeineBtn.text = c ?: L10n.t("d.time")
        mark(caffeineBtn, c != null)
        val w = answers["workout"]
        workoutTimeBtn.visibility = if (w == "1" || isTime(w)) View.VISIBLE else View.GONE
        workoutTimeBtn.text = if (isTime(w)) L10n.t("d.workout_at", w ?: "") else L10n.t("d.workout_time")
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
        val body = Diary.body(day, factors, text)
        prefs.edit().putString("diary_done", day).putString("diary_pending", body).apply()
        DiaryAlert.cancel(this)
        val app = applicationContext
        Thread {
            val ok = Config.configured(app) && runCatching { runBlocking { Pusher.postDiary(app, body) } }.getOrDefault(false)
            if (ok && prefs.getString("diary_pending", null) == body) prefs.edit().remove("diary_pending").apply()
            runOnUiThread {
                Toast.makeText(app, if (ok) L10n.t("d.saved") else L10n.t("d.offline"), Toast.LENGTH_SHORT).show()
                finish()
            }
        }.start()
    }

    private fun mark(b: Button, on: Boolean) {
        b.setBackgroundColor(if (on) 0xFF3D6BE0.toInt() else 0xFF222A44.toInt())
        b.setTextColor(Color.WHITE)
    }

    private fun row() = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
    private fun weight() = LinearLayout.LayoutParams(0, -2, 1f).apply { setMargins(dp(3), dp(3), dp(3), dp(3)) }
    private fun button(t: String, on: () -> Unit) = Button(this).apply {
        text = t; isAllCaps = false; setOnClickListener { on() }; mark(this, false)
    }
    private fun label(t: String) = text(t, 16f, bold = true).apply { setPadding(0, dp(16), 0, dp(4)) }
    private fun text(t: String, sp: Float, bold: Boolean = false, color: Int = Color.WHITE) = TextView(this).apply {
        text = t; textSize = sp; setTextColor(color)
        if (bold) typeface = Typeface.DEFAULT_BOLD
    }
    private fun dp(v: Int) = (v * resources.displayMetrics.density).toInt()
}
