package io.github.paindespik.ourascan

import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import androidx.core.app.NotificationCompat

/**
 * Уведомление вечернего дневника: с 21:30 по часам телефона, раз в день вечера,
 * если анкета ещё не заполнена (Diary.shouldNotify). Нажатие открывает DiaryActivity.
 */
object DiaryAlert {
    private const val CH_ID = "assistant-diary"
    private const val NOTIF_ID = 45

    fun check(ctx: Context) {
        val prefs = ctx.getSharedPreferences("oura", Context.MODE_PRIVATE)
        val now = System.currentTimeMillis()
        val info = prefs.getString("today_json", null)?.let { TodayParser.parse(it) }?.diary
        if (!Diary.shouldNotify(now, info, prefs.getString("diary_done", null), prefs.getString("diary_notified", null))) return
        prefs.edit().putString("diary_notified", Diary.dayFor(now)).apply()
        val nm = ctx.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        nm.createNotificationChannel(NotificationChannel(CH_ID, L10n.t("glass.diary"), NotificationManager.IMPORTANCE_DEFAULT))
        val open = PendingIntent.getActivity(
            ctx, 1, Intent(ctx, DiaryActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
        )
        val n = NotificationCompat.Builder(ctx, CH_ID)
            .setSmallIcon(android.R.drawable.ic_menu_edit)
            .setContentTitle(L10n.t("glass.diary"))
            .setContentText(L10n.t("da.text"))
            .setContentIntent(open)
            .setAutoCancel(true)
            .build()
        runCatching { nm.notify(NOTIF_ID, n) }
    }

    fun cancel(ctx: Context) {
        val nm = ctx.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        runCatching { nm.cancel(NOTIF_ID) }
    }
}
