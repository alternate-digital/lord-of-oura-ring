package io.github.paindespik.ourascan

import android.content.Context
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.os.SystemClock
import android.view.HapticFeedbackConstants
import android.view.MotionEvent
import android.view.View
import android.widget.Button
import android.widget.LinearLayout
import android.widget.TextView
import java.util.Calendar

/**
 * Общая основа графиков экрана «Сегодня»: высота в dp, подписи часов снизу, полоса подписей событий
 * сверху и курсор под пальцем (glass12): вертикальная линия + плашка «03:12 · бодрствование».
 */
abstract class ChartView(ctx: Context, private val heightDp: Int) : View(ctx) {
    protected val dp = ctx.resources.displayMetrics.density
    protected val fill = Paint(Paint.ANTI_ALIAS_FLAG)
    protected val text = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.GRAY
        textSize = 11 * ctx.resources.displayMetrics.scaledDensity
    }
    protected val labelH get() = text.textSize + 4 * dp
    /** Полоса сверху: подписи событий или плашка курсора. */
    protected val topH get() = labelH
    private var dark = false
    private val plate = Paint(Paint.ANTI_ALIAS_FLAG)
    private val plateText = Paint(Paint.ANTI_ALIAS_FLAG)

    private var cursorX = 0f
    private var cursorTxt: String? = null
    private var releasedAt = 0L          // 0 — палец на графике; иначе uptime отпускания
    private var downX = 0f
    private var downY = 0f

    /** Подписи на тёмно-синем фоне пузыря стекла (glass7). */
    fun onDark() { text.color = 0xFFB8C0D8.toInt(); dark = true }

    override fun onMeasure(widthMeasureSpec: Int, heightMeasureSpec: Int) {
        setMeasuredDimension(MeasureSpec.getSize(widthMeasureSpec), (heightDp * dp).toInt())
    }

    /** Текст курсора для точки x (координаты вью); null — графика нет. */
    protected open fun cursorText(x: Float): String? = null

    /** Строки событий под графиком («Пробуждения: …», «Стресс: …»); нет событий — пусто. */
    open fun eventsLine(): List<String> = emptyList()

    /** Палец в точке x (координаты вью). true — текст курсора сменился (повод для тика). */
    fun cursorAt(x: Float): Boolean {
        val t = cursorText(x)
        val changed = t != null && t != cursorTxt
        cursorX = x
        cursorTxt = t
        releasedAt = 0L
        invalidate()
        return changed
    }

    /** Палец отпущен: плашка гаснет через 2 с (проверка в отрисовке). */
    fun releaseCursor() {
        if (cursorTxt != null) releasedAt = SystemClock.uptimeMillis()
        invalidate()
    }

    /** Курсор виден: палец на графике или отпущен меньше 2 с назад. */
    protected fun cursorOn(): Boolean {
        if (cursorTxt == null) return false
        if (releasedAt != 0L && SystemClock.uptimeMillis() - releasedAt >= 2000) { cursorTxt = null; return false }
        return true
    }

    /** Линия курсора по [top, bottom] в пределах [lo, hi] и плашка с текстом в полосе topH. */
    protected fun drawCursor(c: Canvas, lo: Float, hi: Float, top: Float, bottom: Float) {
        val t = cursorTxt ?: return
        val x = cursorX.coerceIn(lo, hi)
        fill.color = if (dark) 0xFFE8ECF8.toInt() else 0xFF424242.toInt()
        c.drawRect(x - 0.5f * dp, top, x + 0.5f * dp, bottom, fill)
        plateText.textSize = text.textSize
        plateText.color = if (dark) 0xFF1B2440.toInt() else Color.WHITE
        plate.color = fill.color
        val pad = 4 * dp
        val w = plateText.measureText(t) + 2 * pad
        val l = labelLeft(x, w, 0f, width.toFloat())
        c.drawRoundRect(l, 0f, l + w, topH, 3 * dp, 3 * dp, plate)
        c.drawText(t, l + pad, topH / 2 + text.textSize / 3, plateText)
    }

    /** Подписи «HH:mm» событий в полосе topH над их началом (не больше 4, без наложений). */
    protected fun drawEventLabels(c: Canvas, xs: List<Float>, labels: List<String>, weights: List<Long>, lo: Float, hi: Float) {
        if (xs.isEmpty()) return
        val ws = labels.map { text.measureText(it) }
        val cands = xs.indices.map { LabelCand(xs[it], ws[it], weights[it]) }
        for (i in pickLabels(cands, lo, hi, gap = 4 * dp)) {
            c.drawText(labels[i], labelLeft(xs[i], ws[i], lo, hi), topH - 4 * dp + text.textSize / 3, text)
        }
    }

    /**
     * Касание на экране «Сегодня»: палец показывает курсор, горизонтальное ведение забирает жест у прокрутки,
     * вертикальное — отдаёт (прокрутка пришлёт CANCEL). Тик — при смене текста.
     */
    override fun onTouchEvent(e: MotionEvent): Boolean {
        when (e.actionMasked) {
            MotionEvent.ACTION_DOWN -> {
                if (cursorText(e.x) == null) return false
                downX = e.x; downY = e.y
                cursorAt(e.x)
                return true
            }
            MotionEvent.ACTION_MOVE -> {
                if (Math.abs(e.x - downX) > Math.abs(e.y - downY)) parent?.requestDisallowInterceptTouchEvent(true)
                if (cursorAt(e.x)) performHapticFeedback(HapticFeedbackConstants.CLOCK_TICK)
                return true
            }
            MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> {
                releaseCursor()
                postInvalidateDelayed(2050)
                return true
            }
        }
        return super.onTouchEvent(e)
    }

    /**
     * Подписи целых часов оси [t0, t1] (unix-секунды) в полосе x ∈ [left, left+w], каждые stepH часов;
     * подпись, задевающая [occupied], пропускается.
     */
    protected fun hourTicks(c: Canvas, t0: Long, t1: Long, left: Float, w: Float, stepH: Int,
                            occupied: List<ClosedFloatingPointRange<Float>> = emptyList()) {
        if (t1 <= t0) return
        val cal = Calendar.getInstance()
        cal.timeInMillis = t0 * 1000                           // следующий целый час по часам телефона
        cal.set(Calendar.MINUTE, 0); cal.set(Calendar.SECOND, 0); cal.set(Calendar.MILLISECOND, 0)
        cal.add(Calendar.HOUR_OF_DAY, 1)
        val y = height - 2 * dp
        val gap = 4 * dp
        while (cal.timeInMillis / 1000 <= t1) {
            val h = cal.get(Calendar.HOUR_OF_DAY)
            if (h % stepH == 0) {
                val x = left + (cal.timeInMillis / 1000 - t0).toFloat() / (t1 - t0) * w
                val s = "%02d".format(h)
                val tw = text.measureText(s)
                val lo = (x - tw / 2).coerceIn(left, left + w - tw)
                if (occupied.none { lo < it.endInclusive + gap && it.start < lo + tw + gap }) c.drawText(s, lo, y, text)
            }
            cal.add(Calendar.HOUR_OF_DAY, 1)
        }
    }

    protected fun step(t0: Long, t1: Long): Int {
        val hours = (t1 - t0) / 3600
        return if (hours > 10) 3 else if (hours > 5) 2 else 1
    }
}

/**
 * Гипнограмма: строки сверху вниз — бодрствование, REM, лёгкий, глубокий; X (нет данных) — пропуск.
 * glass12: над пробуждениями — их время, по краям оси — отбой и подъём, палец — время и стадия.
 */
class HypnogramView(ctx: Context) : ChartView(ctx, 124) {
    private var start = 0L
    private var epochS = 30
    private var stages = ""
    private var wakes: List<ChartEvent> = emptyList()

    fun set(s: Sleep) {
        start = s.hypStart ?: 0L
        epochS = s.epochS.coerceAtLeast(1)
        stages = s.hypStages
        wakes = if (start > 0) sleepWakes(start, epochS, stages) else emptyList()
        invalidate()
    }

    override fun eventsLine(): List<String> = listOfNotNull(wakesLine(wakes))

    private fun plotLeft() = text.measureText(L10n.t("tv.awake")) + 6 * dp

    override fun cursorText(x: Float): String? {
        if (start <= 0 || stages.isEmpty()) return null
        val left = plotLeft()
        return hypCursor(start, epochS, stages, (x - left) / (width - left))
    }

    override fun onDraw(c: Canvas) {
        if (stages.isEmpty()) return
        val rows = "WRLD"
        val colors = intArrayOf(0xFFF2C14E.toInt(), 0xFF6FA8DC.toInt(), 0xFF4F86C6.toInt(), 0xFF1F3A93.toInt())
        val names = arrayOf(L10n.t("tv.awake"), "REM", L10n.t("tv.light"), L10n.t("tv.deep"))
        val left = plotLeft()
        val plotW = width - left
        val top = topH
        val rowH = (height - labelH - top) / 4
        val w = plotW / stages.length
        for (r in 0 until 4) c.drawText(names[r], 0f, top + rowH * r + rowH / 2 + text.textSize / 3, text)
        var i = 0
        while (i < stages.length) {
            var j = i
            while (j < stages.length && stages[j] == stages[i]) j++
            val r = rows.indexOf(stages[i])
            if (r >= 0) {
                fill.color = colors[r]
                c.drawRect(left + i * w, top + rowH * r + 2 * dp, left + j * w, top + rowH * (r + 1) - 2 * dp, fill)
            }
            i = j
        }
        if (start > 0) {
            val end = start + stages.length.toLong() * epochS
            val span = (end - start).toFloat()
            // края оси: отбой слева, подъём справа
            val y = height - 2 * dp
            val a = hm(start); val aw = text.measureText(a)
            val b = hm(end); val bw = text.measureText(b)
            val occ = mutableListOf(left..left + aw)
            c.drawText(a, left, y, text)
            if (width - bw > left + aw + 4 * dp) { c.drawText(b, width - bw, y, text); occ += (width - bw)..width.toFloat() }
            hourTicks(c, start, end, left, plotW, step(start, end), occ)
            if (cursorOn()) drawCursor(c, left, width.toFloat(), top, height - labelH)
            else drawEventLabels(c, wakes.map { left + (it.start - start) / span * plotW }, wakes.map { hm(it.start) },
                wakes.map { it.weight }, left, width.toFloat())
        }
    }
}

/**
 * Стресс по 5-мин окнам: высота и цвет — зона 0–3 (0 восстановление … 3 стресс); серый — нет данных или движение.
 * glass12: над всплесками (зона ≥ 2 от 10 мин) — время начала, палец — время и зона.
 */
class StressView(ctx: Context) : ChartView(ctx, 134) {
    private var st: Stress? = null
    private var bursts: List<ChartEvent> = emptyList()

    fun set(s: Stress) { st = s; bursts = stressBursts(s.windows); invalidate() }

    override fun eventsLine(): List<String> = listOfNotNull(stressLine(bursts))

    override fun cursorText(x: Float): String? {
        val s = st ?: return null
        if (s.windows.isEmpty() || width <= 0) return null
        return stressCursor(s, x / width)
    }

    override fun onDraw(c: Canvas) {
        val s = st ?: return
        if (s.windows.isEmpty() || s.t1 <= s.t0) return
        val colors = intArrayOf(0xFF2A9D8F.toInt(), 0xFF7FC8A9.toInt(), 0xFFF3A65A.toInt(), 0xFFE4572E.toInt())
        val top = topH
        val plotH = height - labelH - top
        val bottom = top + plotH
        val span = (s.t1 - s.t0).toFloat()
        val bw = (300f / span * width).coerceAtLeast(1f)
        fill.color = 0x22888888
        for (k in 1..3) c.drawRect(0f, top + plotH * k / 4 - 0.5f * dp, width.toFloat(), top + plotH * k / 4 + 0.5f * dp, fill)
        for (w in s.windows) {
            val x = (w.t - s.t0) / span * width
            val z = w.zone
            if (z == null || z !in 0..3 || w.state != "ok") {
                fill.color = 0xFFBDBDBD.toInt()
                c.drawRect(x, bottom - 3 * dp, x + bw, bottom, fill)
            } else {
                fill.color = colors[z]
                c.drawRect(x, top + plotH * (1 - (z + 1) / 4f), x + bw, bottom, fill)
            }
        }
        val scale = hrScale(s.hr)
        if (scale != null) {
            val (lo, hi) = scale
            val y = { b: Int -> top + plotH * (1 - (b - lo).toFloat() / (hi - lo)) }
            hrLine.strokeWidth = 1.5f * dp
            for (seg in hrSegments(s.hr)) {
                // точка — середина окна 5 мин; одиночная точка — короткий штрих
                val pts = seg.map { (it.t + 150 - s.t0) / span * width to y(it.bpm) }
                if (pts.size == 1) c.drawLine(pts[0].first - 2 * dp, pts[0].second, pts[0].first + 2 * dp, pts[0].second, hrLine)
                else for (i in 1 until pts.size) c.drawLine(pts[i - 1].first, pts[i - 1].second, pts[i].first, pts[i].second, hrLine)
            }
        }
        hourTicks(c, s.t0, s.t1, 0f, width.toFloat(), step(s.t0, s.t1))
        if (cursorOn()) drawCursor(c, 0f, width.toFloat(), top, bottom)
        else {
            var right = width.toFloat()
            s.hr.takeIf { it.isNotEmpty() }?.let { hr ->
                val lbl = L10n.t("tv.hr", hr.minOf { it.bpm }, hr.maxOf { it.bpm })
                val w = text.measureText(lbl)
                val old = text.color
                text.color = HR_COLOR
                c.drawText(lbl, width - w, topH - 4 * dp + text.textSize / 3, text)
                text.color = old
                right = width - w - 4 * dp
            }
            drawEventLabels(c, bursts.map { (it.start - s.t0) / span * width }, bursts.map { hm(it.start) },
                bursts.map { it.weight }, 0f, right)
        }
    }

    private val hrLine = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = HR_COLOR; style = Paint.Style.STROKE; strokeCap = Paint.Cap.ROUND }

    private companion object { const val HR_COLOR = 0xFFD02AD0.toInt() }
}

/**
 * Полоса недели активности: 7 столбцов пн–вс, пунктир — дневная доля цели,
 * серый столбик — день без данных. Высота, как у графиков вкладки.
 */
class ActWeekView(ctx: Context) : View(ctx) {
    private val dp = ctx.resources.displayMetrics.density
    private val text = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.GRAY
        textSize = 11 * ctx.resources.displayMetrics.scaledDensity
    }
    private val bar = Paint(Paint.ANTI_ALIAS_FLAG)
    private val target = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = 0x66888888
        style = Paint.Style.STROKE
        strokeWidth = dp
        pathEffect = android.graphics.DashPathEffect(floatArrayOf(3 * dp, 3 * dp), 0f)
    }
    private var week: ActWeek? = null

    fun set(w: ActWeek) { week = w; invalidate() }

    override fun onMeasure(widthMeasureSpec: Int, heightMeasureSpec: Int) {
        setMeasuredDimension(MeasureSpec.getSize(widthMeasureSpec), (92 * dp).toInt())
    }

    override fun onDraw(c: Canvas) {
        val w = week ?: return
        val labels = L10n.t("tv.dow").split(",")
        val perDay = w.goal / 7.0
        val days = w.days
        val maxV = maxOf(perDay * 1.5, (days.maxOfOrNull { it ?: 0 } ?: 0) * 1.15, 10.0)
        val slot = width.toFloat() / 7
        val top = text.textSize + 4 * dp
        val bottom = height - text.textSize - 4 * dp
        val plotH = bottom - top
        for (i in 0 until 7) {
            val cx = slot * i + slot / 2
            val name = labels.getOrNull(i) ?: ""
            c.drawText(name, cx - text.measureText(name) / 2, height - 2 * dp, text)
            val v = days.getOrNull(i)
            if (v == null) {
                bar.color = 0x33888888
                c.drawRect(cx - slot * 0.3f, bottom - 4 * dp, cx + slot * 0.3f, bottom, bar)
                continue
            }
            val h = (v / maxV * plotH).toFloat().coerceAtLeast(if (v > 0) 2 * dp else 0f)
            bar.color = if (v > 0) 0xFF2ECC8F.toInt() else 0x33888888
            c.drawRect(cx - slot * 0.3f, bottom - h, cx + slot * 0.3f, bottom, bar)
            if (v > 0) {
                val s = v.toString()
                c.drawText(s, cx - text.measureText(s) / 2, bottom - h - 2 * dp, text)
            }
        }
        val y = bottom - (perDay / maxV * plotH).toFloat()
        c.drawRect(0f, y, width.toFloat(), y, target)
    }
}

/**
 * Отрезки нагрузки на вкладке «Сегодня»: строка с временем, минутами, MET и пульсом.
 * Без метки — вопрос «что это было?» и четыре кнопки; [onLabel] шлёт метку на сервер.
 */
class ActivitySegmentsView(ctx: Context, segments: List<ActSegment>, onLabel: (Long, String) -> Unit) :
    LinearLayout(ctx) {
    init {
        orientation = VERTICAL
        for (s in segments) {
            addView(TextView(ctx).apply {
                text = TodayText.segment(s)
                textSize = 14f
                setPadding(0, dp(6), 0, dp(2))
            })
            if (s.label != null) continue
            val row = LinearLayout(ctx).apply { orientation = HORIZONTAL }
            for (kind in KINDS) {
                row.addView(Button(ctx).apply {
                    text = TodayText.actLabel(kind)
                    isAllCaps = false
                    textSize = 12f
                    minHeight = 0
                    minimumHeight = 0
                    setPadding(dp(4), 0, dp(4), 0)
                    setOnClickListener { onLabel(s.start, kind) }
                }, LayoutParams(0, LayoutParams.WRAP_CONTENT, 1f))
            }
            addView(row)
        }
    }

    private fun dp(v: Int) = (v * resources.displayMetrics.density).toInt()

    companion object { val KINDS = listOf("house", "walk", "workout", "other") }
}

/** Сон за 7 ночей столбиками (часы) + красная линия нормы; ночь без данных — только подпись дня. */
class WeekView(ctx: Context) : ChartView(ctx, 130) {
    private var nights: List<WeekNight> = emptyList()
    private var norm: Double? = null
    private val dow get() = L10n.t("tv.dow").split(",")

    fun set(n: List<WeekNight>, normMin: Double?) { nights = n; norm = normMin; invalidate() }

    override fun onDraw(c: Canvas) {
        if (nights.isEmpty()) return
        val plotTop = labelH
        val plotH = height - 2 * labelH
        val maxMin = maxOf(nights.maxOf { it.totalMin ?: 0 }.toDouble(), norm ?: 0.0, 480.0)
        val slot = width.toFloat() / nights.size
        nights.forEachIndexed { i, n ->
            val cx = slot * i + slot / 2
            val d = runCatching { java.time.LocalDate.parse(n.night).dayOfWeek.value - 1 }.getOrNull()
            val label = d?.let { dow[it] } ?: n.night.takeLast(2)
            c.drawText(label, cx - text.measureText(label) / 2, height - 2 * dp, text)
            val t = n.totalMin ?: return@forEachIndexed
            val h = (t / maxMin * plotH).toFloat()
            fill.color = if (n.source == "ring") 0xFF4F86C6.toInt() else 0xFF9DB7DB.toInt()
            c.drawRect(cx - slot * 0.3f, plotTop + plotH - h, cx + slot * 0.3f, plotTop + plotH, fill)
            val v = "%.1f".format(t / 60.0).replace('.', ',')
            c.drawText(v, cx - text.measureText(v) / 2, plotTop + plotH - h - 3 * dp, text)
        }
        norm?.let {
            val y = (plotTop + plotH - it / maxMin * plotH).toFloat()
            fill.color = 0xFFE4572E.toInt()
            c.drawRect(0f, y - 0.75f * dp, width.toFloat(), y + 0.75f * dp, fill)
        }
    }
}
