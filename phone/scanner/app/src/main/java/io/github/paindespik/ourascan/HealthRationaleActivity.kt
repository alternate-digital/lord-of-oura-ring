package io.github.paindespik.ourascan

import android.app.Activity
import android.os.Bundle
import android.widget.ScrollView
import android.widget.TextView

/**
 * Пояснение Health Connect «зачем приложению вес». Отдельный экран, а не настройки:
 * Health Connect требует exported у экрана пояснения, а настройки сервера (адрес, токен)
 * наружу открывать незачем.
 */
class HealthRationaleActivity : Activity() {
    override fun attachBaseContext(base: android.content.Context) = super.attachBaseContext(AppLang.wrap(base))

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val pad = (24 * resources.displayMetrics.density).toInt()
        val text = TextView(this).apply {
            text = L10n.t("srv.hc_title") + "\n\n" + L10n.t("srv.hc_rationale")
            textSize = 16f
            setTextColor(0xFFE8ECF8.toInt())
            setPadding(pad, pad, pad, pad)
        }
        setContentView(ScrollView(this).apply { setBackgroundColor(0xFF0B1020.toInt()); addView(text) })
    }
}
