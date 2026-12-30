package io.github.paindespik.ourascan

import android.app.Activity
import android.app.TimePickerDialog
import android.content.Context
import android.graphics.Color
import android.graphics.Typeface
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.view.WindowInsets
import android.widget.Button
import android.widget.LinearLayout
import android.widget.NumberPicker
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast
import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import java.time.LocalDate

/**
 * Экран пузыря «Питание». Три режима (extra «mode»):
 *  - weight — колесо целых и десятых кг на последнем весе, «Сохранить»; по воскресеньям — «Талия, см»;
 *  - treat — сразу пишет отметку «из запаса», ниже пять меток (что именно), закрывается сам через 6 с;
 *  - guests — время (19:00 или «не знаю»), число на вечер, сразу текст правила застолья.
 * Без сети тело запроса кладётся в FoodQueue, досылает OuraWorker.
 */
class FoodActivity : Activity() {
    private val prefs by lazy { getSharedPreferences("oura", Context.MODE_PRIVATE) }
    private val app by lazy { applicationContext }
    private val ui = Handler(Looper.getMainLooper())
    private lateinit var mode: String
    private lateinit var day: String
    private var food: Food? = null
    private lateinit var col: LinearLayout
    private lateinit var scroll: ScrollView

    // guests
    private var at: String? = "19:00"
    private var limit: Int? = 2
    private var timeBtn: Button? = null
    private var noneBtn: Button? = null
    private var limitPicker: NumberPicker? = null
    private var countNoneBtn: Button? = null
    // weight
    private var skipWaist = false

    private val LABELS = listOf(
        "сладкое" to "f.what_sweet",
        "хлеб/мучное" to "f.what_bread",
        "алкоголь" to "f.what_alcohol",
        "добавка" to "f.what_more",
        "другое" to "f.what_other",
    )

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        mode = intent.getStringExtra("mode") ?: "weight"
        val today = prefs.getString("today_json", null)?.let { TodayParser.parse(it) }
        food = today?.food
        day = today?.day?.takeIf { it.length == 10 } ?: LocalDate.now().toString()

        col = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(20), dp(24), dp(20), dp(24))
        }
        scroll = ScrollView(this).apply {
            setBackgroundColor(0xF20B1020.toInt())
            isFillViewport = true
            addView(col)
            setOnApplyWindowInsetsListener { v, ins ->
                val bars = ins.getInsets(WindowInsets.Type.systemBars())
                v.setPadding(0, bars.top, 0, bars.bottom)
                ins
            }
        }
        setContentView(scroll)

        col.addView(text(L10n.t("c.food"), 22f, bold = true))
        when (mode) {
            "treat" -> treatView()
            "guests" -> guestsView()
            else -> weightView()
        }
    }

    // ── вес ──

    private fun weightView() {
        val lastKg = food?.weight?.last ?: 70.0
        val intPicker = NumberPicker(this).apply { minValue = 30; maxValue = 250; value = lastKg.toInt() }
        val decPicker = NumberPicker(this).apply {
            minValue = 0; maxValue = 9; value = (Math.round(lastKg * 10) % 10).toInt()
        }
        val wRow = row()
        wRow.addView(intPicker, weight())
        wRow.addView(text(L10n.t("num.dec"), 24f), LinearLayout.LayoutParams(-2, -2).apply { gravity = android.view.Gravity.CENTER })
        wRow.addView(decPicker, weight())
        wRow.addView(text("кг", 18f), LinearLayout.LayoutParams(-2, -2).apply { gravity = android.view.Gravity.CENTER })
        col.addView(wRow)

        var waist: NumberPicker? = null
        var waistSkipBtn: Button? = null
        if (isSunday()) {
            col.addView(label(L10n.t("f.waist")))
            val wr = row()
            waist = NumberPicker(this).apply { minValue = 50; maxValue = 200; value = 90 }
            waistSkipBtn = button(L10n.t("f.waist_skip")) {
                skipWaist = !skipWaist
                waist?.isEnabled = !skipWaist
                mark(waistSkipBtn, skipWaist)
            }
            wr.addView(waist, weight())
            wr.addView(waistSkipBtn, weight())
            col.addView(wr)
        }

        val save = button(L10n.t("d.save")) { saveWeight(intPicker, decPicker, waist) }
        col.addView(save, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(20) })
    }

    private fun saveWeight(intPicker: NumberPicker, decPicker: NumberPicker, waist: NumberPicker?) {
        val kg = (intPicker.value * 10 + decPicker.value) / 10.0
        Thread {
            var ok = sendBody("weight", kg)
            if (waist != null && !skipWaist) ok = sendBody("waist", waist.value.toDouble()) || ok
            if (ok) refreshToday()
            runOnUiThread {
                Toast.makeText(app, if (ok) L10n.t("d.saved") else L10n.t("d.offline"), Toast.LENGTH_SHORT).show()
                finish()
            }
        }.start()
    }

    private fun sendBody(kind: String, value: Double): Boolean {
        val body = JSONObject().put("day", day).put("kind", kind).put("value", value).toString()
        if (!Config.configured(app)) { queue(Pusher.FOOD_BODY_PATH, body); return false }
        val ok = runCatching { runBlocking { Pusher.postBody(app, body) } }.getOrNull() != null
        if (!ok) queue(Pusher.FOOD_BODY_PATH, body)
        return ok
    }

    private fun isSunday(): Boolean = runCatching { LocalDate.parse(day).dayOfWeek == java.time.DayOfWeek.SUNDAY }
        .getOrDefault(false)

    // ── из запаса ──

    private fun treatView() {
        val status = text("", 18f)
        col.addView(status)
        val labelRow = row()
        var markId = 0L
        val buttons = LABELS.map { (value, key) ->
            button(L10n.t(key)) { onLabel(markId, value) }.apply { isEnabled = false }
        }
        buttons.forEach { labelRow.addView(it, weight()) }
        col.addView(labelRow)
        val body = markBody("treat")
        Thread {
            val resp = if (Config.configured(app)) runCatching { runBlocking { Pusher.postMark(app, body) } }.getOrNull() else null
            if (resp != null) refreshToday()
            runOnUiThread {
                if (resp == null) {
                    queue(Pusher.FOOD_MARK_PATH, body)
                    status.text = L10n.t("d.offline")
                } else {
                    markId = resp.optLong("id")
                    status.text = treatText(resp)
                    buttons.forEach { it.isEnabled = true }
                }
                ui.postDelayed({ finish() }, 6000)
            }
        }.start()
    }

    private fun treatText(resp: JSONObject): String {
        if (resp.optString("kind") == "extra") return resp.optString("text")
        val t = resp.optJSONObject("treats") ?: return ""
        return L10n.t("f.treats_left", t.optInt("left"), t.optInt("week"))
    }

    private fun onLabel(id: Long, value: String) {
        if (id == 0L) return
        Thread {
            runCatching { runBlocking { Pusher.postMarkWhat(app, id, value) } }
            runOnUiThread { finish() }
        }.start()
    }

    // ── гости ──

    private fun guestsView() {
        col.addView(label(L10n.t("f.guests_time")))
        val tRow = row()
        timeBtn = button(at ?: L10n.t("f.guests_unknown")) { pickGuestsTime { at = it; refreshGuests() } }
        noneBtn = button(L10n.t("f.guests_unknown")) { at = if (at == null) "19:00" else null; refreshGuests() }
        tRow.addView(timeBtn, weight())
        tRow.addView(noneBtn, weight())
        col.addView(tRow)

        col.addView(label(L10n.t("f.guests_count")))
        val cRow = row()
        limitPicker = NumberPicker(this).apply { minValue = 1; maxValue = 50; value = limit ?: 2 }
        countNoneBtn = button(L10n.t("f.guests_count_none")) { limit = if (limit == null) limitPicker?.value ?: 2 else null; refreshGuests() }
        cRow.addView(limitPicker, weight())
        cRow.addView(countNoneBtn, weight())
        col.addView(cRow)

        partyRule()?.let { col.addView(text(L10n.t("f.guests_rule", it), 15f).apply { setPadding(0, dp(8), 0, 0) }) }

        val save = button(L10n.t("d.save")) { saveGuests() }
        col.addView(save, LinearLayout.LayoutParams(-1, -2).apply { topMargin = dp(20) })
        refreshGuests()
    }

    private fun refreshGuests() {
        timeBtn?.text = at ?: L10n.t("f.guests_unknown")
        mark(timeBtn, at != null)
        mark(noneBtn, at == null)
        mark(countNoneBtn, limit == null)
        limitPicker?.isEnabled = limit != null
    }

    private fun pickGuestsTime(done: (String) -> Unit) {
        val cur = at
        val h = cur?.substring(0, 2)?.toIntOrNull() ?: 19
        val m = cur?.substring(3, 5)?.toIntOrNull() ?: 0
        TimePickerDialog(this, { _, hh, mm -> done(String.format("%02d:%02d", hh, mm)) }, h, m, true).show()
    }

    private fun partyRule(): String? {
        val rules = food?.rules ?: return null
        return (rules.firstOrNull { it.ifText.lowercase().contains("гост") } ?: rules.firstOrNull())?.thenText
    }

    private fun saveGuests() {
        val what = JSONObject()
        at?.let { what.put("at", it) }
        limit?.let { what.put("limit", it) }
        val body = JSONObject().put("day", day).put("kind", "guests").put("what", what).toString()
        Thread {
            val ok = sendMark(body)
            if (ok) refreshToday()
            runOnUiThread {
                Toast.makeText(app, if (ok) L10n.t("d.saved") else L10n.t("d.offline"), Toast.LENGTH_SHORT).show()
                finish()
            }
        }.start()
    }

    private fun sendMark(body: String): Boolean {
        if (!Config.configured(app)) { queue(Pusher.FOOD_MARK_PATH, body); return false }
        val ok = runCatching { runBlocking { Pusher.postMark(app, body) } }.getOrNull() != null
        if (!ok) queue(Pusher.FOOD_MARK_PATH, body)
        return ok
    }

    /** Свежий today_json в prefs до закрытия экрана — пузырь «Питание» перерисуется по onWindowFocusChanged. */
    private fun refreshToday() { runCatching { runBlocking { Pusher.fetchToday(app) } } }

    private fun markBody(kind: String): String = JSONObject().put("day", day).put("kind", kind).toString()

    private fun queue(path: String, body: String) {
        FoodQueue.save(prefs, FoodQueue.add(FoodQueue.load(prefs), FoodQueue.Item(path, body)))
    }

    // ── общие виджеты ──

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
    private fun mark(b: Button?, on: Boolean) {
        b?.setBackgroundColor(if (on) 0xFF3D6BE0.toInt() else 0xFF222A44.toInt())
        b?.setTextColor(Color.WHITE)
    }
    private fun dp(v: Int) = (v * resources.displayMetrics.density).toInt()
}
