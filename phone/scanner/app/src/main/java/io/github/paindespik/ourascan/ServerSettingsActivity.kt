package io.github.paindespik.ourascan

import android.app.Activity
import android.graphics.Color
import android.graphics.Typeface
import android.os.Bundle
import android.text.InputType
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import okhttp3.OkHttpClient
import okhttp3.Request
import java.util.concurrent.TimeUnit

/**
 * Адрес и токен сервера (X-Oura-Token). Без них приложение работает только с локальной базой.
 * «Проверить» — GET {адрес}/ingest/today с токеном; «Сохранить» — ServerPrefs.save.
 */
class ServerSettingsActivity : Activity() {
    private lateinit var urlField: EditText
    private lateinit var tokenField: EditText
    private lateinit var status: TextView
    private val client = OkHttpClient.Builder().callTimeout(15, TimeUnit.SECONDS).build()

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
        btnRow.addView(Button(this).apply { text = L10n.t("server.check"); isAllCaps = false; setOnClickListener { test() } },
            LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f))
        btnRow.addView(Button(this).apply { text = L10n.t("server.save"); isAllCaps = false; setOnClickListener { save() } },
            LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f))
        col.addView(btnRow)
        status = text("", 15f).apply { setPadding(0, dp(16), 0, 0) }
        col.addView(status)
        setContentView(ScrollView(this).apply { setBackgroundColor(0xFF0B1020.toInt()); addView(col) })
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
        if (bold) typeface = Typeface.DEFAULT_BOLD
    }
    private fun dp(v: Int) = (v * resources.displayMetrics.density).toInt()
}
