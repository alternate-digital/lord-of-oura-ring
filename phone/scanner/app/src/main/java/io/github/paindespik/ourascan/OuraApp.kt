package io.github.paindespik.ourascan

import android.app.Application

/** Sets the app language before any worker, service or activity builds its texts. */
class OuraApp : Application() {
    override fun onCreate() {
        super.onCreate()
        AppLang.apply(this)
    }
}
