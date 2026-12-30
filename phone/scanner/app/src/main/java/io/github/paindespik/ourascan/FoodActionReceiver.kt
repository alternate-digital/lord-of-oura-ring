package io.github.paindespik.ourascan

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.os.Handler
import android.os.Looper
import android.widget.Toast
import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import java.time.LocalDate

/**
 * Действие «+1» у уведомления о застолье (AppAlert): пишет отметку `plus` за сегодня
 * и показывает ответ сервера («1 из 2», «дальше безалкогольное или вода»).
 * Без сети тело запроса уходит в FoodQueue, досылает OuraWorker.
 */
class FoodActionReceiver : BroadcastReceiver() {
    override fun onReceive(ctx: Context, intent: Intent?) {
        if (intent?.action != ACTION_PLUS) return
        val app = ctx.applicationContext
        val prefs = app.getSharedPreferences("oura", Context.MODE_PRIVATE)
        val day = prefs.getString("today_json", null)?.let { TodayParser.parse(it) }?.day
            ?.takeIf { it.length == 10 } ?: LocalDate.now().toString()
        val body = JSONObject().put("day", day).put("kind", "plus").toString()
        val pending = goAsync()
        Thread {
            val resp = runCatching { runBlocking { Pusher.postMark(app, body) } }.getOrNull()
            if (resp == null) {
                FoodQueue.save(prefs, FoodQueue.add(FoodQueue.load(prefs), FoodQueue.Item(Pusher.FOOD_MARK_PATH, body)))
            } else {
                runCatching { runBlocking { Pusher.fetchToday(app) } }
            }
            val text = resp?.optString("text")?.takeIf { it.isNotBlank() } ?: L10n.t("f.plus_saved")
            Handler(Looper.getMainLooper()).post {
                runCatching { Toast.makeText(app, text, Toast.LENGTH_SHORT).show() }
            }
            pending.finish()
        }.start()
    }

    companion object {
        const val ACTION_PLUS = "io.github.paindespik.ourascan.FOOD_PLUS"
    }
}
