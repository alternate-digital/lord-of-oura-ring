package io.github.paindespik.ourascan

import android.media.AudioAttributes
import android.media.AudioFocusRequest
import android.media.AudioManager

/**
 * Аудиофокус на время разговора «восьмёрки»: чужая музыка встаёт на паузу,
 * после разговора — играет дальше (GAIN_TRANSIENT). Повторный hold/release безопасен.
 */
class FocusHold(private val request: () -> Boolean, private val abandon: () -> Unit) {
    private var held = false

    fun hold() {
        if (!held) held = request()
    }

    fun release() {
        if (held) { held = false; abandon() }
    }

    companion object {
        fun of(am: AudioManager): FocusHold {
            val req = AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN_TRANSIENT)
                .setAudioAttributes(AudioAttributes.Builder()
                    .setUsage(AudioAttributes.USAGE_ASSISTANT)
                    .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH).build())
                .setWillPauseWhenDucked(true)
                .setOnAudioFocusChangeListener { }
                .build()
            return FocusHold(
                { am.requestAudioFocus(req) == AudioManager.AUDIOFOCUS_REQUEST_GRANTED },
                { am.abandonAudioFocusRequest(req) })
        }
    }
}
