package io.github.paindespik.ourascan

import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import androidx.core.app.NotificationCompat
import java.time.ZoneId

/** Событие ленты GET /ingest/alerts: заголовок и текст уже собраны сервером (ru.alerts). */
data class AppAlertItem(val id: Long, val kind: String, val title: String, val text: String, val created: Long)

/**
 * Уведомления приложения из ленты сервера (ночь, стресс, перерыв, шаги, активность, питание,
 * вечерний дневник 19:04). Каналы по видам, id 46–59 по виду; отметка прочитанного — id в prefs
 * `alerts_last`. Нажатие открывает приложение (дневник — анкету), само ничего не запускает;
 * у застолья есть действие «+1».
 */
object AppAlert {
    const val ALERTS_LAST = "alerts_last"

    private const val CH_DAY = "alerts_day"
    private const val CH_STRESS = "alerts_stress"
    private const val CH_ACT = "alerts_activity"
    private const val CH_FOOD = "food"

    /** Виды ленты в порядке id: 46…59 (сервер отдаёт только их). */
    internal val NOTIF_IDS = listOf(
        "night", "stress", "break", "steps", "act_goal", "act_behind", "walk",
        "food_guests", "food_risk", "food_party", "food_weight", "streak_wait", "streak_milestone",
        "diary_ask",
    ).withIndex().associate { (i, kind) -> kind to 46 + i }

    private val CHANNELS = mapOf(
        "night" to CH_DAY, "steps" to CH_DAY,
        "stress" to CH_STRESS, "break" to CH_STRESS,
        "act_goal" to CH_ACT, "act_behind" to CH_ACT, "walk" to CH_ACT,
        "food_guests" to CH_FOOD, "food_risk" to CH_FOOD, "food_party" to CH_FOOD,
        "food_weight" to CH_FOOD, "streak_wait" to CH_FOOD, "streak_milestone" to CH_FOOD,
        "diary_ask" to CH_FOOD,
    )

    /** id уведомления дневника — его гасит DiaryActivity после сохранения. */
    val DIARY_ASK_ID: Int get() = NOTIF_IDS.getValue("diary_ask")

    /** Канал уведомления для вида события. */
    fun channelFor(kind: String): String = CHANNELS[kind] ?: CH_DAY

    /**
     * Разбирает ответ `/ingest/alerts`: (события, отметка `last`). Неизвестный вид пропускается,
     * но его id поднимает отметку — иначе телефон опрашивал бы его снова и снова.
     * Без списка `alerts` или `last` — null (сервер старый или ответ не тот).
     */
    fun parse(json: String): Pair<List<AppAlertItem>, Long>? {
        val root = runCatching { MiniJson.parse(json) }.getOrNull() as? Map<*, *> ?: return null
        val arr = root["alerts"] as? List<*> ?: return null
        var last = lng(root["last"]) ?: return null
        val items = arr.mapNotNull { v ->
            val m = v as? Map<*, *> ?: return@mapNotNull null
            val id = lng(m["id"]) ?: return@mapNotNull null
            if (id > last) last = id
            val kind = m["kind"] as? String ?: return@mapNotNull null
            if (!NOTIF_IDS.containsKey(kind)) return@mapNotNull null
            AppAlertItem(id, kind, m["title"] as? String ?: "", m["text"] as? String ?: "",
                lng(m["created"]) ?: 0L)
        }
        return items to last
    }

    /** Убирает вопрос дневника за вечер, который уже заполнен на телефоне (doneDay — prefs `diary_done`). */
    fun dropDone(items: List<AppAlertItem>, doneDay: String?, zone: ZoneId = ZoneId.systemDefault()): List<AppAlertItem> =
        if (doneDay == null) items
        else items.filterNot { it.kind == "diary_ask" && Diary.dayFor(it.created * 1000, zone) == doneDay }

    /** Показывает события (по одному уведомлению на вид) и сдвигает `alerts_last`. */
    suspend fun check(ctx: Context): String {
        val prefs = ctx.getSharedPreferences("oura", Context.MODE_PRIVATE)
        val since = prefs.getLong(ALERTS_LAST, 0L)
        val json = Pusher.fetchAlerts(ctx, since) ?: return "alerts: server unreachable"
        val (all, last) = parse(json) ?: return "alerts: bad answer"
        val items = dropDone(all, prefs.getString("diary_done", null))
        if (items.isNotEmpty()) show(ctx, items)
        if (last > prefs.getLong(ALERTS_LAST, 0L)) prefs.edit().putLong(ALERTS_LAST, last).apply()
        return "alerts: ${items.size}" + (if (items.size < all.size) " (diary done, skipped)" else "") +
            all.filter { it.kind == "diary_ask" }.joinToString("") { " diary_ask#${it.id}" }
    }

    fun show(ctx: Context, items: List<AppAlertItem>) {
        if (items.isEmpty()) return
        val nm = ctx.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        val open = ctx.packageManager.getLaunchIntentForPackage(ctx.packageName)?.let {
            PendingIntent.getActivity(ctx, 2, it, PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        }
        val diary = PendingIntent.getActivity(
            ctx, 4, Intent(ctx, DiaryActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
        )
        for (a in items) {
            val ch = channelFor(a.kind)
            nm.createNotificationChannel(
                NotificationChannel(ch, L10n.t(nameKey(ch)), NotificationManager.IMPORTANCE_DEFAULT))
            val n = NotificationCompat.Builder(ctx, ch)
                .setSmallIcon(iconFor(a.kind))
                .setContentTitle(a.title.ifEmpty { L10n.t(nameKey(ch)) })
                .setContentText(a.text)
                .setStyle(NotificationCompat.BigTextStyle().bigText(a.text))
                .setContentIntent(if (a.kind == "diary_ask") diary else open)
                .setAutoCancel(true)
                .apply { if (a.kind == "food_party") addAction(plusAction(ctx)) }
                .build()
            runCatching { nm.notify(NOTIF_IDS[a.kind] ?: 52, n) }
        }
    }

    /** В застолье «+1» ставится прямо из уведомления — один тап, без экрана. */
    private fun plusAction(ctx: Context): NotificationCompat.Action =
        PendingIntent.getBroadcast(
            ctx, 3,
            Intent(ctx, FoodActionReceiver::class.java).setAction(FoodActionReceiver.ACTION_PLUS),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
        ).let { NotificationCompat.Action(0, L10n.t("al.plus"), it) }

    private fun nameKey(ch: String) = when (ch) {
        CH_ACT -> "al.ch.act"
        CH_STRESS -> "al.ch.stress"
        CH_FOOD -> "al.ch.food"
        else -> "al.ch.day"
    }

    private fun iconFor(kind: String): Int = when (kind) {
        "night" -> android.R.drawable.ic_menu_agenda
        "stress", "break" -> android.R.drawable.ic_menu_info_details
        "food_guests", "food_risk", "food_party", "food_weight",
        "streak_wait", "streak_milestone" -> android.R.drawable.ic_menu_edit
        else -> android.R.drawable.ic_menu_directions
    }

    private fun lng(v: Any?): Long? = (v as? Double)?.takeIf { it.isFinite() }?.toLong()
}
