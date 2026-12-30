package io.github.paindespik.ourascan

import android.content.Context
import android.graphics.BlurMaskFilter
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.LinearGradient
import android.graphics.Paint
import android.graphics.RuntimeShader
import android.graphics.Shader
import android.os.Build
import android.os.SystemClock
import android.os.VibrationEffect
import android.os.Vibrator
import android.os.VibratorManager
import android.graphics.Path
import android.graphics.RadialGradient
import android.graphics.SweepGradient
import android.util.TypedValue
import android.graphics.Typeface
import android.graphics.RectF
import android.media.AudioAttributes
import android.media.MediaPlayer
import android.media.SoundPool
import androidx.work.ExistingWorkPolicy
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.WorkInfo
import androidx.work.WorkManager
import kotlinx.coroutines.runBlocking
import java.util.concurrent.TimeUnit
import android.view.MotionEvent
import android.view.VelocityTracker
import android.view.View
import kotlin.math.abs
import kotlin.math.atan2
import kotlin.math.cos
import kotlin.math.max
import kotlin.math.sin
import kotlin.math.exp
import kotlin.math.hypot
import kotlin.math.min
import kotlin.math.sqrt

/** Прототип «жидкое стекло» (ветка spike/glass): шейдер из assets/glass.agsl, вмятина-пружина под пальцем, хаптика,
 *  плавающие капли-меню со своими местами притяжения (Floaters, FloatCards), звуки лавы и пузырь настроек
 *  по двойному тапу; в раскрытых пузырях — графики «Сегодня» и плеер треков рекавери. */
class GlassView(ctx: Context) : View(ctx) {
    private val paint = Paint()
    private var error: String? = null
    private val shader: RuntimeShader? =
        if (Build.VERSION.SDK_INT >= 33) try {
            RuntimeShader(
                ctx.assets.open("glass.agsl").bufferedReader().use { it.readText() } +
                    "\nhalf4 main(float2 fc) { return half4(shade(fc)); }\n"
            )
        } catch (e: RuntimeException) { error = e.message?.take(200); null }
        else { error = L10n.t("glass.no_shader"); null }
    private val vib: Vibrator? = ctx.getSystemService(VibratorManager::class.java)?.defaultVibrator
    private val t0 = SystemClock.uptimeMillis()
    private var last = t0

    // пружина вмятины
    private var press = 0f
    private var pressV = 0f
    private var down = false
    private var tx = 0f
    private var ty = 0f
    // размешивание: смещение потока и его инерция
    private var fx = 0f
    private var fy = 0f
    private var fvx = 0f
    private var fvy = 0f
    private var lastTick = 0L
    private var dragAcc = 0f

    // плавающие капли-меню
    private var floaters = Floaters(FloatCards.homes(false))
    private var cards = FloatCards.cards(null)
    private var held: Floaters.Body? = null
    private var downAt = 0L
    private var downX = 0f
    private var downY = 0f
    private var moved = false
    private var fingerX = 0f
    private var fingerY = 0f
    private var vt: VelocityTracker? = null

    // звуки лавы: раскрытие 7.2, схлопывание 9.3, течёт 9.4 на 50 %; касание убрано
    private val prefs = ctx.getSharedPreferences("oura", Context.MODE_PRIVATE)
    private var soundOn = prefs.getBoolean("glass_sound", true)
    private var vol = prefs.getInt("glass_vol", 100)
    private var vibOn = prefs.getBoolean("glass_vib", true)
    // фон пузыря: непрозрачность, % и цвет
    private var bubbleAlpha = prefs.getInt("bubble_alpha", BubbleBg.DEFAULT_ALPHA)
    private var bubbleColor = prefs.getInt("bubble_color", BubbleBg.DEFAULT_COLOR)
    private val pool: SoundPool = SoundPool.Builder().setMaxStreams(4).setAudioAttributes(
        AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_ASSISTANCE_SONIFICATION)
            .setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION).build()).build()
    private val sOpen = pool.load(ctx, R.raw.lava_open, 1)
    private val sClose = pool.load(ctx, R.raw.lava_close, 1)
    private val sFlow = pool.load(ctx, R.raw.lava_flow, 1)
    private var flowStream = 0
    private var released = false

    // двойной тап по лаве — сильное возмущение и пузырь настроек
    private val dtap = DoubleTap(300L, ctx.resources.displayMetrics.density * 40f)
    private var setOpen = false
    private var setO = 0f
    private var setOV = 0f
    private var setFromX = 0f
    private var setFromY = 0f
    private var setDown = false
    private var syncing = false
    private var syncNote = ""
    // всплывающие надписи синхронизации: шевеление лавы запускает синхронизацию
    private class Shown(val t: SyncToast, val x: Float, val y: Float) {
        val c1 = t.text.toCharArray(); val c2 = t.sub.toCharArray()
    }
    private val toasts = ArrayList<Shown>()
    private var toastSeed = 0
    private var stirPath = 0f
    private val eight = ArrayList<Figure8.Pt>()   // след пальца по лаве — жест «восьмёрка» (задача 8)
    private var lastSyncEnd = 0L
    private var lastResult: Pair<String, String>? = null
    private val toastSize = TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_SP, 25f, ctx.resources.displayMetrics)
    private val toastP = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        textAlign = Paint.Align.CENTER
        typeface = AppFont.get(ctx)
    }
    private val toastBlur = Array(6) { i -> if (i == 0) null else BlurMaskFilter(toastSize * 0.05f * i, BlurMaskFilter.Blur.NORMAL) }
    private val toastW = FloatArray(64)
    private val rowBg = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = 0x1AFFFFFF }
    private val obsidian = ObsidianPainter(ctx.resources.displayMetrics.density)
    private var pressRow = -1
    private var pressAt = 0L
    private val rowRect = RectF()
    private val glow = ArrayList<Paint>()
    private val body = ArrayList<Paint>()
    private val spec = Paint(Paint.ANTI_ALIAS_FLAG)
    private val rim = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.STROKE; color = 0x70FFFFFF }
    private val tLabel = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = 0xCCFFFFFF.toInt(); textAlign = Paint.Align.CENTER }
    private val tValue = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.WHITE; textAlign = Paint.Align.CENTER; typeface = Typeface.create("sans-serif-light", Typeface.NORMAL)
    }
    private val tSub = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = 0xB0FFFFFF.toInt(); textAlign = Paint.Align.CENTER }
    private val tDet = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = 0xE6FFFFFF.toInt(); textAlign = Paint.Align.CENTER }
    private val sparkPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE; strokeCap = Paint.Cap.ROUND; strokeJoin = Paint.Join.ROUND; color = 0xE6FFFFFF.toInt()
    }
    private val sparkPath = Path()
    // раскрытие маслом
    private val oilPath = Path()
    private val rimM = android.graphics.Matrix()
    private val oil = Paint(Paint.ANTI_ALIAS_FLAG)
    private val oilRim = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.STROKE }
    private val oilGlow = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.STROKE }
    private val tWord = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.WHITE; textAlign = Paint.Align.CENTER; typeface = Typeface.create("sans-serif-medium", Typeface.NORMAL)
    }
    // графики «Сегодня» в раскрытых пузырях: отсоединённые ChartView рисуются в холст пузыря
    private var today: Today? = null
    private val hyp = HypnogramView(ctx).apply { onDark() }
    private val stressV = StressView(ctx).apply { onDark() }
    private val weekV = WeekView(ctx).apply { onDark() }
    private var hasHyp = false
    private var hasStress = false
    private var hasWeek = false
    private val chartBg = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = 0x50000000 }
    private val chartRect = RectF()
    /** Прямоугольники графиков раскрытых пузырей в этом кадре (экранные координаты, glass12). */
    private val chartHits = HashMap<ChartView, RectF>()
    /** График, которого касается палец: курсор вместо перетаскивания пузыря. */
    private var touchChart: ChartView? = null
    // треки рекавери играют прямо в пузыре «Рекавери»; геометрия строк — с последнего кадра
    private val trackLoading = HashMap<String, Int>()
    private val trackFailed = HashSet<String>()
    private val trackRows = ArrayList<Track>()
    private val trackYs = ArrayList<Float>()
    private val barYs = ArrayList<Float>()
    private val barLs = ArrayList<Float>()
    private val barWs = ArrayList<Float>()
    private val barBg = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = 0x33FFFFFF; strokeCap = Paint.Cap.ROUND }
    private val barFg = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = 0xFF6EFFB0.toInt(); strokeCap = Paint.Cap.ROUND }
    private val TRACK = 5
    // пузырь «Питание»: кнопки веса/запаса/гостей и «+1»
    private val F_WEIGHT = 0
    private val F_TREAT = 1
    private val F_GUESTS = 2
    private val F_PLUS = 3
    private val foodBtn = ArrayList<RectF>()
    // стресс по дням: null — день выбирается сам (StressDays.pick), иначе — выбран стрелками ‹ ›
    private var stressDay: String? = null
    private var stressSel: Stress? = null
    private var stressLoading = false
    private var stressErr = false
    /** Номер запроса дня: ответ на устаревший запрос (пролистали дальше) отбрасывается. */
    private var stressGen = 0
    private val stressPrevBtn = RectF()
    private val stressNextBtn = RectF()
    private var stressPrevDay: String? = null
    private var stressNextDay: String? = null
    private val foodBtnAct = ArrayList<Int>()
    // голос ассистента в пузыре «Самочувствие» (glass16): MediaPlayer как в MainActivity.onVoice
    private var voicePlayer: MediaPlayer? = null
    private var voiceId = -1L
    private var wantedVoice = -1L
    private val voiceLoading = HashSet<Long>()
    private val voiceFailed = HashSet<Long>()
    private val voiceRows = ArrayList<Voice>()
    private val voiceYs = ArrayList<Float>()
    private fun sp(v: Float) = TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_SP, v, resources.displayMetrics)

    private val fpsPaint = Paint().apply { color = 0x55FFFFFF; textSize = 28f; isAntiAlias = true }
    private var frames = 0
    private var fpsT = t0
    private var fps = 0

    init {
        if (Build.VERSION.SDK_INT >= 33) shader?.let { paint.shader = it }
        setBackgroundColor(Color.BLACK)
    }

    override fun onAttachedToWindow() {
        super.onAttachedToWindow()
        loadToday()
    }

    override fun onDetachedFromWindow() {
        released = true; flowStream = 0
        pool.release()
        stopVoice()
        super.onDetachedFromWindow()
    }

    // вернулись с экрана (вес, дневник…) — подхватить свежий today_json из prefs
    override fun onWindowFocusChanged(hasFocus: Boolean) {
        super.onWindowFocusChanged(hasFocus)
        if (hasFocus && prefs.contains("today_json")) loadToday()
    }

    private fun loadToday() {
        val today = prefs.getString("today_json", null)?.let { TodayParser.parse(it) }
        this.today = today
        cards = FloatCards.cards(today, ringAtMs = prefs.getLong("last_ok_unix", 0L) * 1000,
            serverAtMs = prefs.getLong(Pusher.SERVER_AT, 0L))
        // пузырь «Питание» появляется/исчезает вместе с планом на сервере — пересобрать капли под новое число
        val hasFood = today?.food != null
        if (floaters.bodies.size != FloatCards.homes(hasFood).size) {
            floaters = Floaters(FloatCards.homes(hasFood))
            if (width > 0) floaters.resize(width.toFloat(), height.toFloat())
        }
        if (width > 0) brushes()
        val s = today?.sleep
        hasHyp = s != null && s.hypStages.isNotEmpty()
        if (s != null && hasHyp) hyp.set(s)
        stressDay?.let { d -> StressDays.local(today, d)?.let { stressSel = it; stressErr = false; stressLoading = false } }
        applyStress()
        hasWeek = today?.week?.isNotEmpty() == true
        if (today != null && hasWeek) weekV.set(today.week, today.weekNormMin)
        // размер овала — важность: в норме мелкий, на что смотреть — крупнее остальных
        sizes()
    }

    private fun sizes() {
        val now = java.time.ZonedDateTime.now(java.time.ZoneId.systemDefault())
        val heard = prefs.getLong("voice_heard", 0L)
        val att = FloatCards.attention(today, now.hour + now.minute / 60f, heard)
        val sz = FloatCards.sizes(att, FloatCards.freshVoice(today, heard))
        for ((i, b) in floaters.bodies.withIndex()) b.size = sz[i]
    }

    override fun onSizeChanged(w: Int, h: Int, ow: Int, oh: Int) {
        floaters.resize(w.toFloat(), h.toFloat())
        brushes()
        val r0 = min(w, h) * 0.15f
        spec.shader = RadialGradient(0f, 0f, r0 * 0.3f, intArrayOf(0xCCFFFFFF.toInt(), 0x00FFFFFF), null, Shader.TileMode.CLAMP)
        rim.strokeWidth = r0 * 0.025f
        sparkPaint.strokeWidth = r0 * 0.035f
        oilRim.strokeWidth = r0 * 0.05f
        oilGlow.strokeWidth = r0 * 0.22f
        oilRim.shader = SweepGradient(0f, 0f, intArrayOf(0xFFFF6EC7.toInt(), 0xFF7AF0FF.toInt(), 0xFFFFE07A.toInt(),
            0xFF9D7BFF.toInt(), 0xFF6EFFB0.toInt(), 0xFFFF6EC7.toInt()), null)
    }

    /** Свечение и тело пузырей из цвета карточки; цвет «Заряда» меняется после синхронизации. */
    private fun brushes() {
        glow.clear(); body.clear()
        for ((i, b) in floaters.bodies.withIndex()) {
            val c = cards[i].tint and 0xFFFFFF
            val r = b.r
            glow += Paint(Paint.ANTI_ALIAS_FLAG).apply {
                shader = RadialGradient(0f, 0f, r * 1.45f, intArrayOf(0x66000000 or c, 0x22000000 or c, 0),
                    floatArrayOf(0.55f, 0.75f, 1f), Shader.TileMode.CLAMP)
            }
            // дымчатое стекло: тёмная середина (читается текст), к краю — цвет и френель
            body += Paint(Paint.ANTI_ALIAS_FLAG).apply {
                shader = RadialGradient(-0.25f * r, -0.3f * r, r * 1.35f,
                    intArrayOf(0x88000000.toInt() or (c shr 2 and 0x3F3F3F), 0x77000000 or (c shr 1 and 0x7F7F7F),
                        0x99000000.toInt() or c, 0xDD000000.toInt() or c),
                    floatArrayOf(0f, 0.55f, 0.85f, 1f), Shader.TileMode.CLAMP)
            }
        }
    }

    override fun onDraw(canvas: Canvas) {
        val now = SystemClock.uptimeMillis()
        val dt = ((now - last) / 1000f).coerceIn(0f, 0.05f)
        last = now
        step(dt)
        val sh = shader
        if (sh != null && Build.VERSION.SDK_INT >= 33) {
            sh.setFloatUniform("res", width.toFloat(), height.toFloat())
            sh.setFloatUniform("time", (now - t0) / 1000f)
            sh.setFloatUniform("touch", tx, ty)
            sh.setFloatUniform("press", press)
            sh.setFloatUniform("flow", fx, fy)
            sh.setFloatUniform("mood", 0f)
            canvas.drawPaint(paint)
        } else {
            val k = ((now - t0) % 20000) / 20000f
            paint.shader = LinearGradient(0f, height * k, width.toFloat(), height * (1 - k),
                intArrayOf(0xFF2A0A4A.toInt(), 0xFF0A5A6A.toInt(), 0xFF000000.toInt()), null, Shader.TileMode.MIRROR)
            canvas.drawPaint(paint)
        }
        val tt = (now - t0) / 1000f
        floaters.step(dt, tt)
        chartHits.clear()
        drawFloaters(canvas)
        drawSettings(canvas, tt)
        drawToasts(canvas, tt)
        frames++
        if (now - fpsT >= 1000) { fps = frames; frames = 0; fpsT = now }
        canvas.drawText("$fps fps", 24f, height - 32f, fpsPaint)
        error?.let { canvas.drawText(it, 24f, 80f, fpsPaint) }
        postInvalidateOnAnimation()
    }

    private fun drawFloaters(c: Canvas) {
        if (body.size != floaters.bodies.size) return
        val tt = (SystemClock.uptimeMillis() - t0) / 1000f
        // раскрытый рисуется последним — поверх остальных
        val order = floaters.bodies.indices.sortedBy { floaters.bodies[it].o }
        for (i in order) {
            val b = floaters.bodies[i]
            val card = cards[i]
            val r = b.r
            // одно слово в овале: шрифт от высоты овала, ширина — чтобы слово влезло
            val ry0 = r * b.grow
            tWord.textSize = max(sp(12f), ry0 * 0.42f)
            b.aspect = max(1.25f, (tWord.measureText(card.label) / 2f + ry0 * 0.28f) / ry0)
            val rx = floaters.rx(b); val ry = floaters.ry(b)
            val o = b.o.coerceIn(0f, 1f)
            if (o < 0.98f) drawGlass(c, i, b, rx, ry, 1f - o)
            if (o > 0.02f) drawOil(c, i, b, card, rx, ry, o, tt)
            if (o < 0.5f) {
                tWord.alpha = (255 * (1f - 2f * o)).toInt()
                c.drawText(card.label, b.x, b.y + tWord.textSize * 0.35f, tWord)
            }
        }
    }

    /** Свёрнутое состояние — дымчатый стеклянный овал. */
    private fun drawGlass(c: Canvas, i: Int, b: Floaters.Body, rx: Float, ry: Float, alpha: Float) {
        val r = b.r
        val sp = hypot(b.vx, b.vy)
        val st = 1f + min(0.22f, sp / 6000f)   // желе: тянется вдоль скорости
        val ang = Math.toDegrees(atan2(b.vy, b.vx).toDouble()).toFloat()
        val a = (255 * alpha).toInt()
        glow[i].alpha = a; body[i].alpha = a; rim.alpha = (0x70 * alpha).toInt(); spec.alpha = a
        c.save()
        c.translate(b.x, b.y)
        c.rotate(ang); c.scale(st, 1f / st); c.rotate(-ang)
        c.scale(rx / r, ry / r)
        // заряд ≤ 10 % и 2 дня без движения (idle2) — пузырь «дышит»
        val breathes = FloatCards.pulses(i, cards.getOrNull(i), today?.battery)
        if (breathes) {
            val k = FloatCards.pulse((SystemClock.uptimeMillis() - t0) / 1000f)
            c.scale(k, k)
            glow[i].alpha = (a * (0.6f + 4f * (k - 0.92f))).toInt().coerceIn(0, 255)
        }
        c.drawCircle(0f, 0f, r * 1.45f, glow[i])
        c.drawCircle(0f, 0f, r, body[i])
        c.drawCircle(0f, 0f, r * 0.985f, rim)
        c.save(); c.translate(-0.38f * r, -0.45f * r); c.scale(1.3f, 0.6f); c.rotate(-35f)
        c.drawCircle(0f, 0f, r * 0.3f, spec)
        c.restore()
        c.restore()
    }

    /** Раскрытие — растекающееся масло: край колышется, по кромке плёнка, внутри текст и график. */
    private fun drawOil(c: Canvas, i: Int, b: Floaters.Body, card: FloatCards.Card, rx: Float, ry: Float, o: Float, t: Float) {
        oilBlob(c, b.x, b.y, rx, ry, o, b.oV, t, i, cards[i].tint and 0xFFFFFF)
        if (i == 2) { stressPrevBtn.setEmpty(); stressNextBtn.setEmpty() }
        if (o < 0.35f) return
        // не влезло — пятно растягивается, пока не влезет или не займёт почти весь экран
        if (drawOilText(c, i, b, card, rx, ry, o) && b.open && o > 0.95f) b.stretch = min(1f, b.stretch + 0.03f)
    }

    /** Что-то из содержимого раскрытого пузыря не поместилось в этом кадре. */
    private var cut = false

    /** Масляное пятно: колышущийся край, тёмная середина, радужная плёнка по кромке; контур остаётся в oilPath. */
    private fun oilBlob(c: Canvas, cx: Float, cy: Float, rx: Float, ry: Float, o: Float, oV: Float, t: Float, seed: Int, tint: Int) {
        oilPath.reset()
        val n = 72
        val amp = 0.025f + 0.06f * (1f - o) + 0.04f * abs(oV).coerceAtMost(1f)
        for (k in 0..n) {
            val th = (2 * Math.PI * k / n).toFloat()
            val w = 1f + amp * (sin(3 * th + t * 1.3f + seed) * 0.6f + sin(5 * th - t * 0.9f) * 0.3f + sin(2 * th + t * 0.5f) * 0.4f)
            val x = cx + rx * w * cos(th); val y = cy + ry * w * sin(th)
            if (k == 0) oilPath.moveTo(x, y) else oilPath.lineTo(x, y)
        }
        oilPath.close()
        val a = min(1f, o * 1.6f)
        oil.shader = RadialGradient(cx, cy - ry * 0.3f, max(rx, ry) * 1.2f,
            // фон под текстом — цвет и прозрачность из настроек, у кромки — отсвет цвета капли
            BubbleBg.fill(bubbleAlpha, bubbleColor, tint),
            floatArrayOf(0f, 0.7f, 1f), Shader.TileMode.CLAMP)
        oil.alpha = (255 * a).toInt()
        oilGlow.color = (0x55 shl 24) or tint; oilGlow.alpha = (0x55 * a).toInt()
        c.drawPath(oilPath, oilGlow)
        c.drawPath(oilPath, oil)
        oilRim.alpha = (220 * a).toInt()
        rimM.setRotate(t * 25f); rimM.postTranslate(cx, cy)   // плёнка бежит по кромке
        oilRim.shader?.setLocalMatrix(rimM)
        c.drawPath(oilPath, oilRim)
    }

    /** true — что-то не влезло. */
    private fun drawOilText(c: Canvas, i: Int, b: Floaters.Body, card: FloatCards.Card, rx: Float, ry: Float, o: Float): Boolean {
        // текст: подробности 18 sp, перенос по ширине овала на высоте строки
        cut = false
        val ta = ((o - 0.35f) / 0.5f).coerceIn(0f, 1f)
        c.save(); c.clipPath(oilPath)
        val wText = rx * 1.6f
        var y = b.y - ry * 0.78f
        tLabel.textSize = sp(16f); tLabel.alpha = (0xCC * ta).toInt()
        y += tLabel.textSize; c.drawText(card.label, b.x, y, tLabel)
        tValue.textSize = sp(44f); tValue.alpha = (255 * ta).toInt()
        y += tValue.textSize * 1.05f
        // длинное слово («восстановление») ужимается до ширины пятна на этой высоте
        val ey = ((y - tValue.textSize * 0.35f - b.y) / ry).coerceIn(-0.98f, 0.98f)
        val fit = min(wText, 2f * rx * sqrt(1f - ey * ey) * 0.86f)
        val vw = tValue.measureText(card.value)
        if (vw > fit) tValue.textSize *= fit / vw
        c.drawText(card.value, b.x, y, tValue)
        if (i == 2) drawStressArrows(c, b, rx, ry, y, min(vw, fit), wText, ta)
        if (card.sub.isNotEmpty()) {
            tSub.textSize = sp(16f); tSub.alpha = (0xB0 * ta).toInt()
            y += tSub.textSize * 1.4f
            c.drawText(ellipsize(card.sub, tSub, spanW(b, rx, ry, y - tSub.textSize, y, wText).coerceAtLeast(sp(80f))), b.x, y, tSub)
        }
        val bottom = b.y + ry * 0.92f
        when (i) {
            0 -> {   // сон: гипнограмма, фазы и неделя, как на «Сегодня»
                val stg = today?.sleep?.let { TodayText.stageLines(it) }.orEmpty()
                if (hasHyp) {
                    val ny = chart(c, hyp, b, rx, ry, y + sp(12f), sp(106f), wText, ta, bottom)
                    if (ny == null) cut = true else {
                        tSub.textSize = sp(12f); tSub.alpha = (0xB0 * ta).toInt()
                        y = lines(c, stg + hyp.eventsLine(), tSub, tSub.textSize * 1.3f, b, rx, ry, ny + sp(4f), wText, bottom)
                    }
                } else if (stg.isNotEmpty()) {
                    tSub.textSize = sp(12f); tSub.alpha = (0xB0 * ta).toInt()
                    y = lines(c, stg, tSub, tSub.textSize * 1.3f, b, rx, ry, y + sp(10f), wText, bottom)
                }
                if (hasWeek && y + sp(30f) + sp(100f) > bottom) cut = true
                if (hasWeek && y + sp(30f) + sp(100f) <= bottom) {
                    tSub.textSize = sp(13f); tSub.alpha = (0xB0 * ta).toInt()
                    y += sp(26f); c.drawText(L10n.t("glass.week_sleep"), b.x, y, tSub)
                    y = chart(c, weekV, b, rx, ry, y + sp(8f), sp(100f), wText, ta, bottom) ?: y.also { cut = true }
                }
            }
            2 -> if (hasStress) {
                val ny = chart(c, stressV, b, rx, ry, y + sp(12f), sp(114f), wText, ta, bottom)
                if (ny == null) cut = true else {
                    y = ny + sp(4f)
                    tSub.textSize = sp(12f); tSub.alpha = (0xB0 * ta).toInt()
                    y = lines(c, stressV.eventsLine() + listOf(L10n.t("glass.stress_legend")),
                        tSub, tSub.textSize * 1.3f, b, rx, ry, y, wText, bottom)
                }
            }
            TRACK -> y = drawTracks(c, b, rx, ry, y + sp(14f), wText, ta, bottom)
            FloatCards.VOICE -> y = drawVoices(c, b, rx, ry, y + sp(14f), wText, ta, bottom)
            FloatCards.FOOD -> y = drawFood(c, b, rx, ry, y + sp(14f), wText, ta, bottom)
        }
        if (!(i == 2 && hasStress) && card.spark.size > 1) {
            val hS = sp(56f)
            sparkPaint.alpha = (0xE6 * ta).toInt(); sparkPaint.strokeWidth = sp(2.5f)
            y += sp(14f); drawSpark(c, card.spark, b.x, y, wText, hS); y += hS
        }
        tDet.textSize = sp(18f); tDet.alpha = (0xE6 * ta).toInt()
        y += tDet.textSize * 0.6f
        lines(c, card.details, tDet, tDet.textSize * 1.3f, b, rx, ry, y, wText, bottom)
        c.restore()
        return cut
    }

    /** Абзацы с переносом по ширине овала на высоте каждой строки; не влезло — cut. Вернёт новый y. */
    private fun lines(c: Canvas, paras: List<String>, p: Paint, lh: Float, b: Floaters.Body, rx: Float, ry: Float,
                      top: Float, wText: Float, bottom: Float): Float {
        var y = top
        for (para in paras) {
            var rest = para.trim()
            while (rest.isNotEmpty()) {
                val w = spanW(b, rx, ry, y, y + lh, wText)
                if (y + lh > bottom || w < sp(110f)) { cut = true; return y }
                val (part, tail) = takeLine(rest, p, w)
                y += lh; c.drawText(part, b.x, y, p); rest = tail
            }
        }
        return y
    }

    /** Первая строка шириной не больше w (слово длиннее — с многоточием) и остаток. */
    private fun takeLine(s: String, p: Paint, w: Float): Pair<String, String> {
        val words = s.split(' ').filter { it.isNotEmpty() }
        var n = 1
        while (n < words.size && p.measureText(words.subList(0, n + 1).joinToString(" ")) <= w) n++
        val head = words.subList(0, n).joinToString(" ")
        return ellipsize(head, p, w) to words.subList(n, words.size).joinToString(" ")
    }

    /** Ширина полосы [top, bottom] внутри овала, не шире текста; 0 — не влезает. */
    private fun spanW(b: Floaters.Body, rx: Float, ry: Float, top: Float, bottom: Float, wText: Float): Float {
        val e = max(abs(top - b.y), abs(bottom - b.y)) / ry
        if (e >= 0.98f) return 0f
        return min(wText, 2f * rx * sqrt(1f - e * e) * 0.88f)
    }

    /** График в пузыре на тёмной подложке; вернёт низ графика или null, если не влез. */
    private fun chart(c: Canvas, v: View, b: Floaters.Body, rx: Float, ry: Float, top: Float, h: Float,
                      wText: Float, ta: Float, bottom: Float): Float? {
        if (top + h > bottom) return null
        val w = spanW(b, rx, ry, top, top + h, wText)
        if (w < sp(120f)) return null
        val wi = w.toInt(); val hi = h.toInt()
        if (v.width != wi || v.height != hi) v.layout(0, 0, wi, hi)
        val pad = sp(6f)
        chartRect.set(b.x - w / 2 - pad, top - pad, b.x + w / 2 + pad, top + h + pad)
        chartBg.alpha = (0x50 * ta).toInt()
        c.drawRoundRect(chartRect, sp(10f), sp(10f), chartBg)
        val save = if (ta < 0.99f) c.saveLayerAlpha(chartRect, (255 * ta).toInt()) else c.save()
        c.translate(b.x - w / 2, top)
        v.draw(c)
        c.restoreToCount(save)
        if (v is ChartView && b.open) chartHits[v] = RectF(b.x - w / 2, top, b.x + w / 2, top + h)
        return top + h
    }

    // ── треки рекавери в пузыре ──
    private fun trackFile(t: Track) = java.io.File(java.io.File(context.filesDir, Recovery.DIR), Recovery.fileName(t))
    private fun downloaded(t: Track) = trackFile(t).length() == t.size
    private fun durOf(t: Track): Int =
        RecoveryPlayerService.snapshot()?.takeIf { it.id == t.id }?.durMs?.takeIf { it > 0 } ?: (t.durationS * 1000).toInt()

    /** Строки треков: подпись-кнопка, название и время, полоса прогресса (тап — перемотка). */
    private fun drawTracks(c: Canvas, b: Floaters.Body, rx: Float, ry: Float, top: Float, wText: Float, ta: Float, bottom: Float): Float {
        trackRows.clear(); trackYs.clear(); barYs.clear(); barLs.clear(); barWs.clear()
        val list = today?.recovery ?: return top
        val snap = RecoveryPlayerService.snapshot()
        val hh = sp(32f)
        var y = top
        for (t in list) {
            if (y + 2 * hh > bottom) { cut = true; break }
            val w = spanW(b, rx, ry, y, y + 2 * hh, wText)
            if (w < sp(140f)) { cut = true; break }
            val here = snap?.takeIf { it.id == t.id }
            val dur = here?.durMs?.takeIf { it > 0 } ?: (t.durationS * 1000).toInt()
            val have = here != null || downloaded(t)
            val pos = here?.posMs ?: Recovery.resumeAt(RecoveryPlayerService.savedPos(context, t.id), dur)
            rowRect.set(b.x - w / 2, y, b.x + w / 2, y + 2 * hh)
            rowBg.alpha = ((if (here != null) 0x34 else 0x1A) * ta).toInt()
            c.drawRoundRect(rowRect, sp(14f), sp(14f), rowBg)
            tDet.textSize = sp(17f); tDet.alpha = (0xF0 * ta).toInt()
            c.drawText(GlassTracks.label(trackLoading[t.id], t.id in trackFailed, here?.playing, have, pos, t.size),
                b.x, y + hh * 0.78f, tDet)
            tSub.textSize = sp(13f); tSub.alpha = (0xB0 * ta).toInt()
            c.drawText(ellipsize("${t.title} · ${Recovery.clock(pos)} / ${Recovery.clock(dur)}", tSub, w - sp(24f)),
                b.x, y + hh * 1.38f, tSub)
            val bl = b.x - w / 2 + sp(16f); val bw = w - sp(32f); val by = y + 2 * hh - sp(8f)
            barBg.strokeWidth = sp(3f); barFg.strokeWidth = sp(3f)
            barBg.alpha = (0x33 * ta).toInt(); barFg.alpha = (255 * ta).toInt()
            c.drawLine(bl, by, bl + bw, by, barBg)
            val sh = if (have) GlassTracks.share(pos, dur) else trackLoading[t.id]?.let { it / 100f } ?: 0f
            if (sh > 0f) c.drawLine(bl, by, bl + bw * sh, by, barFg)
            trackRows += t; trackYs += y + hh; barYs += by; barLs += bl; barWs += bw
            y += 2 * hh + sp(10f)
        }
        return y
    }

    /** Тап в раскрытом «Рекавери»: полоса — перемотка, строка — слушать/пауза/скачать; true — тап занят. */
    private fun tracksTap(x: Float, y: Float): Boolean {
        val k = GlassTracks.rowAt(y, trackYs, sp(32f))
        if (k < 0 || k >= trackRows.size) return false
        val pad = sp(16f)
        if (x < barLs[k] - pad || x > barLs[k] + barWs[k] + pad) return false
        val t = trackRows[k]
        val have = RecoveryPlayerService.snapshot()?.id == t.id || downloaded(t)
        if (have && abs(y - barYs[k]) <= sp(10f)) trackSeek(t, GlassTracks.seekMs(x, barLs[k], barWs[k], durOf(t)))
        else trackTap(t)
        haptic(VibrationEffect.Composition.PRIMITIVE_TICK, 0.5f)
        return true
    }

    /** Как onTrack в MainActivity: играющий — пауза/продолжить; скачанный — играть; нет файла — скачать и играть. */
    private fun trackTap(t: Track) {
        stopVoice()
        if (RecoveryPlayerService.snapshot()?.id == t.id) {
            RecoveryPlayerService.send(context, RecoveryPlayerService.ACTION_TOGGLE); return
        }
        if (t.id in trackLoading) return
        if (downloaded(t)) { RecoveryPlayerService.play(context, t, trackFile(t)); return }
        trackFailed.remove(t.id)
        trackLoading[t.id] = 0
        val app = context.applicationContext
        Thread {
            val f = runCatching {
                runBlocking { Pusher.fetchTrack(app, t) { pct -> post { if (t.id in trackLoading) trackLoading[t.id] = pct } } }
            }.getOrNull()
            post {
                trackLoading.remove(t.id)
                if (f == null) trackFailed.add(t.id) else if (!released) RecoveryPlayerService.play(app, t, f)
            }
        }.start()
    }

    // ── голос ассистента в пузыре «Самочувствие» (glass16) ──
    /** Строки комментариев: кнопка с подписью, день и время прослушивания, полоса прогресса. */
    private fun drawVoices(c: Canvas, b: Floaters.Body, rx: Float, ry: Float, top: Float, wText: Float, ta: Float, bottom: Float): Float {
        voiceRows.clear(); voiceYs.clear()
        val list = today?.voice?.sortedByDescending { it.id } ?: return top
        val hh = sp(32f)
        var y = top
        for (v in list) {
            if (y + 2 * hh > bottom) { cut = true; break }
            val w = spanW(b, rx, ry, y, y + 2 * hh, wText)
            if (w < sp(140f)) { cut = true; break }
            val p = voicePlayer?.takeIf { voiceId == v.id }
            val playing = p?.let { runCatching { it.isPlaying }.getOrDefault(false) }
            rowRect.set(b.x - w / 2, y, b.x + w / 2, y + 2 * hh)
            rowBg.alpha = ((if (p != null) 0x34 else 0x1A) * ta).toInt()
            c.drawRoundRect(rowRect, sp(14f), sp(14f), rowBg)
            tDet.textSize = sp(17f); tDet.alpha = (0xF0 * ta).toInt()
            c.drawText(ellipsize(FloatCards.voiceRow(v, v.id in voiceLoading, v.id in voiceFailed, playing), tDet, w - sp(16f)),
                b.x, y + hh * 0.78f, tDet)
            val dur = (v.durationS * 1000).toInt()
            val pos = p?.let { runCatching { it.currentPosition }.getOrDefault(0) } ?: 0
            val day = v.day.takeIf { it.length == 10 }?.let { "${it.substring(8)}.${it.substring(5, 7)}" } ?: v.day
            tSub.textSize = sp(13f); tSub.alpha = (0xB0 * ta).toInt()
            c.drawText(if (p != null) "$day · ${Recovery.clock(pos)} / ${Recovery.clock(dur)}" else day, b.x, y + hh * 1.38f, tSub)
            if (p != null) {
                val bl = b.x - w / 2 + sp(16f); val bw = w - sp(32f); val by = y + 2 * hh - sp(8f)
                barBg.strokeWidth = sp(3f); barFg.strokeWidth = sp(3f)
                barBg.alpha = (0x33 * ta).toInt(); barFg.alpha = (255 * ta).toInt()
                c.drawLine(bl, by, bl + bw, by, barBg)
                val sh = GlassTracks.share(pos, dur)
                if (sh > 0f) c.drawLine(bl, by, bl + bw * sh, by, barFg)
            }
            voiceRows += v; voiceYs += y + hh
            y += 2 * hh + sp(10f)
        }
        return y
    }

    /** Тап по строке комментария в раскрытом «Самочувствии»; true — тап занят. */
    private fun voicesTap(y: Float): Boolean {
        val k = GlassTracks.rowAt(y, voiceYs, sp(32f))
        if (k < 0 || k >= voiceRows.size) return false
        onVoice(voiceRows[k].id)
        haptic(VibrationEffect.Composition.PRIMITIVE_TICK, 0.5f)
        return true
    }

    // ── стресс по дням: подпись дня в карточке, стрелки ‹ › у минут ──
    /** Показываемый день стресса: график, карточка пузыря 2. */
    private fun applyStress() {
        val t = today
        val d = stressDay
        val shown = if (d == null) StressDays.pick(t) else stressSel
        hasStress = StressDays.usable(shown)
        if (hasStress) stressV.set(shown!!)
        if (cards.size <= 2) return
        val note = when { d == null || shown != null -> null; stressLoading -> L10n.t("sd.loading"); stressErr -> L10n.t("sd.failed"); else -> null }
        cards = cards.toMutableList().also { it[2] = FloatCards.stressCard(shown, t?.day ?: "", d ?: shown?.day, note) }
    }

    /** День, который сейчас в пузыре стресса. */
    private fun stressShownDay(): String? = stressDay ?: today?.let { t -> StressDays.pick(t)?.day?.ifEmpty { null } ?: t.day }

    /** Перейти к дню [day]: из /ingest/today, если он там есть, иначе — запрос GET /ingest/stress. */
    private fun stressGo(day: String) {
        val t = today ?: return
        stressDay = day
        val gen = ++stressGen
        stressErr = false
        val loc = StressDays.local(t, day)
        if (loc != null) { stressLoading = false; stressSel = loc; applyStress(); invalidate(); return }
        stressSel = null; stressLoading = true; applyStress(); invalidate()
        val app = context.applicationContext
        Thread {
            val st = runCatching { runBlocking { Pusher.fetchStress(app, day) } }.getOrNull()
            post {
                if (released || gen != stressGen) return@post
                stressLoading = false
                if (st == null) stressErr = true else stressSel = st
                applyStress(); invalidate()
            }
        }.start()
    }

    /** Пузырь стресса схлопнут — снова сам выбирает день. */
    private fun stressAuto() {
        if (stressDay == null) return
        stressDay = null; stressSel = null; stressLoading = false; stressErr = false; stressGen++
        applyStress()
    }

    /** Стрелки по бокам минут; недоступная — тусклая и без касания. */
    private fun drawStressArrows(c: Canvas, b: Floaters.Body, rx: Float, ry: Float, yBase: Float, valueW: Float, wText: Float, ta: Float) {
        val t = today
        val day = stressShownDay()
        stressPrevDay = if (t != null && day != null) StressDays.prev(day, t.day) else null
        stressNextDay = if (t != null && day != null) StressDays.next(day, t.day) else null
        val hh = sp(56f)
        val top = yBase - hh * 0.75f
        val half = min(spanW(b, rx, ry, top, top + hh, wText) / 2f, max(valueW / 2f + sp(52f), sp(90f)))
        if (half < valueW / 2f + sp(24f)) { stressPrevBtn.setEmpty(); stressNextBtn.setEmpty(); return }
        tValue.textSize = sp(40f)
        for ((rect, target, glyph, sign) in listOf(
            Quad(stressPrevBtn, stressPrevDay, "‹", -1f), Quad(stressNextBtn, stressNextDay, "›", 1f))) {
            val cx = b.x + sign * (half - hh / 2f)
            rect.set(cx - hh / 2f, top, cx + hh / 2f, top + hh)
            tValue.alpha = ((if (target != null) 0xE6 else 0x40) * ta).toInt()
            c.drawText(glyph, cx, yBase, tValue)
        }
    }

    private data class Quad(val rect: RectF, val day: String?, val glyph: String, val sign: Float)

    /** Тап по стрелке в раскрытом «Стрессе»; true — тап занят (и по тусклой стрелке, чтобы пузырь не схлопнулся). */
    private fun stressTap(x: Float, y: Float): Boolean {
        val day = when {
            stressPrevBtn.contains(x, y) -> stressPrevDay ?: return true
            stressNextBtn.contains(x, y) -> stressNextDay ?: return true
            else -> return false
        }
        haptic(VibrationEffect.Composition.PRIMITIVE_TICK, 0.5f)
        stressGo(day)
        return true
    }

    // ── пузырь «Питание»: ряд кнопок, в день застолья — ещё «+1» ──
    private fun drawFood(c: Canvas, b: Floaters.Body, rx: Float, ry: Float, top: Float, wText: Float, ta: Float, bottom: Float): Float {
        foodBtn.clear(); foodBtnAct.clear()
        val f = today?.food ?: return top
        val labels = ArrayList<Pair<String, Int>>()
        labels += L10n.t("f.weight") to F_WEIGHT
        labels += L10n.t("f.treat") to F_TREAT
        labels += L10n.t("f.guests") to F_GUESTS
        val g = f.guests
        if (g != null && g.limit != null) labels += L10n.t("f.plus", g.count, g.limit) to F_PLUS
        val hh = sp(42f)
        if (top + hh > bottom) { cut = true; return top }
        val w = spanW(b, rx, ry, top, top + hh, wText)
        if (w < sp(200f)) { cut = true; return top }
        val pad = sp(4f)
        val n = labels.size
        val bw = (w - pad * (n - 1)) / n
        var x0 = b.x - w / 2
        for ((label, act) in labels) {
            val rect = RectF(x0, top, x0 + bw, top + hh)
            rowBg.alpha = (0x1A * ta).toInt()
            c.drawRoundRect(rect, sp(14f), sp(14f), rowBg)
            tDet.textSize = sp(if (act == F_PLUS) 19f else 15f)
            tDet.alpha = (0xF0 * ta).toInt()
            c.drawText(ellipsize(label, tDet, bw - sp(14f)), rect.centerX(), top + hh * 0.74f, tDet)
            foodBtn += rect; foodBtnAct += act
            x0 += bw + pad
        }
        return top + hh + sp(12f)
    }

    /** Тап по кнопке в раскрытом «Питании»; true — тап занят. */
    private fun foodTap(x: Float, y: Float): Boolean {
        for (i in foodBtn.indices) if (foodBtn[i].contains(x, y)) {
            when (foodBtnAct[i]) {
                F_WEIGHT -> openFood("weight")
                F_TREAT -> openFood("treat")
                F_GUESTS -> openFood("guests")
                F_PLUS -> foodPlus()
            }
            haptic(VibrationEffect.Composition.PRIMITIVE_TICK, 0.5f)
            return true
        }
        return false
    }

    private fun openFood(mode: String) {
        stopVoice()
        context.startActivity(android.content.Intent(context, FoodActivity::class.java).putExtra("mode", mode))
    }

    /** «+1» в день застолья — отметка plus; без сети кладётся в FoodQueue, пузырь обновляется после ответа. */
    private fun foodPlus() {
        val app = context.applicationContext
        val day = today?.day ?: return
        val body = "{\"day\":\"$day\",\"kind\":\"plus\"}"
        Thread {
            val ok = Config.configured(app) && runCatching { runBlocking { Pusher.postMark(app, body) } }.getOrNull() != null
            if (!ok) {
                val p = app.getSharedPreferences("oura", Context.MODE_PRIVATE)
                FoodQueue.save(p, FoodQueue.add(FoodQueue.load(p), FoodQueue.Item(Pusher.FOOD_MARK_PATH, body)))
            } else {
                val json = runCatching { runBlocking { Pusher.fetchToday(app) } }.getOrNull()
                post { if (json != null) loadToday() }
            }
        }.start()
    }

    /** Как MainActivity.onVoice: тот же — пауза/продолжение; другой — остановить, скачать и играть. */
    private fun onVoice(id: Long) {
        val p = voicePlayer
        if (p != null && voiceId == id) {
            runCatching {
                if (p.isPlaying) p.pause()
                else { RecoveryPlayerService.send(context, RecoveryPlayerService.ACTION_PAUSE); p.start() }
            }
            return
        }
        stopVoice()
        wantedVoice = id
        voiceFailed.remove(id)
        if (id in voiceLoading) return
        voiceLoading.add(id)
        val app = context.applicationContext
        Thread {
            val f = runCatching { runBlocking { Pusher.fetchVoice(app, id) } }.getOrNull()
            post {
                voiceLoading.remove(id)
                if (released) return@post
                if (f == null) voiceFailed.add(id) else if (wantedVoice == id) playVoice(id, f)
            }
        }.start()
    }

    private fun playVoice(id: Long, f: java.io.File) {
        stopVoice()
        val mp = MediaPlayer()
        try {
            mp.setDataSource(f.path)
            mp.setOnCompletionListener { stopVoice() }
            mp.prepare()
            RecoveryPlayerService.send(context, RecoveryPlayerService.ACTION_PAUSE)
            mp.start()
            voicePlayer = mp
            voiceId = id
            // начал слушать — пузырь «Самочувствие» больше не зовёт
            if (id > prefs.getLong("voice_heard", 0L)) { prefs.edit().putLong("voice_heard", id).apply(); sizes() }
        } catch (e: Exception) {
            mp.release()
            f.delete()
            voiceFailed.add(id)
        }
    }

    private fun stopVoice() {
        voicePlayer?.let { runCatching { it.stop() }; it.release() }
        voicePlayer = null
        voiceId = -1L
    }

    /** Как onSeek в MainActivity: играющий — перемотка; скачанный — новое место старта. */
    private fun trackSeek(t: Track, ms: Int) {
        if (RecoveryPlayerService.snapshot()?.id == t.id)
            RecoveryPlayerService.send(context, RecoveryPlayerService.ACTION_SEEK, ms)
        else RecoveryPlayerService.savePos(context, t.id, ms)
    }

    private fun drawSpark(c: Canvas, z: List<Int?>, cx: Float, top: Float, w: Float, h: Float) {
        sparkPath.reset()
        var pen = false
        for ((k, v) in z.withIndex()) {
            if (v == null) { pen = false; continue }
            val x = cx - w / 2 + w * k / (z.size - 1)
            val y = top + h - h * v / 3f
            if (pen) sparkPath.lineTo(x, y) else sparkPath.moveTo(x, y)
            pen = true
        }
        c.drawPath(sparkPath, sparkPaint)
    }

    private fun ellipsize(s: String, p: Paint, w: Float): String {
        if (p.measureText(s) <= w) return s
        var n = s.length
        while (n > 1 && p.measureText(s, 0, n) + p.measureText("…") > w) n--
        return s.substring(0, n) + "…"
    }

    private fun step(dt: Float) {
        // капля под пальцем вдавливает лаву
        held?.let { tx = it.x; ty = it.y }
        // брошенные капли размешивают лаву
        val s0 = minOf(width, height).coerceAtLeast(1).toFloat()
        for (b in floaters.bodies) if (!b.held) { fvx -= b.vx / s0 * 0.25f * dt; fvy -= b.vy / s0 * 0.25f * dt }
        // недодемпфированная пружина: после отпускания стекло дрожит, как желе
        val target = if (held != null) 0.6f else if (down) 1f else 0f
        pressV += ((target - press) * 140f - pressV * 7f) * dt
        press += pressV * dt
        // инерция размешивания, медленно затухает
        fx += fvx * dt; fy += fvy * dt
        val damp = exp(-0.9f * dt)   // дольше течёт после пальца
        fvx *= damp; fvy *= damp
        // пузырь настроек растекается и схлопывается с колыханием, как овал
        val sT = if (setOpen) 1f else 0f
        setOV += ((sT - setO) * 30f - setOV * 8f) * dt
        setO = (setO + setOV * dt).coerceIn(-0.05f, 1.08f)
    }

    // ── звук ──
    private fun play(id: Int, gain: Float = 1f): Int {
        if (!soundOn || released) return 0
        val v = (vol / 100f * gain).coerceIn(0f, 1f)
        return pool.play(id, v, v, 1, 0, 1f)
    }

    private fun stopFlow() {
        if (flowStream != 0 && !released) pool.stop(flowStream)
        flowStream = 0
    }

    // ── пузырь настроек ──
    /** Центр и полуоси пузыря: от точки двойного тапа растекается в пятно раскрытого овала. */
    private fun setGeom(): FloatArray {
        val sp = floaters.spot()
        val r0 = 0.08f * min(width, height)
        val k = setO.coerceIn(0f, 1f)
        val o = setO.coerceAtLeast(0f)
        return floatArrayOf(setFromX + (sp[0] - setFromX) * k, setFromY + (sp[1] - setFromY) * k,
            r0 + (sp[2] - r0) * o, r0 + (sp[3] - r0) * o)
    }

    private val ROWS = 12
    // 12 строк от −0.52 до +0.52 полуоси
    private fun rowY(g: FloatArray, k: Int) = g[1] + (-0.52f + k * 1.04f / (ROWS - 1)) * g[3]

    /** Полуширина плашки строки: по ширине эллипса на этой высоте. */
    private fun rowHalfW(g: FloatArray, k: Int): Float {
        val e = ((rowY(g, k) - g[1]) / g[3]).coerceIn(-1f, 1f)
        return 0.8f * g[2] * kotlin.math.sqrt(1f - e * e)
    }

    private fun rowText(k: Int): String = when (k) {
        0 -> L10n.t("glass.sound", onOff(soundOn))
        1 -> L10n.t("glass.volume", vol)
        2 -> L10n.t("glass.vibration", onOff(vibOn))
        3 -> when { syncing -> L10n.t("glass.syncing"); syncNote.isNotEmpty() -> syncNote; else -> L10n.t("glass.sync") }
        4 -> L10n.t("glass.talk")
        5 -> L10n.t("glass.diary")
        6 -> L10n.t("glass.server")
        7 -> L10n.t("glass.language", langName(AppLang.choice(context)))
        8 -> L10n.t("glass.bubble_alpha", bubbleAlpha)
        9 -> L10n.t("glass.bubble_color", L10n.t("bubble.color." + BubbleBg.COLORS.getOrElse(bubbleColor) { BubbleBg.COLORS[0] }.key))
        10 -> L10n.t("glass.plain")
        else -> L10n.t("glass.about")
    }

    private fun onOff(b: Boolean) = L10n.t(if (b) "glass.on" else "glass.off")

    private fun langName(c: Choice) = when (c) {
        Choice.SYSTEM -> L10n.t("lang.system"); Choice.EN -> L10n.t("lang.en"); Choice.RU -> L10n.t("lang.ru")
    }

    private fun drawSettings(c: Canvas, t: Float) {
        if (!setOpen && setO < 0.02f) return
        val g = setGeom()
        val o = setO.coerceIn(0f, 1f)
        oilBlob(c, g[0], g[1], g[2], g[3], o, setOV, t, 7, 0x7AF0FF)
        if (o < 0.35f) return
        val ta = ((o - 0.35f) / 0.5f).coerceIn(0f, 1f)
        c.save(); c.clipPath(oilPath)
        // меню настроек — шрифтом надписи «Синхронизация началась»
        val labelFace = tLabel.typeface; val detFace = tDet.typeface
        tLabel.typeface = AppFont.get(context, bold = true); tDet.typeface = AppFont.get(context)
        tLabel.textSize = sp(18f); tLabel.alpha = (0xCC * ta).toInt()
        c.drawText(L10n.t("glass.settings"), g[0], g[1] - 0.66f * g[3], tLabel)
        tDet.textSize = sp(18f); tDet.alpha = (0xF0 * ta).toInt()
        val hh0 = 0.040f * g[3]
        val ms = SystemClock.uptimeMillis() - pressAt
        val base = tDet.textSize
        for (k in 0 until ROWS) {
            // обсидиановая плашка с бегущим бликом; нажатая — вспыхивает и раздувается
            val (sc, flash) = if (k == pressRow) Obsidian.press(ms) else 1f to 0f
            val y = rowY(g, k); val hw = rowHalfW(g, k) * sc; val hh = hh0 * sc
            rowRect.set(g[0] - hw, y - hh, g[0] + hw, y + hh)
            obsidian.draw(c, rowRect, hh, ta, Obsidian.sheen(t, k), flash)
            tDet.textSize = base * sc
            c.drawText(ellipsize(rowText(k), tDet, 2f * hw - hh), g[0], y + tDet.textSize * 0.35f, tDet)
        }
        tDet.textSize = base
        tLabel.typeface = labelFace; tDet.typeface = detFace
        c.restore()
    }

    private fun inSettings(x: Float, y: Float): Boolean {
        if (!setOpen) return false
        val g = setGeom()
        val nx = (x - g[0]) / g[2]; val ny = (y - g[1]) / g[3]
        return nx * nx + ny * ny <= 1f
    }

    /** Номер строки под пальцем или -1. */
    private fun settingsRow(x: Float, y: Float): Int {
        val g = setGeom()
        for (k in 0 until ROWS) if (abs(y - rowY(g, k)) <= 0.047f * g[3] && abs(x - g[0]) <= rowHalfW(g, k)) return k
        return -1
    }

    private fun settingsTap(k: Int) {
        when (k) {
            0 -> { soundOn = !soundOn; if (!soundOn) stopFlow(); prefs.edit().putBoolean("glass_sound", soundOn).apply() }
            1 -> { vol = if (vol >= 100) 25 else vol + 25; prefs.edit().putInt("glass_vol", vol).apply() }
            2 -> { vibOn = !vibOn; prefs.edit().putBoolean("glass_vib", vibOn).apply() }
            3 -> syncRing(width * 0.5f, height * 0.84f)
            4 -> { stopVoice(); context.startActivity(android.content.Intent(context, TalkActivity::class.java)) }   // восьмёрка
            5 -> context.startActivity(android.content.Intent(context, DiaryActivity::class.java))   // дневник
            6 -> context.startActivity(android.content.Intent(context, ServerSettingsActivity::class.java))
            7 -> {
                AppLang.set(context, AppLang.next(AppLang.choice(context)))
                // API 33+: LocaleManager recreates activities itself; 31–32 — recreate by hand.
                if (android.os.Build.VERSION.SDK_INT < 33) (context as? android.app.Activity)?.recreate()
            }
            8 -> { bubbleAlpha = BubbleBg.nextAlpha(bubbleAlpha); prefs.edit().putInt("bubble_alpha", bubbleAlpha).apply() }
            9 -> { bubbleColor = BubbleBg.nextColor(bubbleColor); prefs.edit().putInt("bubble_color", bubbleColor).apply() }
            10 -> context.startActivity(android.content.Intent(context, MainActivity::class.java))
            11 -> context.startActivity(android.content.Intent(context, AboutActivity::class.java))
            else -> return
        }
        if (k == 2 && vibOn) haptic(VibrationEffect.Composition.PRIMITIVE_TICK, 0.5f)   // вибрацию только что включили
    }

    private fun nowSec(): Float = (SystemClock.uptimeMillis() - t0) / 1000f

    private fun hhmm(ms: Long): String = java.text.SimpleDateFormat("HH:mm", java.util.Locale.ROOT).format(java.util.Date(ms))

    /** Новая надпись всплывает у точки (x, y); прежние сразу начинают таять. */
    private fun showToast(text: String, sub: String, x: Float, y: Float) {
        val tt = nowSec()
        val top = toasts.lastOrNull()
        if (top != null && top.t.text == text && top.t.sub == sub && top.t.melt(tt) == 0f) return   // уже на виду
        for (o in toasts) o.t.replace(tt)
        toasts.add(Shown(SyncToast(text, sub, tt, ++toastSeed), x, y.coerceIn(height * 0.15f, height * 0.85f)))
    }

    /** Шевеление лавы: длинный путь пальца — синхронизация; идёт или только что была — показать статус. */
    private fun stir(x: Float, y: Float) {
        val s = minOf(width, height).toFloat()
        when (SyncStatus.stir(stirPath, s, syncing, lastSyncEnd, System.currentTimeMillis())) {
            SyncStatus.Stir.START -> syncRing(x, y)
            SyncStatus.Stir.SHOW -> if (syncing) showToast(L10n.t("sync.already"), "", x, y)
                else lastResult?.let { showToast(it.first, it.second, x, y) }
            SyncStatus.Stir.NONE -> {}
        }
    }

    /** Как кнопка «Обновить» в MainActivity: синхронизация кольца через OuraWorker, затем свежий «Сегодня». */
    private fun syncRing(x: Float, y: Float) {
        if (syncing) { showToast(L10n.t("sync.already"), "", x, y); return }
        syncing = true; syncNote = ""
        showToast(SyncStatus.start(), "", x, y)
        haptic(VibrationEffect.Composition.PRIMITIVE_QUICK_RISE, 0.5f)
        val app = context.applicationContext
        Thread {
            val wm = WorkManager.getInstance(app)
            val req = OneTimeWorkRequestBuilder<OuraWorker>().build()
            wm.enqueueUniqueWork("oura-sync-now", ExistingWorkPolicy.REPLACE, req)
            val deadline = System.currentTimeMillis() + 4 * 60_000L
            var code: String? = "timeout"
            while (System.currentTimeMillis() < deadline) {
                val info = runCatching { wm.getWorkInfoById(req.id).get(5, TimeUnit.SECONDS) }.getOrNull()
                if (info != null && info.state.isFinished) {
                    code = if (info.state == WorkInfo.State.SUCCEEDED) info.outputData.getString("status") else null
                    break
                }
                // занято другим циклом или ключ не открылся — WorkManager отложил повтор
                if (info != null && info.state == WorkInfo.State.ENQUEUED && info.runAttemptCount >= 1) { code = "later"; break }
                Thread.sleep(2000)
            }
            val json = runCatching { runBlocking { Pusher.refreshToday(app) } }.getOrNull()
            runCatching { VoiceAlert.check(app, json) }
            val ok = prefs.getLong("last_ok_unix", 0L)
            val res = SyncStatus.text(code, hhmm(System.currentTimeMillis()),
                if (ok > 0) hhmm(ok * 1000) else null, serverOk = json != null)
            post {
                syncing = false
                lastSyncEnd = System.currentTimeMillis()
                lastResult = res
                syncNote = res.first
                if (json != null) loadToday()
                showToast(res.first, res.second, x, y)
                haptic(if (code == "done") VibrationEffect.Composition.PRIMITIVE_QUICK_RISE
                    else VibrationEffect.Composition.PRIMITIVE_THUD, 0.6f)
            }
        }.start()
    }

    /** Надписи синхронизации поверх лавы: всплывают из размытия, держатся 5 с, тают — буквы стекают малахитом. */
    private fun drawToasts(c: Canvas, tt: Float) {
        toasts.removeAll { it.t.dead(tt) }
        for (s in toasts) {
            val t = s.t
            val a = t.alpha(tt)
            if (a <= 0.01f) continue
            val lift = t.lift(tt)
            val grow = 0.85f + 0.15f * (1f - (lift / 1.25f).coerceIn(0f, 1f))
            val base = s.y + lift * height * 0.08f + t.sway(tt) * toastSize
            val size = toastLine(c, t, s.c1, 0, toastSize * grow, s.x, base, a, tt)
            if (s.c2.isNotEmpty()) toastLine(c, t, s.c2, s.c1.size, size * 0.6f, s.x, base + size * 1.1f, a * 0.92f, tt)
        }
        toastP.maskFilter = null
    }

    /** Строка надписи по буквам (каждая стекает сама); возвращает итоговый размер шрифта. */
    private fun toastLine(c: Canvas, t: SyncToast, ch: CharArray, off: Int, size0: Float, cx: Float, base: Float,
                          a: Float, tt: Float): Float {
        val n = min(ch.size, toastW.size)
        toastP.textSize = size0
        var w = toastP.measureText(ch, 0, n)
        val size = if (w > width * 0.9f) size0 * width * 0.9f / w else size0
        toastP.textSize = size
        w = toastP.measureText(ch, 0, n)
        toastP.getTextWidths(ch, 0, n, toastW)
        val m = t.melt(tt)
        val lv = (t.blur(tt) * (toastBlur.size - 1)).toInt().coerceIn(0, toastBlur.size - 1)
        toastP.maskFilter = toastBlur[lv]
        val k = 0.85f * m   // отливает малахитом, пока тает
        toastP.color = Color.rgb((255 + (0x3D - 255) * k).toInt(), (255 + (0xDC - 255) * k).toInt(), (255 + (0x97 - 255) * k).toInt())
        toastP.setShadowLayer(size * 0.14f, 0f, size * 0.07f, 0xAA000000.toInt())
        var x = (cx - w / 2).coerceIn(width * 0.05f, max(width * 0.05f, width * 0.95f - w))
        for (i in 0 until n) {
            val cw = toastW[i]
            if (ch[i] != ' ') {
                val d = t.drip(off + i, tt)
                val wave = if (m == 0f) sin(tt * 2.2f + (off + i) * 0.55f) * size * 0.03f else 0f
                toastP.alpha = (255 * a * (1f - 0.35f * min(1f, d))).toInt().coerceIn(0, 255)
                c.save()
                c.translate(0f, d * size * 2.2f + wave)
                c.scale(1f, t.stretch(off + i, tt), x + cw / 2, base - size * 0.75f)
                c.drawText(ch, i, 1, x + cw / 2, base, toastP)
                c.restore()
            }
            x += cw
        }
        return size
    }

    /** Двойной тап по лаве: сильное возмущение — овалы разлетаются, лава вздымается и течёт, раскрывается пузырь. */
    private fun openSettings(x: Float, y: Float) {
        setOpen = true; floaters.veil = true; floaters.closeAll()
        setFromX = x; setFromY = y; setO = 0f; setOV = 0f; syncNote = if (syncing) "" else syncNote
        floaters.shove(x, y, 1f)
        tx = x; ty = y; pressV -= 10f
        val a = (SystemClock.uptimeMillis() % 6283) / 1000f
        fvx += 3.5f * cos(a); fvy += 3.5f * sin(a)
        play(sOpen)
        stopFlow(); flowStream = play(sFlow, 0.5f)
        haptic(VibrationEffect.Composition.PRIMITIVE_THUD, 1f)
    }

    private fun closeSettings() {
        if (!setOpen) return
        setOpen = false; floaters.veil = false
        if (!syncing) syncNote = ""
        play(sClose)
        haptic(VibrationEffect.Composition.PRIMITIVE_QUICK_FALL, 0.6f)
    }

    override fun onTouchEvent(e: MotionEvent): Boolean {
        if (e.actionMasked == MotionEvent.ACTION_DOWN) {
            vt?.recycle(); vt = VelocityTracker.obtain()
            touchChart = null   // потерянный UP не должен съесть новое касание
        }
        vt?.addMovement(e)
        val slop = minOf(width, height) * 0.02f
        if (e.actionMasked != MotionEvent.ACTION_DOWN && hypot(e.x - downX, e.y - downY) > slop) moved = true
        touchChart?.let { v ->
            val r = chartHits[v]
            when (e.actionMasked) {
                MotionEvent.ACTION_MOVE -> if (r != null && v.cursorAt(e.x - r.left)) {
                    val now = SystemClock.uptimeMillis()
                    if (now - lastTick > 60) { lastTick = now; haptic(VibrationEffect.Composition.PRIMITIVE_LOW_TICK, 0.25f) }
                }
                MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> { v.releaseCursor(); touchChart = null }
            }
            return true
        }
        val h = held
        if (h != null) {
            when (e.actionMasked) {
                MotionEvent.ACTION_MOVE -> {
                    floaters.drag(e.x, e.y)
                    dragAcc += hypot(e.x - fingerX, e.y - fingerY)
                    fingerX = e.x; fingerY = e.y
                    val now = SystemClock.uptimeMillis()
                    val s = minOf(width, height).toFloat()
                    if (moved && dragAcc > s * 0.08f && now - lastTick > 60) {
                        dragAcc = 0f; lastTick = now
                        haptic(VibrationEffect.Composition.PRIMITIVE_LOW_TICK, 0.25f)
                    }
                }
                MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> {
                    held = null
                    if (!moved && SystemClock.uptimeMillis() - downAt < 300 && e.actionMasked == MotionEvent.ACTION_UP) {
                        floaters.release(0f, 0f)
                        // в раскрытом «Рекавери» тап по строке трека — плеер, а не схлопывание
                        val hi = floaters.bodies.indexOf(h)
                        if (!(h.open && ((hi == TRACK && tracksTap(e.x, e.y)) || (hi == FloatCards.VOICE && voicesTap(e.y)) || (hi == FloatCards.FOOD && foodTap(e.x, e.y)) || (hi == 2 && stressTap(e.x, e.y))))) {
                            floaters.toggle(h)
                            if (hi == 2 && !h.open) stressAuto()
                            play(if (h.open) sOpen else sClose)
                            haptic(if (h.open) VibrationEffect.Composition.PRIMITIVE_QUICK_RISE
                                else VibrationEffect.Composition.PRIMITIVE_QUICK_FALL, 0.6f)
                        }
                    } else {
                        vt?.computeCurrentVelocity(1000)
                        floaters.release(vt?.xVelocity ?: 0f, vt?.yVelocity ?: 0f)
                        haptic(VibrationEffect.Composition.PRIMITIVE_CLICK, 0.3f)
                    }
                    pressV -= 3f
                }
            }
            return true
        }
        when (e.actionMasked) {
            MotionEvent.ACTION_DOWN -> {
                downAt = SystemClock.uptimeMillis(); downX = e.x; downY = e.y; moved = false
                if (inSettings(e.x, e.y)) {   // строки пузыря, лава не трогается
                    setDown = true
                    val k = settingsRow(e.x, e.y)
                    if (k >= 0) {   // нажатие: вспышка, раздувание и отклик сразу под пальцем
                        pressRow = k; pressAt = SystemClock.uptimeMillis()
                        haptic(VibrationEffect.Composition.PRIMITIVE_CLICK, 0.9f)
                    }
                    return true
                }
                setDown = false
                // палец на графике раскрытого пузыря — курсор времени, пузырь не берётся (glass12)
                if (!setOpen) chartHits.entries.firstOrNull { it.value.contains(e.x, e.y) }?.let { (v, r) ->
                    touchChart = v
                    v.cursorAt(e.x - r.left)
                    haptic(VibrationEffect.Composition.PRIMITIVE_LOW_TICK, 0.25f)
                    return true
                }
                val b = if (setOpen) null else floaters.hit(e.x, e.y)
                if (b != null) {
                    held = b; floaters.grab(b, e.x, e.y); dragAcc = 0f; tx = b.x; ty = b.y
                    fingerX = e.x; fingerY = e.y
                    haptic(VibrationEffect.Composition.PRIMITIVE_THUD, 0.7f)
                    return true
                }
                down = true; tx = e.x; ty = e.y; dragAcc = 0f; stirPath = 0f
                eight.clear(); if (!setOpen) eight.add(Figure8.Pt(e.x, e.y))
                fvx = 0f; fvy = 0f   // палец остановил лаву
                stopFlow()
                haptic(VibrationEffect.Composition.PRIMITIVE_THUD, 0.5f)
            }
            MotionEvent.ACTION_MOVE -> {
                if (setDown) return true
                val dx = e.x - tx; val dy = e.y - ty
                tx = e.x; ty = e.y
                val s = minOf(width, height).coerceAtLeast(1).toFloat()
                // лава идёт за пальцем 1:1 (в шейдере поток — p·2.1 + flow); период 2π — «крутим шар»
                fx -= dx / s * 2.1f; fy -= dy / s * 2.1f
                dragAcc += hypot(dx, dy)
                stirPath += hypot(dx, dy)
                if (eight.isNotEmpty()) {
                    for (k in 0 until e.historySize) eight.add(Figure8.Pt(e.getHistoricalX(k), e.getHistoricalY(k)))
                    eight.add(Figure8.Pt(e.x, e.y))
                }
                val now = SystemClock.uptimeMillis()
                if (dragAcc > s * 0.06f && now - lastTick > 45) {   // «зернистость» стекла под пальцем
                    dragAcc = 0f; lastTick = now
                    haptic(VibrationEffect.Composition.PRIMITIVE_LOW_TICK, 0.35f)
                }
            }
            MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> {
                if (setDown) {
                    setDown = false
                    if (!moved && e.actionMasked == MotionEvent.ACTION_UP) settingsTap(settingsRow(e.x, e.y))
                    return true
                }
                down = false
                val up = e.actionMasked == MotionEvent.ACTION_UP
                val pts = eight.toList(); eight.clear()
                if (up && moved && pts.isNotEmpty() && Figure8.detect(pts, e.eventTime - downAt, height.toFloat())) {
                    // восьмёрка по лаве — режим разговора с ассистентом; без броска и без синхронизации
                    fvx = 0f; fvy = 0f; dtap.reset()
                    haptic(VibrationEffect.Composition.PRIMITIVE_QUICK_RISE, 0.8f)
                    stopVoice(); context.startActivity(android.content.Intent(context, TalkActivity::class.java))
                    return true
                } else if (moved) {   // бросок: лава катится дальше и вязко останавливается
                    val s = minOf(width, height).coerceAtLeast(1).toFloat()
                    vt?.computeCurrentVelocity(1000)
                    val vx = vt?.xVelocity ?: 0f; val vy = vt?.yVelocity ?: 0f
                    fvx = -vx / s * 2.1f; fvy = -vy / s * 2.1f
                    if (hypot(vx, vy) > s * 0.8f) { stopFlow(); flowStream = play(sFlow, 0.5f) }   // течёт и вязко останавливается
                    dtap.reset()
                    if (up) stir(e.x, e.y)   // шевеление лавы — синхронизация
                } else if (setOpen) {   // тап по лаве мимо пузыря — схлопнуть его
                    closeSettings(); dtap.reset()
                } else if (up && dtap.tap(e.eventTime, e.x, e.y)) {
                    openSettings(e.x, e.y)
                } else if (floaters.bodies.any { it.open }) {   // тап по лаве — закрыть раскрытую каплю
                    play(sClose); floaters.closeAll()
                }
                pressV -= 4f   // отскок
                haptic(VibrationEffect.Composition.PRIMITIVE_CLICK, 0.25f)
            }
        }
        return true
    }

    private fun haptic(primitive: Int, scale: Float) {
        if (!vibOn) return
        val v = vib ?: return
        if (!v.hasVibrator()) return
        val effect = if (v.areAllPrimitivesSupported(primitive))
            VibrationEffect.startComposition().addPrimitive(primitive, scale).compose()
        else VibrationEffect.createPredefined(VibrationEffect.EFFECT_TICK)
        try { v.vibrate(effect) } catch (_: SecurityException) { }
    }
}
