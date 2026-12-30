package io.github.paindespik.ourascan

import android.app.NotificationChannel
import android.app.NotificationManager
import android.annotation.SuppressLint
import android.bluetooth.BluetoothAdapter
import android.bluetooth.BluetoothManager
import android.bluetooth.le.ScanCallback
import android.bluetooth.le.ScanFilter
import android.bluetooth.le.ScanResult
import android.bluetooth.le.ScanSettings
import android.content.Context
import androidx.core.app.NotificationCompat
import android.os.Build
import androidx.work.CoroutineWorker
import androidx.work.ForegroundInfo
import androidx.work.WorkerParameters
import androidx.work.workDataOf
import org.json.JSONObject

import kotlinx.coroutines.suspendCancellableCoroutine
import java.io.File
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import kotlin.coroutines.resume

/**
 * Un cycle de sync complet (WorkManager, ~15 min) :
 *   clé + core → scan anneau → GATT + sync (core Rust) → push delta → notification.
 *
 * En cas d'échec (BT off, anneau absent, lien perdu…) → Result.retry()
 * (WorkManager réessaie avec backoff — aucune perte : l'anneau bufferise).
 */
class OuraWorker(ctx: Context, private val params: WorkerParameters) : CoroutineWorker(ctx, params) {
    // Un seul cycle à la fois : le Core natif est un singleton (une seule
    // machine à états / une seule file d'écriture). Deux workers simultanés
    // (periodic + one-shot + cérémonie) corrompraient le flux.
    private object Lock {
        val running = java.util.concurrent.atomic.AtomicBoolean(false)
    }

    override suspend fun doWork(): Result {
        val appCtx = applicationContext
        val ceremony = params.inputData.getInt("ceremony", 0) == 1
        if (!Lock.running.compareAndSet(false, true)) {
            log("un cycle est déjà en cours → abandon de celui-ci")
            return Result.retry()
        }
        try {
            return runCycle(appCtx, ceremony)
        } finally {
            Lock.running.set(false)
            // Filet : on réarme le battement à CHAQUE cycle, pas seulement dans
            // le receveur. Un battement perdu (processus tué pendant la
            // réception, alarme non délivrée) interrompait sinon la chaîne
            // définitivement.
            runCatching { Heartbeat.schedule(appCtx) }
        }
    }

    /** Repli si WorkManager doit exécuter le cycle en service de premier plan
     *  (expedited sans quota, ou API < 31). Type `connectedDevice` : c'est
     *  exactement notre cas d'usage (dialogue BLE avec l'anneau). */
    override suspend fun getForegroundInfo(): ForegroundInfo {
        val nm = applicationContext.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        nm.createNotificationChannel(
            NotificationChannel(CH_ID, L10n.t("w.channel"), NotificationManager.IMPORTANCE_LOW)
        )
        val n = NotificationCompat.Builder(applicationContext, CH_ID)
            .setSmallIcon(android.R.drawable.ic_menu_upload)
            .setContentTitle(L10n.t("w.syncing"))
            .setOngoing(true)
            .build()
        return if (Build.VERSION.SDK_INT >= 29) {
            ForegroundInfo(NOTIF_ID, n, android.content.pm.ServiceInfo.FOREGROUND_SERVICE_TYPE_CONNECTED_DEVICE)
        } else {
            ForegroundInfo(NOTIF_ID, n)
        }
    }

    /** Статус цикла для стекла: bt_off, no_key, no_ring, done, ring_error. */
    private fun out(code: String) = workDataOf("status" to code)

    // Bluetooth calls are inside runCatching: without the permission the ring is simply not found.
    @SuppressLint("MissingPermission")
    private suspend fun runCycle(appCtx: Context, ceremony: Boolean): Result {
        log("doWork — début${if (ceremony) " [CÉRÉMONIE]" else ""}")

        val adapter = (appCtx.getSystemService(Context.BLUETOOTH_SERVICE) as BluetoothManager).adapter
        if (adapter == null || !adapter.isEnabled) {
            // `success` et non `retry` : un retry ferait croître le backoff
            // exponentiel (jusqu'à 5 h) et retarderait la reprise quand le
            // Bluetooth revient. Le cycle périodique repasse dans 15 min, et
            // BtStateReceiver relance immédiatement à l'allumage du BT.
            log("Bluetooth éteint → rien à faire (prochain cycle dans 15 min)")
            return Result.success(out("bt_off"))
        }

        val configured = Config.configured(appCtx)
        if (!configured) {
            // spike : sans serveur on synchronise quand même, base locale seule
            log("server not configured → local database only, nothing sent")
        }

        // 1. clé + core
        val keyFile = File(appCtx.filesDir, Config.KEY_FILE)
        if (!keyFile.exists()) {
            if (!ceremony) {
                log("no key — pair the ring first")
                return Result.success(out("no_key"))
            }
            KeyStore.ensure(appCtx)
            log("key created in the app")
        }
        val keyHex = keyFile.readText().trim()
        val dbPath = File(appCtx.filesDir, Config.DB_FILE).absolutePath
        if (!Core.init(keyHex, dbPath)) {
            log("core init échoué : ${Core.error} → retry")
            return Result.retry()
        }

        // 2. scan de l'anneau (≤ 25 s)
        // Anneau déjà appairé → connexion directe sur son adresse d'IDENTITÉ,
        // sans scan : la reconnexion est prise en charge par le contrôleur BLE,
        // qui lui fonctionne en Doze (tout scan BLE est bloqué écran éteint).
        // Le scan filtré ne sert plus qu'à l'appairage initial (cérémonie).
        val bonded = runCatching { adapter.bondedDevices }.getOrNull()
            ?.firstOrNull { (it.name ?: "").contains("oura", ignoreCase = true) }
        val addr: String
        val auto: Boolean
        if (bonded != null && !ceremony) {
            addr = bonded.address
            auto = true
            log("anneau appairé ($addr) → connexion directe, sans scan")
        } else {
            val found = scanForOura(adapter, 25_000)
            if (found == null) {
                // anneau hors de portée / en charge : normal, silencieux
                log("aucune annonce Oura en 25 s → prochain cycle")
                maybeWarnStale(appCtx)
                return Result.success(out("no_ring"))
            }
            addr = found
            auto = false
            log("annonce Oura vue : $addr")
        }
        if (ceremony) notify(L10n.t("w.pairing"), L10n.t("w.pairing_text", addr), ongoing = true)

        // 3. GATT + (ceremony | sync) (core Rust)
        var state = "error"
        var detail = ""
        val latch = CountDownLatch(1)
        val gatt = OuraGatt(appCtx, ceremony, auto) { s, d ->
            state = s
            detail = d
            latch.countDown()
        }
        gatt.connect(addr)
        // trace de la machine à états pendant l'attente (diagnostic)
        val deadline = System.currentTimeMillis() + TOTAL_TIMEOUT_MIN * 60_000
        while (!latch.await(2, TimeUnit.SECONDS)) {
            log("… ${runCatching { Core.status() }.getOrDefault("<KO>")}")
            if (System.currentTimeMillis() > deadline) {
                detail = "timeout worker $TOTAL_TIMEOUT_MIN min"
                break
            }
        }
        gatt.close()
        log("sync terminé : $state — $detail")

        // 4. envoi de tout le retard (par lots, avec repère de progression)
        var pushDetail = ""
        val battery = if (state == "done") batteryFromStatus(runCatching { Core.status() }.getOrDefault("")) else null
        if (state == "done" && configured) {
            val cursor = cursorFromStatus()
            pushDetail = Pusher.pushPending(appCtx, cursor)
            log("envoi : $pushDetail")
        }
        // 4b. экран телефона и заряд кольца (ru) — после событий; экран шлём и без связи с кольцом
        if (configured) {
            val phone = Pusher.pushPhone(appCtx, battery)
            log(phone)
            pushDetail = "$pushDetail; $phone".trim(' ', ';')
        }
        if (battery != null) maybeWarnBattery(appCtx, battery)
        // 4c. экран «Сегодня» (ru): JSON сервера не чаще раза в 30 мин, кэш в prefs
        if (configured) {
            val lastToday = appCtx.getSharedPreferences("oura", Context.MODE_PRIVATE).getLong("today_at", 0L)
            if (Today.dueForFetch(lastToday, System.currentTimeMillis())) {
                val json = Pusher.fetchToday(appCtx)
                log(if (json != null) "today: updated" else "today: server unreachable")
                runCatching { VoiceAlert.check(appCtx, json) }
            }
            // 4c2. лента событий приложения (ru.alerts): ночь, стресс, перерыв, шаги, активность
            log(runCatching { AppAlert.check(appCtx) }.getOrElse { "alerts: $it" })
            // 4d. вечерний дневник: досылка ответа без сети (уведомление 19:04 — лентой, diary_ask)
            val dPrefs = appCtx.getSharedPreferences("oura", Context.MODE_PRIVATE)
            dPrefs.getString("diary_pending", null)?.let { body ->
                val ok = Pusher.postDiary(appCtx, body)
                log(if (ok) "diary: sent" else "diary: server unreachable")
                if (ok && dPrefs.getString("diary_pending", null) == body) dPrefs.edit().remove("diary_pending").apply()
            }
            // 4e. настройки активности, сохранённые без сети (goal/age/tg_notify)
            dPrefs.getString(Pusher.SETTINGS_PENDING, null)?.let { body ->
                val ok = Pusher.postSettings(appCtx, body)
                log(if (ok) "settings: sent" else "settings: server unreachable")
                if (ok && dPrefs.getString(Pusher.SETTINGS_PENDING, null) == body)
                    dPrefs.edit().remove(Pusher.SETTINGS_PENDING).apply()
            }
            // 4f. отметки и вес питания без сети: очередь по порядку, до первой ошибки
            val food = FoodQueue.load(dPrefs)
            var sent = 0
            for (item in food) {
                if (!Pusher.replayFood(appCtx, item)) break
                sent++
            }
            if (sent > 0) {
                FoodQueue.save(dPrefs, FoodQueue.drop(food, sent))
                log("food: sent $sent")
            }
            // 4g. вес из Health Connect (Picooc): 48 ч, по последней записи дня МСК, source=hc
            HealthWeight.sync(appCtx, dPrefs)
        }

        // 5. persistance + notification
        appCtx.getSharedPreferences("oura", Context.MODE_PRIVATE).edit()
            .putString("last_state", state)
            .putString("last_detail", detail)
            .putString("last_push", pushDetail)
            .putLong("last_unix", System.currentTimeMillis() / 1000)
            .apply()
        // Notifications : silencieuses en fonctionnement normal. Seuls cas
        // notifiés : la cérémonie (on veut son résultat) et l'absence de sync
        // réussie depuis plus de 2 h (même seuil que l'alerte du portail).
        val nm = appCtx.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        if (state == "done") {
            appCtx.getSharedPreferences("oura", Context.MODE_PRIVATE).edit()
                .putLong("last_ok_unix", System.currentTimeMillis() / 1000).apply()
            if (ceremony) notify(L10n.t("w.paired"), "$detail $pushDetail".trim())
            else runCatching { nm.cancel(NOTIF_ID) }
        } else if (ceremony) {
            notify(L10n.t("w.pair_failed"), detail)
        } else {
            maybeWarnStale(appCtx)
        }
        // Jamais `retry` : le backoff exponentiel de WorkManager éloignait les
        // tentatives d'heure en heure après quelques échecs (anneau hors de
        // portée la nuit, par exemple) et la cadence ne revenait plus. Le
        // battement de 15 min et le cycle périodique suffisent à la régularité.
        return Result.success(out(if (state != "done") "ring_error" else if (configured) "done" else "no_server"))
    }

    // Bluetooth calls are inside runCatching: without the permission the ring is simply not found.
    @SuppressLint("MissingPermission")
    private suspend fun scanForOura(adapter: BluetoothAdapter, timeoutMs: Long): String? {
        return kotlinx.coroutines.withTimeoutOrNull(timeoutMs) {
            suspendCancellableCoroutine { cont ->
                val scanner = adapter.bluetoothLeScanner
                var resumed = false
                val cb = object : ScanCallback() {
                    override fun onScanResult(callbackType: Int, result: ScanResult) {
                        val name = result.scanRecord?.deviceName ?: ""
                        val hasOuraSvc = result.scanRecord?.serviceUuids?.any {
                            it.uuid.toString().equals(OURA_UUID, ignoreCase = true)
                        } == true
                        if ((hasOuraSvc || name.contains("oura", ignoreCase = true)) && !resumed) {
                            resumed = true
                            runCatching { scanner.stopScan(this) }
                            cont.resume(result.device.address)
                        }
                    }
                }
                // Filtre OBLIGATOIRE : depuis Android 8.1, un scan BLE sans
                // filtre ne remonte aucun résultat quand l'écran est éteint
                // (c'est exactement notre cas la nuit).
                val filters = listOf(
                    ScanFilter.Builder()
                        .setServiceUuid(android.os.ParcelUuid.fromString(OURA_UUID))
                        .build()
                )
                val settings = ScanSettings.Builder()
                    .setScanMode(ScanSettings.SCAN_MODE_LOW_LATENCY)
                    .build()
                runCatching { scanner.startScan(filters, settings, cb) }
                cont.invokeOnCancellation { runCatching { scanner.stopScan(cb) } }
            }
        }
    }

    private fun cursorFromStatus(): Long {
        val s = runCatching { Core.status() }.getOrDefault("")
        val i = s.indexOf("\"cursor\":")
        if (i < 0) return 0
        val j = s.indexOf(",", i)
        return s.substring(i + 9, if (j > 0) j else s.length - 1).trim().toLongOrNull() ?: 0
    }

    private fun countEvents(eventsJson: String): Int {
        var n = 0
        var i = 0
        while (true) {
            i = eventsJson.indexOf("ring_timestamp", i)
            if (i < 0) break
            n++
            i += 1
        }
        return n
    }

    /** Alerte unique (remplacée, jamais empilée) si aucune sync depuis 2 h. */
    private fun maybeWarnStale(ctx: Context) {
        val prefs = ctx.getSharedPreferences("oura", Context.MODE_PRIVATE)
        val lastOk = prefs.getLong("last_ok_unix", 0)
        if (lastOk == 0L) return
        val h = (System.currentTimeMillis() / 1000 - lastOk) / 3600.0
        if (h >= 2) {
            notify(L10n.t("w.stale", "%.0f".format(h)),
                L10n.t("w.stale_text"))
        }
    }

    /** Заряд ≤ 20 % — одно уведомление; снова только после заряда выше 50 %. */
    private fun maybeWarnBattery(ctx: Context, pct: Int) {
        val prefs = ctx.getSharedPreferences("oura", Context.MODE_PRIVATE)
        val (warn, armed) = BatteryAlert.decide(pct, prefs.getBoolean("battery_armed", true))
        prefs.edit().putBoolean("battery_armed", armed).apply()
        if (warn) notify(L10n.t("w.battery", pct), L10n.t("w.battery_text"), id = NOTIF_BATTERY_ID)
    }

    private fun notify(title: String, text: String, ongoing: Boolean = false, id: Int = NOTIF_ID) {
        val nm = applicationContext.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        val ch = NotificationChannel(CH_ID, L10n.t("w.channel"), NotificationManager.IMPORTANCE_LOW)
        nm.createNotificationChannel(ch)
        val n = NotificationCompat.Builder(applicationContext, CH_ID)
            .setSmallIcon(android.R.drawable.ic_menu_upload)
            .setContentTitle(title)
            .setContentText(text)
            .setStyle(NotificationCompat.BigTextStyle().bigText(text))
            .setOngoing(ongoing)
            .setAutoCancel(!ongoing)
            .build()
        runCatching { nm.notify(id, n) }
    }

    private fun log(msg: String) = AppLog.i(TAG, msg)

    companion object {
        private const val TAG = "OuraWorker"
        private const val CH_ID = "oura-sync"
        private const val NOTIF_ID = 42
        private const val NOTIF_BATTERY_ID = 43   // отдельно: успешный цикл гасит NOTIF_ID
        /** minutes : une première sync complète (drain du buffer) peut être longue. */
        private const val TOTAL_TIMEOUT_MIN = 15L
        /** Delta re-poussé à chaque cycle (le serveur dédup) — large marge
         *  pour rattraper un premier drain ou des pushes manqués. */
        private const val PUSH_LIMIT = 5000
        private const val OURA_UUID = "98ed0001-a541-11e4-b6a0-0002a5d5c51b"
        private const val CONFIG_KEY = "KEY"
    }
}
