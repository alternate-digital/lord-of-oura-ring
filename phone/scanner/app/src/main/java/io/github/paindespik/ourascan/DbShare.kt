package io.github.paindespik.ourascan

import android.content.Context
import android.content.Intent
import androidx.core.content.FileProvider
import java.io.File
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream

/** Упаковывает oura.db (+ -wal/-shm) в zip и открывает «Поделиться». */
object DbShare {
    fun share(ctx: Context): String? {
        val db = File(ctx.filesDir, Config.DB_FILE)
        if (!db.exists()) return L10n.t("db.none")
        val dir = File(ctx.cacheDir, "share").apply { mkdirs() }
        val out = File(dir, "oura-data.zip")
        ZipOutputStream(out.outputStream()).use { zip ->
            for (suf in listOf("", "-wal", "-shm")) {
                val f = File(ctx.filesDir, Config.DB_FILE + suf)
                if (!f.exists()) continue
                zip.putNextEntry(ZipEntry(f.name))
                f.inputStream().use { it.copyTo(zip) }
                zip.closeEntry()
            }
        }
        val uri = FileProvider.getUriForFile(ctx, ctx.packageName + ".files", out)
        val send = Intent(Intent.ACTION_SEND).apply {
            type = "application/zip"
            putExtra(Intent.EXTRA_STREAM, uri)
            addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
        }
        ctx.startActivity(Intent.createChooser(send, L10n.t("db.share")))
        return null
    }
}
