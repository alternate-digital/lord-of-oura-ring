package io.github.paindespik.ourascan

import android.app.NotificationManager
import android.content.Context

/**
 * Уведомление вечернего дневника приходит лентой сервера (`diary_ask`, 19:04) —
 * его показывает AppAlert. Здесь только гашение после сохранения анкеты: id ленты
 * и прежний локальный id 45 (уведомление 21:30 до 0.13.1).
 */
object DiaryAlert {
    private const val LEGACY_NOTIF_ID = 45

    fun cancel(ctx: Context) {
        val nm = ctx.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        runCatching { nm.cancel(AppAlert.DIARY_ASK_ID) }
        runCatching { nm.cancel(LEGACY_NOTIF_ID) }
    }
}
