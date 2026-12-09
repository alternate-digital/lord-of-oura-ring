package io.github.paindespik.ourascan

import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import androidx.core.app.NotificationCompat

/**
 * Уведомление «комментарий готов» после удачного today/refresh.
 * Отдельный канал «Голос ассистента» обычной важности (со звуком); нажатие открывает приложение,
 * воспроизведение не запускается. Показанный id — в prefs `voice_seen`.
 */
object VoiceAlert {
    private const val CH_ID = "assistant-voice"
    private const val NOTIF_ID = 44

    fun check(ctx: Context, json: String?) {
        val t = json?.let { TodayParser.parse(it) } ?: return
        val prefs = ctx.getSharedPreferences("oura", Context.MODE_PRIVATE)
        val v = VoiceNotice.pick(t.voice, prefs.getLong("voice_seen", 0L), System.currentTimeMillis() / 1000) ?: return
        prefs.edit().putLong("voice_seen", v.id).apply()
        val nm = ctx.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        nm.createNotificationChannel(NotificationChannel(CH_ID, L10n.t("va.channel"), NotificationManager.IMPORTANCE_DEFAULT))
        val open = ctx.packageManager.getLaunchIntentForPackage(ctx.packageName)?.let {
            PendingIntent.getActivity(ctx, 0, it, PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        }
        val n = NotificationCompat.Builder(ctx, CH_ID)
            .setSmallIcon(android.R.drawable.ic_lock_silent_mode_off)
            .setContentTitle(L10n.t("va.ready"))
            .setContentText(TodayText.voiceLabel(v))
            .setContentIntent(open)
            .setAutoCancel(true)
            .build()
        runCatching { nm.notify(NOTIF_ID, n) }
    }
}
