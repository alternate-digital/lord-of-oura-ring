package io.github.paindespik.ourascan

import android.content.Context
import android.graphics.BlurMaskFilter
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.LinearGradient
import android.graphics.Matrix
import android.graphics.Paint
import android.graphics.RectF
import android.graphics.Shader
import android.os.SystemClock
import android.view.HapticFeedbackConstants
import android.view.MotionEvent
import android.widget.Button

/** Рисует обсидиановую плашку: чёрное стекло с фиолетовым отливом, глянец, кромка, бегущий блик, вспышка. */
class ObsidianPainter(density: Float) {
    private val dp = density
    private val m = Matrix()
    private val fillShader = LinearGradient(0f, 0f, 0f, 1f,
        intArrayOf(0xFF2E2944.toInt(), 0xFF14111E.toInt(), 0xFF050409.toInt(), 0xFF120F1C.toInt()),
        floatArrayOf(0f, 0.42f, 0.82f, 1f), Shader.TileMode.CLAMP)
    private val glossShader = LinearGradient(0f, 0f, 0f, 1f,
        intArrayOf(0x40FFFFFF, 0x00FFFFFF, 0x00FFFFFF), floatArrayOf(0f, 0.5f, 1f), Shader.TileMode.CLAMP)
    private val sheenShader = LinearGradient(0f, 0f, 1f, 0f,
        intArrayOf(0x00FFFFFF, 0x30E8E0FF, 0xB0FFFFFF.toInt(), 0x30E8E0FF, 0x00FFFFFF),
        floatArrayOf(0f, 0.3f, 0.5f, 0.7f, 1f), Shader.TileMode.CLAMP)
    private val fill = Paint(Paint.ANTI_ALIAS_FLAG)
    private val gloss = Paint(Paint.ANTI_ALIAS_FLAG)
    private val sheenP = Paint(Paint.ANTI_ALIAS_FLAG)
    private val rim = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.STROKE; strokeWidth = 1.2f * dp }
    private val flashP = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = Color.WHITE }
    private val haloP = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = 0xFFD8CCFF.toInt(); maskFilter = BlurMaskFilter(12f * dp, BlurMaskFilter.Blur.NORMAL)
    }

    /**
     * r — плашка, radius — скругление, alpha — общая прозрачность 0..1,
     * sheen — положение блика (Obsidian.sheen) или null, flash — сила вспышки 0..1.
     */
    fun draw(c: Canvas, r: RectF, radius: Float, alpha: Float, sheen: Float?, flash: Float) {
        val a = alpha.coerceIn(0f, 1f)
        if (a <= 0f) return
        if (flash > 0f) {
            haloP.alpha = (0x90 * flash * a).toInt()
            c.drawRoundRect(r, radius, radius, haloP)
        }
        m.setScale(1f, r.height()); m.postTranslate(0f, r.top)
        fillShader.setLocalMatrix(m); fill.shader = fillShader; fill.alpha = (0xF0 * a).toInt()
        c.drawRoundRect(r, radius, radius, fill)
        glossShader.setLocalMatrix(m); gloss.shader = glossShader; gloss.alpha = (0xFF * a).toInt()
        c.drawRoundRect(r, radius, radius, gloss)
        if (sheen != null) {
            val bw = r.height() * 1.8f
            val x0 = r.left + sheen * r.width() - bw / 2f
            m.setScale(bw, 1f); m.postTranslate(x0, 0f); m.postSkew(-0.5f, 0f, x0, r.centerY())
            sheenShader.setLocalMatrix(m); sheenP.shader = sheenShader; sheenP.alpha = (0xFF * a).toInt()
            c.drawRoundRect(r, radius, radius, sheenP)
        }
        if (flash > 0f) {
            flashP.alpha = (0xC0 * flash * a).toInt()
            c.drawRoundRect(r, radius, radius, flashP)
        }
        rim.color = if (flash > 0f) 0xFFFFFFFF.toInt() else 0x70B4A8E8
        rim.alpha = ((if (flash > 0f) 0xFF else 0x70) * a).toInt()
        val h = rim.strokeWidth / 2f
        c.drawRoundRect(r.left + h, r.top + h, r.right - h, r.bottom - h, radius - h, radius - h, rim)
    }
}

/** Обычная кнопка экрана настроек в том же стиле: блик бежит, нажатие — вспышка, раздувание, отклик. */
class ObsidianButton(ctx: Context) : Button(ctx) {
    private val painter = ObsidianPainter(resources.displayMetrics.density)
    private val box = RectF()
    private val inset = 6f * resources.displayMetrics.density
    private val t0 = SystemClock.uptimeMillis()
    private var pressAt = -1L
    /** Номер кнопки на экране: блик соседних кнопок идёт со сдвигом. */
    var row = 0

    init {
        background = null
        isAllCaps = false
        typeface = AppFont.get(ctx)
        setTextColor(Color.WHITE)
        stateListAnimator = null
        val v = (14 * resources.displayMetrics.density).toInt()
        setPadding(v, v, v, v)
    }

    override fun onTouchEvent(e: MotionEvent): Boolean {
        if (e.actionMasked == MotionEvent.ACTION_DOWN && isEnabled) {
            pressAt = SystemClock.uptimeMillis()
            performHapticFeedback(HapticFeedbackConstants.CONFIRM)
            invalidate()
        }
        return super.onTouchEvent(e)
    }

    override fun onDraw(canvas: Canvas) {
        val now = SystemClock.uptimeMillis()
        val (scale, flash) = Obsidian.press(if (pressAt < 0) -1 else now - pressAt)
        val w = width - 2 * inset; val h = height - 2 * inset
        val sw = w * scale; val sh = h * scale
        box.set((width - sw) / 2f, (height - sh) / 2f, (width + sw) / 2f, (height + sh) / 2f)
        painter.draw(canvas, box, sh / 2f, if (isEnabled) 1f else 0.5f, Obsidian.sheen((now - t0) / 1000f, row), flash)
        super.onDraw(canvas)
        if (isAttachedToWindow) postInvalidateOnAnimation()
    }
}
