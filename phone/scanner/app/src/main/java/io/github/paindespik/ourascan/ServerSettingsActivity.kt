package io.github.paindespik.ourascan

import android.app.Activity
import android.content.Intent
import android.graphics.Color
import android.graphics.drawable.GradientDrawable
import android.os.Bundle
import android.text.InputFilter
import android.text.InputType
import android.view.Gravity
import android.view.View
import android.widget.CheckBox
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import androidx.health.connect.client.HealthConnectClient
import androidx.health.connect.client.PermissionController
import kotlinx.coroutines.runBlocking
import okhttp3.OkHttpClient
import okhttp3.Request
import org.json.JSONArray
import org.json.JSONObject
import java.time.LocalDate
import java.util.concurrent.TimeUnit

/**
 * Адрес и токен сервера (X-Oura-Token). Без них приложение работает только с локальной базой.
 * «Проверить» — GET {адрес}/ingest/today с токеном; «Сохранить» — ServerPrefs.save.
 */
class ServerSettingsActivity : Activity() {
    private lateinit var urlField: EditText
    private lateinit var tokenField: EditText
    private lateinit var status: TextView
    private lateinit var goalField: EditText
    private lateinit var ageField: EditText
    private lateinit var tgBox: CheckBox
    private lateinit var actStatus: TextView
    private lateinit var hcStatus: TextView
    private lateinit var foodGoal: EditText
    private lateinit var foodDay: EditText
    private lateinit var foodTreats: EditText
    private lateinit var foodRulesBox: LinearLayout
    private lateinit var foodStatus: TextView
    private lateinit var logStatus: TextView
    private val foodRows = mutableListOf<FoodRuleRow>()
    private val client = OkHttpClient.Builder().callTimeout(15, TimeUnit.SECONDS).build()

    private class FoodRuleRow(
        val card: LinearLayout,
        val num: TextView,
        val body: TextView,
        val edit: LinearLayout,
        val ifField: EditText,
        val thenField: EditText,
        val on: CheckBox,
    ) {
        fun rule() = RuleCards.RuleRow(
            ifField.text.toString().trim(),
            thenField.text.toString().trim(),
            on.isChecked,
        )
    }

    private companion object {
        const val KEY_GOAL = "act_goal"
        const val KEY_AGE = "act_age"
        const val KEY_TG = "act_tg"
        const val FOOD_CACHE = "food_settings"
        const val REQ_HC = 7
    }

    override fun attachBaseContext(base: android.content.Context) = super.attachBaseContext(AppLang.wrap(base))

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val saved = ServerPrefs.load(this)
        val col = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(20), dp(24), dp(20), dp(24))
        }
        col.addView(text(L10n.t("server.title"), 22f, bold = true))
        col.addView(text(L10n.t("server.hint"), 14f, color = 0xFFB0B8D0.toInt()))
        col.addView(label(L10n.t("server.address")))
        urlField = EditText(this).apply {
            hint = "https://example.com/oura"
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_URI
            setText(saved?.url ?: "")
        }
        col.addView(urlField)
        col.addView(label(L10n.t("server.token")))
        tokenField = EditText(this).apply {
            hint = "OURA_PHONE_TOKEN"
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_PASSWORD
            setText(saved?.token ?: "")
        }
        col.addView(tokenField)
        val btnRow = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        btnRow.addView(ObsidianButton(this).apply { text = L10n.t("server.check"); row = 0; setOnClickListener { test() } },
            LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f))
        btnRow.addView(ObsidianButton(this).apply { text = L10n.t("server.save"); row = 1; setOnClickListener { save() } },
            LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f))
        col.addView(btnRow)
        status = text("", 15f).apply { setPadding(0, dp(16), 0, 0) }
        col.addView(status)
        addActivitySection(col)
        addFoodSection(col)
        addHealthSection(col)
        addLogSection(col)
        AppFont.applyTree(col)   // поля, флажки, кнопки — шрифтом «Синхронизация началась»
        setContentView(ScrollView(this).apply { setBackgroundColor(0xFF0B1020.toInt()); addView(col) })
    }

    /** Раздел «Активность»: цель недели, возраст, дублирование в Telegram. */
    private fun addActivitySection(col: LinearLayout) {
        val prefs = getSharedPreferences("oura", MODE_PRIVATE)
        col.addView(label(L10n.t("srv.act_title")))
        col.addView(label(L10n.t("srv.goal")))
        goalField = EditText(this).apply {
            hint = ServerPrefs.GOAL_DEFAULT.toString()
            inputType = InputType.TYPE_CLASS_NUMBER
            setText(prefs.getInt(KEY_GOAL, ServerPrefs.GOAL_DEFAULT).toString())
        }
        col.addView(goalField)
        col.addView(label(L10n.t("srv.age")))
        ageField = EditText(this).apply {
            inputType = InputType.TYPE_CLASS_NUMBER
            val age = prefs.getInt(KEY_AGE, 0)
            if (age > 0) setText(age.toString())
        }
        col.addView(ageField)
        tgBox = CheckBox(this).apply {
            text = L10n.t("srv.tg")
            isAllCaps = false
            isChecked = prefs.getBoolean(KEY_TG, true)
        }
        col.addView(tgBox)
        col.addView(text(L10n.t("srv.who"), 13f, color = 0xFFB0B8D0.toInt()).apply { setPadding(0, dp(8), 0, 0) })
        col.addView(ObsidianButton(this).apply {
            text = L10n.t("srv.act_save"); row = 2; setOnClickListener { saveActivity() }
        })
        actStatus = text("", 15f).apply { setPadding(0, dp(8), 0, 0) }
        col.addView(actStatus)
        fetchActivity()
    }

    /** Начальные значения раздела — с сервера; не вышло — остаются локальные. */
    private fun fetchActivity() {
        val saved = ServerPrefs.load(this) ?: return
        Thread {
            val json = runCatching {
                val req = Pusher.request(saved, Pusher.SETTINGS_PATH).get().build()
                client.newCall(req).execute().use { r -> if (r.isSuccessful) r.body?.string() else null }
            }.getOrNull() ?: return@Thread
            val m = runCatching { MiniJson.parse(json) as? Map<*, *> }.getOrNull() ?: return@Thread
            val goal = (m["week_goal"] as? Double)?.let { Math.round(it).toInt() } ?: return@Thread
            val age = (m["age"] as? Double)?.let { Math.round(it).toInt() }
            val tg = m["tg_notify"] as? Boolean ?: true
            getSharedPreferences("oura", MODE_PRIVATE).edit()
                .putInt(KEY_GOAL, goal).putInt(KEY_AGE, age ?: 0).putBoolean(KEY_TG, tg).apply()
            runOnUiThread {
                if (isFinishing || isDestroyed) return@runOnUiThread
                goalField.setText(goal.toString())
                ageField.setText(age?.toString() ?: "")
                tgBox.isChecked = tg
            }
        }.start()
    }

    /** Сохранить локально сразу, отправить на сервер; без сети — prefs settings_pending, дошлёт OuraWorker. */
    private fun saveActivity() {
        val goal = goalField.text.toString().trim().toIntOrNull()
        if (goal == null || !ServerPrefs.validGoal(goal)) { actStatus.text = L10n.t("srv.bad_goal"); return }
        val ageText = ageField.text.toString().trim()
        val age = if (ageText.isEmpty()) null else ageText.toIntOrNull()
        if (ageText.isNotEmpty() && (age == null || !ServerPrefs.validAge(age))) {
            actStatus.text = L10n.t("srv.bad_age"); return
        }
        val tg = tgBox.isChecked
        getSharedPreferences("oura", MODE_PRIVATE).edit()
            .putInt(KEY_GOAL, goal).putInt(KEY_AGE, age ?: 0).putBoolean(KEY_TG, tg).apply()
        val json = JSONObject().put("week_goal", goal).put("tg_notify", tg).apply { age?.let { put("age", it) } }
            .toString()
        actStatus.text = L10n.t("server.checking")
        val app = applicationContext
        Thread {
            val ok = runCatching { runBlocking { Pusher.postSettings(app, json) } }.getOrDefault(false)
            val prefs = app.getSharedPreferences("oura", MODE_PRIVATE)
            if (ok) {
                if (prefs.getString(Pusher.SETTINGS_PENDING, null) == json) prefs.edit().remove(Pusher.SETTINGS_PENDING).apply()
            } else {
                prefs.edit().putString(Pusher.SETTINGS_PENDING, json).apply()
            }
            runOnUiThread {
                if (!isFinishing && !isDestroyed) actStatus.text = L10n.t(if (ok) "srv.act_saved" else "srv.act_pending")
            }
        }.start()
    }

    /**
     * Раздел «Питание»: цель и дата, запас недели, правила «если — то» (добавить, править,
     * выключить галочкой). Без сети тело копится в food_pending, досылает OuraWorker.
     */
    private fun addFoodSection(col: LinearLayout) {
        col.addView(label(L10n.t("srv.food_title")))
        col.addView(text(L10n.t("srv.food_hint"), 13f, color = 0xFFB0B8D0.toInt()))
        col.addView(label(L10n.t("srv.food_goal")))
        foodGoal = EditText(this).apply {
            hint = "70"
            inputType = InputType.TYPE_CLASS_NUMBER or InputType.TYPE_NUMBER_FLAG_DECIMAL
        }
        col.addView(foodGoal)
        col.addView(label(L10n.t("srv.food_goal_day")))
        foodDay = EditText(this).apply { hint = "2027-04-30" }
        col.addView(foodDay)
        col.addView(label(L10n.t("srv.food_treats")))
        foodTreats = EditText(this).apply { hint = "3"; inputType = InputType.TYPE_CLASS_NUMBER }
        col.addView(foodTreats)
        col.addView(label(L10n.t("srv.food_rules")))
        foodRulesBox = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        col.addView(foodRulesBox)
        col.addView(ObsidianButton(this).apply {
            text = L10n.t("srv.food_add"); row = 4; setOnClickListener { addFoodRule("", "", true, expanded = true) }
        })
        col.addView(ObsidianButton(this).apply {
            text = L10n.t("srv.food_save"); row = 5; setOnClickListener { saveFood() }
        })
        foodStatus = text("", 15f).apply { setPadding(0, dp(8), 0, 0) }
        col.addView(foodStatus)
        getSharedPreferences("oura", MODE_PRIVATE).getString(FOOD_CACHE, null)?.let { applyFoodSettings(it) }
        fetchFood()
    }

    /**
     * Правило — карточка на всю ширину (0.13.0): номер и «вкл» сверху, текст переносится.
     * Нажатие раскрывает многострочные поля «если»/«то», «готово» и «удалить».
     */
    private fun addFoodRule(ifText: String, thenText: String, active: Boolean, expanded: Boolean = false) {
        val card = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(14), dp(10), dp(14), dp(12))
            background = GradientDrawable().apply {
                setColor(0xFF151B2D.toInt())
                cornerRadius = dp(14).toFloat()
            }
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { bottomMargin = dp(8) }
        }
        val head = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER_VERTICAL }
        val num = text("", 15f, bold = true)
        val on = CheckBox(this).apply {
            text = L10n.t("srv.food_on"); isAllCaps = false; isChecked = active
        }
        head.addView(num, LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f))
        head.addView(on)
        val body = text("", 15f)
        val edit = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        val ifField = EditText(this).apply {
            hint = L10n.t("srv.food_if"); setText(ifText)
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_MULTI_LINE
            setSingleLine(false)
            filters = arrayOf(InputFilter.LengthFilter(100))
        }
        val thenField = EditText(this).apply {
            hint = L10n.t("srv.food_then"); setText(thenText)
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_FLAG_MULTI_LINE
            setSingleLine(false)
            filters = arrayOf(InputFilter.LengthFilter(200))
        }
        val row = FoodRuleRow(card, num, body, edit, ifField, thenField, on)
        val buttons = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        buttons.addView(ObsidianButton(this).apply {
            text = L10n.t("srv.food_rule_done"); this.row = 7; setOnClickListener { setRuleExpanded(row, false) }
        }, LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f))
        buttons.addView(ObsidianButton(this).apply {
            text = L10n.t("srv.food_rule_delete"); this.row = 8; setOnClickListener { removeFoodRule(row) }
        }, LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f))
        edit.addView(ifField)
        edit.addView(thenField)
        edit.addView(buttons)
        card.addView(head)
        card.addView(body)
        card.addView(edit)
        card.setOnClickListener { setRuleExpanded(row, edit.visibility != View.VISIBLE) }
        on.setOnCheckedChangeListener { _, _ -> updateRuleCard(row) }
        AppFont.applyTree(card)
        foodRulesBox.addView(card)
        foodRows += row
        setRuleExpanded(row, expanded)
    }

    /** Свёрнутая карточка: номер, «Если/Всегда» и «То»; выключенная — бледнее. */
    private fun updateRuleCard(r: FoodRuleRow) {
        val i = foodRows.indexOf(r)
        if (i < 0) return
        r.card.alpha = if (r.on.isChecked) 1f else 0.5f
        val lines = RuleCards.lines(i + 1, r.ifField.text.toString(), r.thenField.text.toString())
        r.num.text = lines[0]
        r.body.text = lines.drop(1).joinToString("\n")
    }

    private fun setRuleExpanded(r: FoodRuleRow, expanded: Boolean) {
        r.edit.visibility = if (expanded) View.VISIBLE else View.GONE
        r.body.visibility = if (expanded) View.GONE else View.VISIBLE
        updateRuleCard(r)
    }

    private fun removeFoodRule(r: FoodRuleRow) {
        val i = foodRows.indexOf(r)
        if (i < 0) return
        foodRows.removeAt(i)
        foodRulesBox.removeView(r.card)
        for (j in i until foodRows.size) updateRuleCard(foodRows[j])
    }

    /** Начальные значения — с сервера; без сети остаётся последнее сохранённое (FOOD_CACHE). */
    private fun fetchFood() {
        if (ServerPrefs.load(this) == null) return
        val app = applicationContext
        Thread {
            val json = runCatching { runBlocking { Pusher.fetchFoodSettings(app) } }.getOrNull() ?: return@Thread
            app.getSharedPreferences("oura", MODE_PRIVATE).edit().putString(FOOD_CACHE, json).apply()
            runOnUiThread {
                if (!isFinishing && !isDestroyed) applyFoodSettings(json)
            }
        }.start()
    }

    private fun applyFoodSettings(json: String) {
        val m = runCatching { MiniJson.parse(json) as? Map<*, *> }.getOrNull() ?: return
        (m["goal_kg"] as? Double)?.let { foodGoal.setText(kgText(it)) }
        (m["goal_day"] as? String)?.let { foodDay.setText(it) }
        (m["treats_week"] as? Double)?.let { foodTreats.setText(Math.round(it).toInt().toString()) }
        foodRulesBox.removeAllViews()
        foodRows.clear()
        for (v in (m["rules"] as? List<*>) ?: emptyList<Any?>()) {
            val r = v as? Map<*, *> ?: continue
            addFoodRule(r["if"] as? String ?: "", r["then"] as? String ?: "", r["active"] != false)
        }
    }

    private fun kgText(kg: Double): String =
        if (kg == Math.floor(kg)) Math.round(kg).toString() else String.format("%.1f", kg)

    private fun saveFood() {
        val kg = foodGoal.text.toString().trim().replace(',', '.').toDoubleOrNull()
        if (kg == null || kg < 50 || kg > 200) { foodStatus.text = L10n.t("srv.food_bad_goal"); return }
        val day = runCatching { LocalDate.parse(foodDay.text.toString().trim()) }.getOrNull()
        if (day == null || !day.isAfter(LocalDate.now())) { foodStatus.text = L10n.t("srv.food_bad_day"); return }
        val treats = foodTreats.text.toString().trim().toIntOrNull() ?: 3
        if (treats !in 0..14) { foodStatus.text = L10n.t("srv.food_bad_treats"); return }
        val rules = foodRows.map { it.rule() }
        for (r in rules) {
            if (r.ifText.isNotEmpty() && r.thenText.isEmpty()) {
                foodStatus.text = L10n.t("srv.food_bad_rule"); return
            }
        }
        if (RuleCards.kept(rules).size > 20) { foodStatus.text = L10n.t("srv.food_bad_rule"); return }
        val body = JSONObject().put("goal_kg", kg).put("goal_day", day.toString())
            .put("treats_week", treats).put("rules", JSONArray(RuleCards.toJson(rules))).toString()
        foodStatus.text = L10n.t("server.checking")
        val app = applicationContext
        Thread {
            val ok = runCatching { runBlocking { Pusher.postFoodSettings(app, body) } }.getOrNull() != null
            val prefs = app.getSharedPreferences("oura", MODE_PRIVATE)
            prefs.edit().putString(FOOD_CACHE, body).apply()
            val queue = FoodQueue.load(prefs).filterNot { it.path == Pusher.FOOD_SETTINGS_PATH && it.body == body }
            FoodQueue.save(prefs, if (ok) queue else FoodQueue.add(queue, FoodQueue.Item(Pusher.FOOD_SETTINGS_PATH, body)))
            runOnUiThread {
                if (!isFinishing && !isDestroyed) foodStatus.text = L10n.t(if (ok) "srv.food_saved" else "srv.food_pending")
            }
        }.start()
    }

    /** Health Connect: разрешение READ_WEIGHT и его состояние; запрос — из этого экрана. */
    private fun addHealthSection(col: LinearLayout) {
        col.addView(label(L10n.t("srv.hc_title")))
        col.addView(text(L10n.t("srv.hc_hint"), 13f, color = 0xFFB0B8D0.toInt()))
        col.addView(ObsidianButton(this).apply {
            text = L10n.t("srv.hc_connect"); row = 3; setOnClickListener { connectHealth() }
        })
        hcStatus = text("", 15f).apply { setPadding(0, dp(8), 0, 0) }
        col.addView(hcStatus)
        refreshHealth()
    }

    private fun connectHealth() {
        if (HealthConnectClient.getSdkStatus(this) != HealthConnectClient.SDK_AVAILABLE) {
            hcStatus.text = L10n.t("srv.hc_absent"); return
        }
        val perms = HealthWeight.permissions(HealthWeight.backgroundAvailable(HealthConnectClient.getOrCreate(this)))
        if (HealthWeight.usesRuntimeRequest(android.os.Build.VERSION.SDK_INT)) {
            requestPermissions(perms.toTypedArray(), REQ_HC)
            return
        }
        val intent = PermissionController.createRequestPermissionResultContract()
            .createIntent(this, perms.toSet())
        try {
            startActivityForResult(intent, REQ_HC)
        } catch (e: android.content.ActivityNotFoundException) {
            hcStatus.text = L10n.t("srv.hc_absent")
        }
    }

    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        if (requestCode == REQ_HC) refreshHealth()
    }

    override fun onRequestPermissionsResult(requestCode: Int, permissions: Array<out String>, grantResults: IntArray) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        if (requestCode == REQ_HC) refreshHealth()
    }

    /** Состояние разрешения Health Connect — в строку под кнопкой. */
    private fun refreshHealth() {
        if (HealthConnectClient.getSdkStatus(this) != HealthConnectClient.SDK_AVAILABLE) {
            hcStatus.text = L10n.t("srv.hc_absent"); return
        }
        val client = HealthConnectClient.getOrCreate(this)
        Thread {
            val granted = runCatching {
                runBlocking { client.permissionController.getGrantedPermissions() }
            }.getOrDefault(emptySet())
            val key = HealthWeight.statusKey(
                weight = HealthWeight.READ_WEIGHT in granted,
                background = HealthWeight.READ_BACKGROUND in granted,
                bgAvailable = HealthWeight.backgroundAvailable(client)
            )
            runOnUiThread {
                if (!isFinishing && !isDestroyed) hcStatus.text = L10n.t(key)
            }
            if (HealthWeight.READ_WEIGHT !in granted || !Config.configured(applicationContext)) return@Thread
            // окно открыто — читаем сразу и показываем, что видит Health Connect
            val o = runCatching {
                runBlocking { HealthWeight.sync(applicationContext, getSharedPreferences("oura", MODE_PRIVATE)) }
            }.getOrNull() ?: HealthWeight.lastOutcome ?: return@Thread
            runOnUiThread {
                if (!isFinishing && !isDestroyed) hcStatus.text = L10n.t(key) + "\n" + HealthWeight.outcomeLine(o)
            }
        }.start()
    }

    /** Журнал приложения (0.13.0): кнопка отправляет шапку и строки за 7 дней на свой сервер. */
    private fun addLogSection(col: LinearLayout) {
        col.addView(label(L10n.t("srv.log_title")))
        col.addView(text(L10n.t("srv.log_hint"), 13f, color = 0xFFB0B8D0.toInt()))
        col.addView(ObsidianButton(this).apply {
            text = L10n.t("srv.log_send"); row = 6; setOnClickListener { sendLog() }
        })
        logStatus = text("", 15f).apply { setPadding(0, dp(8), 0, 0) }
        col.addView(logStatus)
    }

    private fun sendLog() {
        val app = applicationContext
        logStatus.text = L10n.t("server.checking")
        Thread {
            // разрешения Health Connect — в шапку: по ним видно, что приложению разрешено читать
            val perms = runCatching {
                val c = HealthConnectClient.getOrCreate(app)
                runBlocking { c.permissionController.getGrantedPermissions() }.toList()
            }.getOrDefault(emptyList())
            val text = runCatching { AppLog.body(app, perms, System.currentTimeMillis()) }.getOrNull()
            val code = if (text == null) null else runCatching {
                runBlocking { Pusher.postAppLog(app, text) }
            }.getOrNull()
            val kb = ((text?.toByteArray()?.size ?: 0) + 1023) / 1024
            val msg = when {
                text == null -> L10n.t("srv.log_empty")
                code != null && code in 200..299 -> L10n.t("srv.log_sent", kb)
                else -> L10n.t("srv.log_fail", code?.toString() ?: L10n.t("srv.log_nolink"))
            }
            runOnUiThread {
                if (!isFinishing && !isDestroyed) logStatus.text = msg
            }
        }.start()
    }

    /** Нормализованный адрес или null (тогда в статусе — причина). */
    private fun input(): Pair<String, String>? {
        val url = ServerPrefs.normalize(urlField.text.toString()).getOrElse {
            status.text = L10n.t("server.bad_url", it.message ?: ""); return null
        }
        val token = tokenField.text.toString().trim()
        if (token.isEmpty()) { status.text = L10n.t("server.need_token"); return null }
        return url to token
    }

    private fun warnText(url: String): String =
        if (ServerPrefs.warning(url) == "plain_http") "\n" + L10n.t("server.plain_http") else ""

    private fun test() {
        val (url, token) = input() ?: return
        status.text = L10n.t("server.checking")
        Thread {
            val msg = runCatching {
                val req = Pusher.request(Server(url, token), Config.TODAY_PATH).get().build()
                client.newCall(req).execute().use { r ->
                    when (r.code) {
                        200 -> L10n.t("server.ok")
                        401, 403 -> L10n.t("server.bad_token")
                        else -> L10n.t("server.code", r.code)
                    }
                }
            }.getOrElse { L10n.t("server.no_link", it.message ?: it.javaClass.simpleName) }
            runOnUiThread { status.text = msg + warnText(url) }
        }.start()
    }

    private fun save() {
        val (url, token) = input() ?: return
        ServerPrefs.save(this, url, token)
        urlField.setText(url)
        status.text = L10n.t("server.saved") + warnText(url)
    }

    private fun label(t: String) = text(t, 16f, bold = true).apply { setPadding(0, dp(16), 0, dp(4)) }
    private fun text(t: String, sp: Float, bold: Boolean = false, color: Int = Color.WHITE) = TextView(this).apply {
        text = t; textSize = sp; setTextColor(color)
        typeface = AppFont.get(context, bold)
    }
    private fun dp(v: Int) = (v * resources.displayMetrics.density).toInt()
}
