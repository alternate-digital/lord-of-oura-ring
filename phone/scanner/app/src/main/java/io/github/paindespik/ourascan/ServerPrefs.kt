package io.github.paindespik.ourascan

import android.content.Context
import java.net.URI

/** Адрес сервера (без завершающего «/») и токен телефона (заголовок X-Oura-Token). */
data class Server(val url: String, val token: String) {
    override fun toString() = "Server($url, token=***)"
}

/**
 * Сервер, куда приложение отправляет данные кольца. Задаётся в настройках приложения;
 * значения сборки (BuildConfig.OURA_SERVER / PHONE_TOKEN) — только начальное заполнение
 * при первом запуске. Хранение — приватные SharedPreferences `server`; токен не логируется.
 */
object ServerPrefs {
    private const val PREFS = "server"
    private const val K_URL = "url"
    private const val K_TOKEN = "token"
    private const val K_SEEDED = "seeded"

    /** «host/path/» → «https://host/path»; только http/https и непустой хост. */
    fun normalize(raw: String): Result<String> {
        var s = raw.trim()
        if (s.isEmpty()) return Result.failure(IllegalArgumentException("empty"))
        if (!s.contains("://")) s = "https://$s"
        s = s.trimEnd('/')
        val uri = runCatching { URI(s) }.getOrElse { return Result.failure(it) }
        val scheme = uri.scheme?.lowercase()
        if (scheme != "http" && scheme != "https") return Result.failure(IllegalArgumentException("scheme"))
        if (uri.host.isNullOrBlank()) return Result.failure(IllegalArgumentException("host"))
        return Result.success(s)
    }

    /** Непустая строка — открытый http к адресу вне домашней сети: токен уйдёт без шифрования. */
    fun warning(url: String): String? {
        val uri = runCatching { URI(url) }.getOrNull() ?: return null
        if (uri.scheme?.lowercase() != "http") return null
        val host = uri.host?.lowercase() ?: return null
        return if (isLocal(host)) null else "plain_http"
    }

    private fun isLocal(host: String): Boolean {
        if (host == "localhost" || host.endsWith(".local") || host.endsWith(".lan")) return true
        val p = host.split('.').mapNotNull { it.toIntOrNull() }
        if (p.size != 4) return false
        return p[0] == 10 || p[0] == 127 ||
            (p[0] == 192 && p[1] == 168) ||
            (p[0] == 172 && p[1] in 16..31) ||
            (p[0] == 100 && p[1] in 64..127)       // CGNAT / Tailscale
    }

    /** Границы настроек активности — те же, что на сервере (`ru/activity.py`). */
    const val GOAL_MIN = 50
    const val GOAL_MAX = 3000
    const val AGE_MIN = 10
    const val AGE_MAX = 100
    const val GOAL_DEFAULT = 600

    fun validGoal(v: Int) = v in GOAL_MIN..GOAL_MAX
    fun validAge(v: Int) = v in AGE_MIN..AGE_MAX

    /**
     * Полные сохранённые настройки — как есть; иначе значения сборки (если они годны).
     * Заполнение не только при первом запуске: 0.11.0-oss собрана без адреса, и у
     * обновившихся приложений seeded=true при пустом url (10.12.2026).
     */
    fun resolve(storedUrl: String?, storedToken: String?, buildUrl: String, buildToken: String): Server? {
        if (!storedUrl.isNullOrBlank() && !storedToken.isNullOrBlank()) return Server(storedUrl, storedToken)
        val url = normalize(buildUrl).getOrNull() ?: return null
        return if (buildToken.isBlank()) null else Server(url, buildToken.trim())
    }

    fun load(ctx: Context): Server? {
        val p = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        val storedUrl = p.getString(K_URL, null)
        val storedToken = p.getString(K_TOKEN, null)
        val s = resolve(storedUrl, storedToken, BuildConfig.OURA_SERVER, BuildConfig.PHONE_TOKEN)
        if (s != null && (s.url != storedUrl || s.token != storedToken)) save(ctx, s.url, s.token)
        return s
    }

    fun save(ctx: Context, url: String, token: String) {
        ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE).edit()
            .putBoolean(K_SEEDED, true)
            .putString(K_URL, url)
            .putString(K_TOKEN, token.trim())
            .apply()
    }
}
