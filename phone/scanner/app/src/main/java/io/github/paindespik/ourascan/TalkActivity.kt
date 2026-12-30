package io.github.paindespik.ourascan

import android.Manifest
import android.app.Activity
import android.content.Context
import android.content.pm.PackageManager
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.media.AudioAttributes
import android.media.AudioFormat
import android.media.AudioManager
import android.media.AudioRecord
import android.media.AudioTrack
import android.media.MediaRecorder
import android.media.audiofx.AcousticEchoCanceler
import android.media.audiofx.AudioEffect
import android.media.audiofx.NoiseSuppressor
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.view.Gravity
import android.view.MotionEvent
import android.view.View
import android.view.WindowManager
import android.widget.LinearLayout
import android.widget.TextView
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import okio.ByteString
import okio.ByteString.Companion.toByteString
import java.util.concurrent.LinkedBlockingQueue
import java.util.concurrent.TimeUnit
import kotlin.math.sin

/**
 * «Восьмёрка», выпуск 1: живой разговор с ассистентом (docs/superpowers/specs/2026-12-08-oura-live-talk-design.md).
 * Вверх — PCM 16 кГц кадрами 20 мс, только при TalkState.micOpen; вниз — PCM 24 кГц и состояния.
 * Звук нигде не сохраняется. Экран ушёл с переднего плана — разговор закрыт.
 * TLS к серверу OURA_SERVER — с pinning ISRG (network_security_config.xml генерирует app/build.gradle.kts).
 */
class TalkActivity : Activity() {
    companion object {
        private const val TAG = "OuraTalk"
        private const val UP_RATE = 16000
        private const val DOWN_RATE = 24000
        private const val FRAME = 640            // 20 мс PCM16 моно 16 кГц
        private const val REQ_MIC = 7
    }

    private val main = Handler(Looper.getMainLooper())
    private val client = OkHttpClient.Builder()
        .connectTimeout(15, TimeUnit.SECONDS)
        .readTimeout(0, TimeUnit.MILLISECONDS)
        .pingInterval(20, TimeUnit.SECONDS)
        .followRedirects(false)
        .followSslRedirects(false)
        .build()

    @Volatile private var state: TalkState = TalkState.NoLink
    @Volatile private var ws: WebSocket? = null
    @Volatile private var running = false
    @Volatile private var dropAudio = false     // после «стоп»: хвост ответа не играть до нового speaking
    private var attempt = 0
    @Volatile private var gen = 0                // номер подключения: колбэки старых игнорируются

    private val clock = PlayClock(DOWN_RATE)
    private val playQ = LinkedBlockingQueue<ByteArray>()
    private var track: AudioTrack? = null
    private var rec: AudioRecord? = null
    private val effects = mutableListOf<AudioEffect>()
    private var micThread: Thread? = null
    private var playThread: Thread? = null

    private lateinit var focus: FocusHold
    private lateinit var bubble: Bubble
    private lateinit var label: TextView

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        volumeControlStream = AudioManager.STREAM_MUSIC
        focus = FocusHold.of(getSystemService(AudioManager::class.java))
        bubble = Bubble(this)
        label = TextView(this).apply {
            setTextColor(Color.WHITE); textSize = 22f; gravity = Gravity.CENTER
            setPadding(dp(16), dp(16), dp(16), dp(24))
        }
        val stop = ObsidianButton(this).apply { text = L10n.t("tk.stop"); textSize = 18f; row = 0; setOnClickListener { stopTapped() } }
        val end = ObsidianButton(this).apply { text = L10n.t("tk.end"); textSize = 18f; row = 1; setOnClickListener { finish() } }
        val buttons = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL; gravity = Gravity.CENTER
            addView(stop, LinearLayout.LayoutParams(0, dp(72), 1f).apply { setMargins(dp(12), 0, dp(6), 0) })
            addView(end, LinearLayout.LayoutParams(0, dp(72), 1f).apply { setMargins(dp(6), 0, dp(12), 0) })
        }
        val wrap = LinearLayout.LayoutParams.WRAP_CONTENT
        val fill = LinearLayout.LayoutParams.MATCH_PARENT
        setContentView(LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL; gravity = Gravity.CENTER
            setBackgroundColor(0xD90B1020.toInt())   // затемнение поверх стекла (тема прозрачная)
            setPadding(0, dp(32), 0, dp(32))
            setOnTouchListener { v, e -> eightTouch(v, e) }
            addView(bubble, LinearLayout.LayoutParams(fill, 0, 1f))
            addView(label, LinearLayout.LayoutParams(fill, wrap))
            addView(buttons, LinearLayout.LayoutParams(fill, wrap))
        })
        show(TalkState.NoLink, L10n.t("tk.connecting"))
    }

    override fun onStart() {
        super.onStart()
        RecoveryPlayerService.send(this, RecoveryPlayerService.ACTION_PAUSE)   // трек «Восстановления» — на паузу
        focus.hold()                                                            // чужая музыка — на паузу
        if (checkSelfPermission(Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED) begin()
        else requestPermissions(arrayOf(Manifest.permission.RECORD_AUDIO), REQ_MIC)
    }

    override fun onRequestPermissionsResult(code: Int, perms: Array<out String>, res: IntArray) {
        if (code != REQ_MIC) return
        if (res.firstOrNull() == PackageManager.PERMISSION_GRANTED) { if (!running && !isFinishing) begin() }
        else noMic(L10n.t("tk.need_mic"))
    }

    override fun onStop() {
        super.onStop()
        apply(TalkEvent.ScreenStopped)
        teardown(sayClose = true)
        if (!isChangingConfigurations) finish()
    }

    override fun onDestroy() {
        teardown(sayClose = true)
        client.dispatcher.executorService.shutdown()
        client.connectionPool.evictAll()
        super.onDestroy()
    }

    // --- разговор

    private fun begin() {
        running = true
        state = TalkState.NoLink
        attempt = 0
        if (!startAudio()) return
        connect()
    }

    private fun connect() {
        val my = ++gen
        val server = ServerPrefs.load(this) ?: run { finish(); return }
        val req = Request.Builder().url(TalkProto.wsUrl(server.url)).header("X-Oura-Token", server.token).build()
        ws = client.newWebSocket(req, object : WebSocketListener() {
            override fun onMessage(webSocket: WebSocket, text: String) {
                val ev = TalkProto.parse(text) ?: return
                if (my == gen && ev.state == "speaking") dropAudio = false   // раньше звука ответа, в том же потоке
                main.post { if (my == gen) { attempt = 0; apply(TalkEvent.Server(ev)) } }
            }

            override fun onMessage(webSocket: WebSocket, bytes: ByteString) {
                if (my != gen || dropAudio || state is TalkState.Closed) return
                playQ.offer(bytes.toByteArray())
            }

            override fun onClosing(webSocket: WebSocket, code: Int, reason: String) {
                webSocket.close(1000, null)
            }

            override fun onClosed(webSocket: WebSocket, code: Int, reason: String) {
                lost(my, null)
            }

            override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
                AppLog.w(TAG, "ws: ${t.javaClass.simpleName} ${response?.code ?: ""}")
                lost(my, response?.code)
            }
        })
    }

    /** Связь оборвалась: отказ по токену — конец; иначе «нет связи» и до 3 попыток через 1, 2, 5 с. */
    private fun lost(my: Int, http: Int?) {
        main.post {
            if (my != gen || !running || state is TalkState.Closed) return@post
            ws = null
            if (http == 401 || http == 403) {
                apply(TalkEvent.Server(ServerEvent("closed", "auth", null)))
                return@post
            }
            apply(TalkEvent.LinkLost)
            val d = TalkState.retryDelay(attempt++) ?: return@post
            main.postDelayed({ if (running && my == gen && state === TalkState.NoLink) connect() }, d)
        }
    }

    private val eight = ArrayList<Figure8.Pt>()
    private var eightAt = 0L

    /** Восьмёрка по фону экрана (не по кнопкам) — закончить разговор, как «Закончить». */
    private fun eightTouch(v: View, e: MotionEvent): Boolean {
        when (e.actionMasked) {
            MotionEvent.ACTION_DOWN -> { eight.clear(); eightAt = e.eventTime; eight.add(Figure8.Pt(e.x, e.y)) }
            MotionEvent.ACTION_MOVE -> {
                for (k in 0 until e.historySize) eight.add(Figure8.Pt(e.getHistoricalX(k), e.getHistoricalY(k)))
                eight.add(Figure8.Pt(e.x, e.y))
            }
            MotionEvent.ACTION_UP -> {
                val pts = eight.toList(); eight.clear()
                if (Figure8.detect(pts, e.eventTime - eightAt, v.height.toFloat())) finish()
                else v.performClick()
            }
            MotionEvent.ACTION_CANCEL -> eight.clear()
        }
        return true
    }

    private fun stopTapped() {
        dropAudio = true
        ws?.send(TalkProto.STOP)
        apply(TalkEvent.StopTapped)
    }

    private fun apply(e: TalkEvent) {
        val step = TalkState.reduce(state, e)
        if (step.flush) flushAudio()
        state = step.state
        show(step.state)
        if (step.state is TalkState.Closed && e !is TalkEvent.ScreenStopped) teardown(sayClose = false)
    }

    private fun show(s: TalkState, text: String = TalkState.label(s)) {
        label.text = text
        bubble.state = s
    }

    private fun noMic(text: String) {
        state = TalkState.Closed("mic")
        show(state, text)
        teardown(sayClose = false)
    }

    // --- звук

    /** false — микрофон не открылся, разговор не начинается. */
    private fun startAudio(): Boolean {
        val inBuf = AudioRecord.getMinBufferSize(UP_RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT)
        val r = try {
            AudioRecord(MediaRecorder.AudioSource.VOICE_COMMUNICATION, UP_RATE,
                AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT, maxOf(inBuf, FRAME * 10))
        } catch (e: SecurityException) { noMic(L10n.t("tk.need_mic")); return false }
        if (r.state != AudioRecord.STATE_INITIALIZED) { r.release(); noMic(L10n.t("tk.mic_busy")); return false }
        if (AcousticEchoCanceler.isAvailable()) AcousticEchoCanceler.create(r.audioSessionId)?.let { it.enabled = true; effects += it }
        if (NoiseSuppressor.isAvailable()) NoiseSuppressor.create(r.audioSessionId)?.let { it.enabled = true; effects += it }

        val outBuf = AudioTrack.getMinBufferSize(DOWN_RATE, AudioFormat.CHANNEL_OUT_MONO, AudioFormat.ENCODING_PCM_16BIT)
        val t = AudioTrack.Builder()
            .setAudioAttributes(AudioAttributes.Builder()
                .setUsage(AudioAttributes.USAGE_MEDIA)
                .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH).build())
            .setAudioFormat(AudioFormat.Builder().setSampleRate(DOWN_RATE)
                .setChannelMask(AudioFormat.CHANNEL_OUT_MONO)
                .setEncoding(AudioFormat.ENCODING_PCM_16BIT).build())
            .setBufferSizeInBytes(maxOf(outBuf, DOWN_RATE / 5 * 2))      // ~200 мс
            .setTransferMode(AudioTrack.MODE_STREAM)
            .build()
        t.play()
        track = t
        playThread = Thread({
            try {
                while (running) {
                    val pcm = playQ.poll(200, TimeUnit.MILLISECONDS) ?: continue
                    clock.wrote(pcm.size, SystemClock.elapsedRealtime())
                    t.write(pcm, 0, pcm.size)
                }
            } catch (_: InterruptedException) {
            } catch (e: IllegalStateException) { AppLog.w(TAG, "track: ${e.message}") }
        }, "talk-play").apply { start() }

        r.startRecording()
        rec = r
        micThread = Thread({
            val buf = ByteArray(FRAME)
            while (running) {
                var got = 0
                while (got < FRAME && running) {
                    val n = r.read(buf, got, FRAME - got)
                    if (n <= 0) break
                    got += n
                }
                if (got < FRAME) { if (running) SystemClock.sleep(20); continue }
                val now = SystemClock.elapsedRealtime()
                if (!playQ.isEmpty()) clock.wrote(0, now)             // ответ ещё в очереди — микрофон закрыт
                if (TalkState.micOpen(state, clock.msSinceDrain(now))) ws?.send(buf.toByteString(0, FRAME))
            }
        }, "talk-mic").apply { start() }
        return true
    }

    private fun flushAudio() {
        playQ.clear()
        track?.let { try { it.pause(); it.flush(); it.play() } catch (_: IllegalStateException) {} }
        clock.flush(SystemClock.elapsedRealtime())
    }

    private fun teardown(sayClose: Boolean) {
        if (::focus.isInitialized) focus.release()
        val was = running || ws != null || rec != null || track != null
        running = false
        gen++
        main.removeCallbacksAndMessages(null)
        if (!was) return
        ws?.let { if (sayClose) it.send(TalkProto.CLOSE); it.close(1000, null) }
        ws = null
        playQ.clear()
        micThread?.join(300)
        playThread?.interrupt(); playThread?.join(300)
        micThread = null; playThread = null
        rec?.let { try { it.stop() } catch (_: IllegalStateException) {}; it.release() }
        rec = null
        effects.forEach { it.release() }; effects.clear()
        track?.let { try { it.pause(); it.flush() } catch (_: IllegalStateException) {}; it.release() }
        track = null
    }

    private fun dp(v: Int) = (v * resources.displayMetrics.density).toInt()

    /** Большой пузырь: цвет — состояние, пульс — «слушаю», рябь — «говорю». */
    private class Bubble(ctx: Context) : View(ctx) {
        var state: TalkState = TalkState.NoLink
            set(v) { field = v; invalidate() }
        private val p = Paint(Paint.ANTI_ALIAS_FLAG)
        private val t0 = SystemClock.uptimeMillis()

        override fun onDraw(c: Canvas) {
            val t = (SystemClock.uptimeMillis() - t0) / 1000f
            val r0 = minOf(width, height) * 0.32f
            val (color, amp, speed) = when (state) {
                is TalkState.Listening -> Triple(0x4FC3F7, 0.05f, 1.2f)
                TalkState.Queued -> Triple(0x9575CD, 0.03f, 0.8f)
                TalkState.Thinking -> Triple(0xBA68C8, 0.04f, 2.4f)
                TalkState.Speaking -> Triple(0x81C784, 0.09f, 4.0f)
                TalkState.NoLink -> Triple(0x90A4AE, 0.0f, 0f)
                is TalkState.Closed -> Triple(0x546E7A, 0.0f, 0f)
            }
            val r = r0 * (1f + amp * sin(t * speed * 2f * Math.PI.toFloat()))
            for (k in 3 downTo 1) {
                p.color = ((0x18 * k) shl 24) or color
                c.drawCircle(width / 2f, height / 2f, r * (1f + 0.12f * k), p)
            }
            p.color = (0xE0 shl 24) or color
            c.drawCircle(width / 2f, height / 2f, r, p)
            if (amp > 0f) postInvalidateOnAnimation()
        }
    }
}
