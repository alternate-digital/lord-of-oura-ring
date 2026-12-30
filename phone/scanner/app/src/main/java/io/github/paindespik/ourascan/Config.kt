package io.github.paindespik.ourascan

/**
 * Constantes de déploiement.
 *
 * Адрес и токен сервера задаются в настройках приложения (ServerPrefs);
 * значения сборки из `phone/scanner/secrets.properties` — только начальное заполнение.
 */
object Config {
    const val INGEST_PATH = "/ingest/events"
    /** Экран и заряд кольца (ru): POST /ingest/phone, только X-Oura-Token. */
    const val PHONE_PATH = "/ingest/phone"
    /** Экран «Сегодня» (ru): GET — готовый JSON, POST refresh — сначала пересчёт ночи на сервере. */
    const val TODAY_PATH = "/ingest/today"
    const val REFRESH_PATH = "/ingest/refresh"
    /** Голос ассистента (ru): GET /ingest/voice/{id} — MP3 по токену. */
    const val VOICE_PATH = "/ingest/voice/"
    /** Вкладка «Восстановление» (ru): GET /ingest/recovery/{id} — MP3 трека по токену. */
    const val RECOVERY_PATH = "/ingest/recovery/"
    /** POST: вечерний дневник {day, factors, note} (0.10-diary). */
    const val DIARY_PATH = "/ingest/diary"
    const val DICTATE_PATH = "/ingest/dictate"

    /** Серийник кольца для дедупликации на сервере; необязателен (по умолчанию пусто). */
    val RING_SERIAL: String = BuildConfig.RING_SERIAL

    /** `true`, если в настройках заданы адрес и токен сервера (иначе — только локальная база). */
    fun configured(ctx: android.content.Context): Boolean = ServerPrefs.load(ctx) != null

    /** Période WorkManager (min) — minimum Android = 15. */
    const val WORK_PERIOD_MIN = 15L
    const val WORK_NAME = "oura-sync-15min"

    /** Fichier (hex de la clé 16 o) posé via adb run-as dans le dossier privé. */
    const val KEY_FILE = "ring.key.hex"

    /** Journal de chaque paquet BLE (← notif / → write) : diagnostic uniquement,
     *  des milliers de lignes par cycle sinon. */
    const val TRACE_PACKETS = false
    const val DB_FILE = "oura.db"
}
