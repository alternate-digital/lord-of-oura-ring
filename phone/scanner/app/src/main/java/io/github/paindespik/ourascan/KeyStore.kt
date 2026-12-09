package io.github.paindespik.ourascan

import android.content.Context
import java.io.File
import java.security.SecureRandom

/** Ключ 16 байт (hex) для кольца после сброса — создаётся в приложении. */
object KeyStore {
    fun ensure(ctx: Context): File {
        val f = File(ctx.filesDir, Config.KEY_FILE)
        if (!f.exists()) {
            val b = ByteArray(16).also { SecureRandom().nextBytes(it) }
            f.writeText(b.joinToString("") { "%02x".format(it) })
        }
        return f
    }
}
