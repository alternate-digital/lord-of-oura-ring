package io.github.paindespik.ourascan

/**
 * ru: экран проверки — что нужно телефону, чтобы цикл синхронизации шёл в фоне.
 * Чистая логика без Android: MainActivity собирает Inputs из системы и рисует items().
 */
object Checks {
    enum class State { OK, OFF, UNKNOWN }
    enum class Id { BT_PERM, BT_ON, NOTIF, BATTERY, BACKGROUND, USAGE, AUTOSTART, VENDOR_POWER, SYNC }
    /** Прошивки со своими запретами фона: MIUI/HyperOS и OriginOS/Funtouch (vivo). */
    enum class Vendor { XIAOMI, VIVO, OTHER }

    fun vendorOf(manufacturer: String): Vendor = when (manufacturer.lowercase()) {
        "xiaomi", "redmi", "poco" -> Vendor.XIAOMI
        "vivo", "iqoo" -> Vendor.VIVO
        else -> Vendor.OTHER
    }

    data class Item(val id: Id, val title: String, val state: State, val note: String = "")

    data class Inputs(
        val btPerms: Boolean,
        val btOn: Boolean,
        val notifications: Boolean,
        val batteryUnrestricted: Boolean,
        val backgroundRestricted: Boolean,
        val usageAccess: Boolean,
        val vendor: Vendor,
        /** null — прошивка не даёт узнать (vivo — всегда) */
        val autostart: Boolean?,
        /** WorkInfo.State периодической работы; null — её нет */
        val syncState: String?,
        val nextRunMs: Long?,
        val nowMs: Long,
    )

    private fun ok(b: Boolean) = if (b) State.OK else State.OFF

    fun items(i: Inputs): List<Item> = buildList {
        add(Item(Id.BT_PERM, L10n.t("ck.bt_perm"), ok(i.btPerms)))
        add(Item(Id.BT_ON, L10n.t("ck.bt_on"), ok(i.btOn)))
        add(Item(Id.NOTIF, L10n.t("ck.notif"), ok(i.notifications)))
        add(Item(Id.BATTERY, L10n.t("ck.battery"), ok(i.batteryUnrestricted)))
        add(Item(Id.BACKGROUND, L10n.t("ck.background"), ok(!i.backgroundRestricted)))
        add(Item(Id.USAGE, L10n.t("ck.usage"), ok(i.usageAccess)))
        when (i.vendor) {
            Vendor.XIAOMI -> {
                val st = i.autostart?.let { ok(it) } ?: State.UNKNOWN
                add(Item(Id.AUTOSTART, L10n.t("ck.autostart_xiaomi"), st,
                    if (st == State.UNKNOWN) L10n.t("ck.cannot_check") else ""))
            }
            Vendor.VIVO -> {
                add(Item(Id.AUTOSTART, L10n.t("ck.autostart_vivo"), State.UNKNOWN,
                    L10n.t("ck.autostart_vivo_hint")))
                add(Item(Id.VENDOR_POWER, L10n.t("ck.vivo_power"), State.UNKNOWN,
                    L10n.t("ck.vivo_power_hint")))
            }
            Vendor.OTHER -> {}
        }
        val syncOn = i.syncState == "ENQUEUED" || i.syncState == "RUNNING"
        add(Item(Id.SYNC, L10n.t("ck.sync"), ok(syncOn),
            L10n.t("ck.next", nextRun(i.syncState, i.nextRunMs, i.nowMs))))
    }

    fun summary(items: List<Item>): String {
        val off = items.filter { it.state == State.OFF }
        if (off.isNotEmpty()) return L10n.t("ck.off", off.size, off.joinToString(", ") { it.title })
        val unknown = items.filter { it.state == State.UNKNOWN }
        if (unknown.isNotEmpty()) return L10n.t("ck.unknown", unknown.joinToString(", ") { it.title })
        return L10n.t("ck.all")
    }

    /** Когда пойдёт следующий периодический цикл; просрочка ≥ 5 мин — признак, что система его держит. */
    fun nextRun(state: String?, nextMs: Long?, nowMs: Long): String = when (state) {
        null -> L10n.t("ck.not_scheduled")
        "RUNNING" -> L10n.t("ck.running")
        "ENQUEUED", "BLOCKED" -> when {
            nextMs == null || nextMs == Long.MAX_VALUE -> L10n.t("ck.waiting")
            nextMs > nowMs -> L10n.t("ck.in", maxOf(1L, (nextMs - nowMs + 59_999L) / 60_000L))
            else -> {
                val late = (nowMs - nextMs) / 60_000L
                if (late >= 5) L10n.t("ck.late", late) else L10n.t("ck.now")
            }
        }
        else -> L10n.t("ck.stopped")
    }
}
