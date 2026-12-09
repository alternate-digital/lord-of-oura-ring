package io.github.paindespik.ourascan

import android.app.LocaleManager
import android.content.Context
import android.content.res.Configuration
import android.content.res.Resources
import android.os.Build
import android.os.LocaleList
import java.util.Locale

/** Language choice in the settings bubble: follow the system, or force one language. */
enum class Choice { SYSTEM, EN, RU }

/**
 * App language. The choice lives in prefs `oura`/`lang`; [L10n.lang] follows it.
 * API 33+ — per-app locale via LocaleManager; API 31–32 — [wrap] in attachBaseContext + recreate().
 */
object AppLang {
    private const val KEY = "lang"

    fun resolve(choice: Choice, systemLang: String): Lang = when (choice) {
        Choice.EN -> Lang.EN
        Choice.RU -> Lang.RU
        Choice.SYSTEM -> if (systemLang == "ru") Lang.RU else Lang.EN
    }

    fun next(c: Choice): Choice = Choice.entries[(c.ordinal + 1) % Choice.entries.size]

    fun choice(ctx: Context): Choice =
        runCatching { Choice.valueOf(prefs(ctx).getString(KEY, null) ?: "SYSTEM") }.getOrDefault(Choice.SYSTEM)

    /** System language, not the per-app one (Resources.getSystem() ignores app locales). */
    private fun systemLang(): String = Resources.getSystem().configuration.locales[0].language

    fun current(ctx: Context): Lang = resolve(choice(ctx), systemLang())

    fun apply(ctx: Context) { L10n.lang = current(ctx) }

    fun set(ctx: Context, choice: Choice) {
        prefs(ctx).edit().putString(KEY, choice.name).apply()
        L10n.lang = current(ctx)
        if (Build.VERSION.SDK_INT >= 33) {
            ctx.getSystemService(LocaleManager::class.java)?.applicationLocales =
                if (choice == Choice.SYSTEM) LocaleList.getEmptyLocaleList() else LocaleList.forLanguageTags(tag(choice))
        }
    }

    /** For attachBaseContext: sets L10n.lang; on API 31–32 also applies a forced locale to resources. */
    fun wrap(base: Context): Context {
        apply(base)
        val c = choice(base)
        if (Build.VERSION.SDK_INT >= 33 || c == Choice.SYSTEM) return base
        val cfg = Configuration(base.resources.configuration)
        cfg.setLocale(Locale.forLanguageTag(tag(c)))
        return base.createConfigurationContext(cfg)
    }

    private fun tag(c: Choice) = if (c == Choice.RU) "ru" else "en"

    private fun prefs(ctx: Context) = ctx.getSharedPreferences("oura", Context.MODE_PRIVATE)
}
