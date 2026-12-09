package io.github.paindespik.ourascan

import android.app.Activity
import android.content.Intent
import android.graphics.Typeface
import android.net.Uri
import android.os.Bundle
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView

/** About: app version, link to the source code and NOTICE.md (licenses, disclaimer) from the APK assets. */
class AboutActivity : Activity() {
    override fun attachBaseContext(base: android.content.Context) = super.attachBaseContext(AppLang.wrap(base))

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val col = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(20), dp(24), dp(20), dp(24))
        }
        col.addView(text("Lord of Oura Ring", 22f, bold = true))
        col.addView(text(L10n.t("about.version", BuildConfig.VERSION_NAME), 15f, color = 0xFFB0B8D0.toInt()))
        col.addView(text(L10n.t("about.source", REPO), 15f, color = 0xFF7AF0FF.toInt()).apply {
            setPadding(0, dp(12), 0, dp(12))
            setOnClickListener { runCatching { startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(REPO))) } }
        })
        val notice = runCatching { assets.open("NOTICE.md").bufferedReader().use { it.readText() } }
            .getOrDefault(L10n.t("about.no_notice"))
        col.addView(text(notice, 13f).apply { setTextIsSelectable(true) })
        setContentView(ScrollView(this).apply { setBackgroundColor(0xFF0B1020.toInt()); addView(col) })
    }

    private fun text(s: String, size: Float, bold: Boolean = false, color: Int = 0xFFE8ECF8.toInt()) =
        TextView(this).apply {
            text = s; textSize = size; setTextColor(color)
            if (bold) typeface = Typeface.DEFAULT_BOLD
        }

    private fun dp(v: Int) = (v * resources.displayMetrics.density).toInt()

    companion object { const val REPO = "https://github.com/alternate-digital/lord-of-oura-ring" }
}
