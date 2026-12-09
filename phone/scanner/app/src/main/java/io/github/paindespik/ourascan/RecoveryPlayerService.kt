package io.github.paindespik.ourascan

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.ServiceInfo
import android.media.AudioAttributes
import android.media.AudioFocusRequest
import android.media.AudioManager
import android.media.MediaMetadata
import android.media.MediaPlayer
import android.media.session.MediaSession
import android.media.session.PlaybackState
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.os.PowerManager
import android.util.Log

/**
 * Плеер вкладки «Восстановление» (spec 2026-12-08-oura-recovery-tab-design):
 * foreground mediaPlayback — играет при погасшем экране, управление в уведомлении и на экране блокировки.
 * Позиция — prefs "oura", ключ rec_pos_<id> (каждые 10 с, при паузе, перемотке, остановке).
 * Всё — в главном потоке: экран читает [snapshot] из того же потока.
 */
class RecoveryPlayerService : Service() {

    data class Snap(val id: String, val playing: Boolean, val posMs: Int, val durMs: Int)

    companion object {
        private const val TAG = "OuraRecovery"
        private const val CH_ID = "recovery"
        private const val NOTIF_ID = 4201
        private const val SAVE_EVERY_MS = 10_000L
        private const val BACK_MS = 15_000

        const val ACTION_PLAY = "ourascan.recovery.PLAY"     // id, path, title, dur_ms
        const val ACTION_TOGGLE = "ourascan.recovery.TOGGLE"
        const val ACTION_PAUSE = "ourascan.recovery.PAUSE"
        const val ACTION_BACK = "ourascan.recovery.BACK"
        const val ACTION_SEEK = "ourascan.recovery.SEEK"     // ms
        const val ACTION_STOP = "ourascan.recovery.STOP"

        private var current: RecoveryPlayerService? = null

        /** Что играет сейчас (только из главного потока); null — плеер не загружен. */
        fun snapshot(): Snap? = current?.snap()

        fun posKey(id: String) = "rec_pos_$id"

        fun savedPos(ctx: Context, id: String): Int =
            ctx.getSharedPreferences("oura", Context.MODE_PRIVATE).getInt(posKey(id), 0)

        fun savePos(ctx: Context, id: String, ms: Int) {
            ctx.getSharedPreferences("oura", Context.MODE_PRIVATE).edit().putInt(posKey(id), ms.coerceAtLeast(0)).apply()
        }

        fun play(ctx: Context, t: Track, f: java.io.File) {
            ctx.startForegroundService(Intent(ctx, RecoveryPlayerService::class.java).setAction(ACTION_PLAY)
                .putExtra("id", t.id).putExtra("path", f.path).putExtra("title", t.title)
                .putExtra("dur_ms", (t.durationS * 1000).toLong()))
        }

        /** Команда работающему плееру; плеера нет — ничего не делаем (не поднимаем сервис зря). */
        fun send(ctx: Context, action: String, ms: Int = 0) {
            if (current == null) return
            ctx.startService(Intent(ctx, RecoveryPlayerService::class.java).setAction(action).putExtra("ms", ms))
        }
    }

    private var mp: MediaPlayer? = null
    private var trackId: String? = null
    private var title = ""
    private var session: MediaSession? = null
    private var focus: AudioFocusRequest? = null
    private var resumeOnFocus = false
    private var noisyOn = false
    private val h = Handler(Looper.getMainLooper())
    private val am by lazy { getSystemService(AudioManager::class.java) }

    private val saver = object : Runnable {
        override fun run() {
            savePos()
            h.postDelayed(this, SAVE_EVERY_MS)
        }
    }

    private val noisy = object : BroadcastReceiver() {
        override fun onReceive(c: Context, i: Intent) {
            if (i.action == AudioManager.ACTION_AUDIO_BECOMING_NOISY) pause()   // наушники выдернуты
        }
    }

    private val focusListener = AudioManager.OnAudioFocusChangeListener { ch ->
        when (ch) {
            AudioManager.AUDIOFOCUS_LOSS -> { resumeOnFocus = false; pause() }
            AudioManager.AUDIOFOCUS_LOSS_TRANSIENT, AudioManager.AUDIOFOCUS_LOSS_TRANSIENT_CAN_DUCK -> {
                val was = mp?.isPlaying == true
                pause()
                resumeOnFocus = was
            }
            AudioManager.AUDIOFOCUS_GAIN -> if (resumeOnFocus) { resumeOnFocus = false; resume() }
        }
    }

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onCreate() {
        super.onCreate()
        current = this
        getSystemService(NotificationManager::class.java).createNotificationChannel(
            NotificationChannel(CH_ID, L10n.t("rp.title"), NotificationManager.IMPORTANCE_LOW))
        session = MediaSession(this, "recovery").apply {
            setCallback(object : MediaSession.Callback() {
                override fun onPlay() = resume()
                override fun onPause() = pause()
                override fun onSeekTo(pos: Long) = seek(pos.toInt())
                override fun onRewind() = seek(position() - BACK_MS)
                override fun onStop() = stopAll()
            })
        }
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        // startForegroundService обязывает вызвать startForeground — даже если делать нечего
        goForeground()
        when (intent?.action) {
            ACTION_PLAY -> {
                val id = intent.getStringExtra("id")
                val path = intent.getStringExtra("path")
                if (id == null || path == null) stopAll()
                else start(id, path, intent.getStringExtra("title") ?: "", intent.getLongExtra("dur_ms", 0L))
            }
            ACTION_TOGGLE -> if (mp?.isPlaying == true) pause() else resume()
            ACTION_PAUSE -> pause()
            ACTION_BACK -> seek(position() - BACK_MS)
            ACTION_SEEK -> seek(intent.getIntExtra("ms", 0))
            ACTION_STOP -> stopAll()
        }
        if (mp == null) stopAll()
        return START_NOT_STICKY
    }

    override fun onDestroy() {
        release()
        session?.release()
        session = null
        if (current === this) current = null
        super.onDestroy()
    }

    // ---- плеер ----

    private fun start(id: String, path: String, t: String, durHintMs: Long) {
        if (trackId == id && mp != null) { resume(); return }
        release()
        val p = MediaPlayer()
        try {
            p.setAudioAttributes(attrs())
            p.setWakeMode(applicationContext, PowerManager.PARTIAL_WAKE_LOCK)
            p.setDataSource(path)
            p.setOnCompletionListener { onDone() }
            p.setOnErrorListener { _, what, extra -> Log.w(TAG, "error $what/$extra"); stopAll(); true }
            p.prepare()
        } catch (e: Exception) {
            Log.w(TAG, "prepare $id: $e")
            p.release()
            java.io.File(path).delete()        // битый файл — скачается заново
            return
        }
        mp = p
        trackId = id
        title = t
        val dur = p.duration.takeIf { it > 0 } ?: durHintMs.toInt()
        p.seekTo(Recovery.resumeAt(savedPos(this, id), dur))
        session?.setMetadata(MediaMetadata.Builder()
            .putString(MediaMetadata.METADATA_KEY_TITLE, t)
            .putString(MediaMetadata.METADATA_KEY_ARTIST, L10n.t("rp.title"))
            .putLong(MediaMetadata.METADATA_KEY_DURATION, dur.toLong())
            .build())
        session?.isActive = true
        resume()
    }

    private fun resume() {
        val p = mp ?: return
        if (p.isPlaying) return
        if (!requestFocus()) { update(); return }
        if (!noisyOn) {
            registerReceiver(noisy, IntentFilter(AudioManager.ACTION_AUDIO_BECOMING_NOISY), RECEIVER_NOT_EXPORTED)
            noisyOn = true
        }
        p.start()
        h.removeCallbacks(saver)
        h.postDelayed(saver, SAVE_EVERY_MS)
        update()
    }

    private fun pause() {
        val p = mp ?: return
        if (p.isPlaying) p.pause()
        h.removeCallbacks(saver)
        savePos()
        unNoisy()
        update()
    }

    private fun seek(ms: Int) {
        val p = mp ?: return
        val dur = p.duration.coerceAtLeast(0)
        p.seekTo(ms.coerceIn(0, if (dur > 0) dur else Int.MAX_VALUE))
        savePos()
        update()
    }

    /** Дослушали — в следующий раз с начала. */
    private fun onDone() {
        trackId?.let { savePos(this, it, 0) }
        trackId = null           // release() не перезапишет позицию
        stopAll()
    }

    private fun stopAll() {
        savePos()
        release()
        stopForeground(STOP_FOREGROUND_REMOVE)
        stopSelf()
    }

    /** Сохраняет место текущего трека (смена трека, стоп) и освобождает плеер. */
    private fun release() {
        savePos()
        h.removeCallbacks(saver)
        unNoisy()
        mp?.let { runCatching { it.stop() }; it.release() }
        mp = null
        trackId = null
        focus?.let { am.abandonAudioFocusRequest(it) }
        focus = null
        session?.isActive = false
    }

    private fun unNoisy() {
        if (noisyOn) { runCatching { unregisterReceiver(noisy) }; noisyOn = false }
    }

    private fun position(): Int = runCatching { mp?.currentPosition }.getOrNull() ?: 0

    private fun savePos() {
        val id = trackId ?: return
        if (mp != null) savePos(this, id, position())
    }

    private fun snap(): Snap? {
        val p = mp ?: return null
        val id = trackId ?: return null
        return Snap(id, p.isPlaying, position(), p.duration.coerceAtLeast(0))
    }

    private fun attrs() = AudioAttributes.Builder()
        .setUsage(AudioAttributes.USAGE_MEDIA)
        .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH)
        .build()

    private fun requestFocus(): Boolean {
        val req = focus ?: AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN)
            .setAudioAttributes(attrs())
            .setOnAudioFocusChangeListener(focusListener, h)
            .build().also { focus = it }
        return am.requestAudioFocus(req) == AudioManager.AUDIOFOCUS_REQUEST_GRANTED
    }

    // ---- уведомление и MediaSession ----

    private fun update() {
        val playing = mp?.isPlaying == true
        session?.setPlaybackState(PlaybackState.Builder()
            .setActions(PlaybackState.ACTION_PLAY or PlaybackState.ACTION_PAUSE or PlaybackState.ACTION_PLAY_PAUSE or
                PlaybackState.ACTION_SEEK_TO or PlaybackState.ACTION_REWIND or PlaybackState.ACTION_STOP)
            .setState(if (playing) PlaybackState.STATE_PLAYING else PlaybackState.STATE_PAUSED,
                position().toLong(), if (playing) 1f else 0f)
            .build())
        if (mp != null) getSystemService(NotificationManager::class.java).notify(NOTIF_ID, notification())
    }

    private fun goForeground() {
        startForeground(NOTIF_ID, notification(), ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PLAYBACK)
    }

    private fun action(icon: Int, label: String, act: String, code: Int): Notification.Action {
        val pi = PendingIntent.getForegroundService(this, code,
            Intent(this, RecoveryPlayerService::class.java).setAction(act),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        return Notification.Action.Builder(android.graphics.drawable.Icon.createWithResource(this, icon), label, pi).build()
    }

    private fun notification(): Notification {
        val playing = mp?.isPlaying == true
        val open = packageManager.getLaunchIntentForPackage(packageName)?.let {
            PendingIntent.getActivity(this, 1, it, PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        }
        val b = Notification.Builder(this, CH_ID)
            .setSmallIcon(android.R.drawable.ic_lock_silent_mode_off)
            .setContentTitle(title.ifEmpty { L10n.t("rp.title") })
            .setContentText(if (playing) L10n.t("rp.playing") else L10n.t("rp.paused"))
            .setVisibility(Notification.VISIBILITY_PUBLIC)
            .setOnlyAlertOnce(true)
            .setShowWhen(false)
            .setContentIntent(open)
            .setDeleteIntent(PendingIntent.getService(this, 5,
                Intent(this, RecoveryPlayerService::class.java).setAction(ACTION_STOP), PendingIntent.FLAG_IMMUTABLE))
            .addAction(action(android.R.drawable.ic_media_rew, L10n.t("rp.back"), ACTION_BACK, 2))
            .addAction(if (playing) action(android.R.drawable.ic_media_pause, L10n.t("rp.pause"), ACTION_TOGGLE, 3)
                       else action(android.R.drawable.ic_media_play, L10n.t("rp.play"), ACTION_TOGGLE, 3))
            .addAction(action(android.R.drawable.ic_menu_close_clear_cancel, L10n.t("rp.stop"), ACTION_STOP, 4))
        val style = Notification.MediaStyle().setShowActionsInCompactView(0, 1, 2)
        session?.let { style.setMediaSession(it.sessionToken) }
        return b.setStyle(style).build()
    }
}
