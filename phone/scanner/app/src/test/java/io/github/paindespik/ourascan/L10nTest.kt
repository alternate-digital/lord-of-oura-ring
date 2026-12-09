package io.github.paindespik.ourascan

import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Test

class L10nTest {
    private val ph = Regex("%(\\d+\\$)?[-#+ 0,(]*\\d*(\\.\\d+)?[a-zA-Z%]")
    private fun holders(s: String) = ph.findAll(s).map { it.value }.sorted().toList()

    @After fun reset() { L10n.lang = Lang.EN }

    @Test fun catalogsHaveSameKeys() {
        assertEquals(L10n.en.keys.sorted(), L10n.ru.keys.sorted())
    }

    @Test fun placeholdersMatchInBothLanguages() {
        for (k in L10n.en.keys) assertEquals(k, holders(L10n.en.getValue(k)), holders(L10n.ru.getValue(k)))
    }

    @Test fun unknownKeyReturnsKey() {
        assertEquals("no.such.key", L10n.t("no.such.key"))
    }

    @Test fun languageSwitches() {
        L10n.lang = Lang.RU; assertEquals("Сон", L10n.t("sleep"))
        L10n.lang = Lang.EN; assertEquals("Sleep", L10n.t("sleep"))
    }

    @Test fun formatsArguments() {
        L10n.lang = Lang.EN; assertEquals("Volume: 75 %", L10n.t("glass.volume", 75))
        L10n.lang = Lang.RU; assertEquals("Громкость: 75 %", L10n.t("glass.volume", 75))
    }

    @Test fun systemChoiceFollowsSystemLanguage() {
        assertEquals(Lang.RU, AppLang.resolve(Choice.SYSTEM, "ru"))
        assertEquals(Lang.EN, AppLang.resolve(Choice.SYSTEM, "de"))
        assertEquals(Lang.EN, AppLang.resolve(Choice.EN, "ru"))
        assertEquals(Lang.RU, AppLang.resolve(Choice.RU, "en"))
    }

    @Test fun languageRowCyclesThroughChoices() {
        assertEquals(Choice.EN, AppLang.next(Choice.SYSTEM))
        assertEquals(Choice.RU, AppLang.next(Choice.EN))
        assertEquals(Choice.SYSTEM, AppLang.next(Choice.RU))
    }

    /** Строки сервисов и графиков (OuraWorker, Pusher, RecoveryPlayerService, TodayViews, VoiceAlert, DbShare). */
    @Test fun uiStringsInEnglish() {
        assertEquals("Sync now", L10n.t("m.sync_now"))
        assertEquals("Last sync: never — 10:00", L10n.t("m.last_sync", L10n.t("m.never"), " — 10:00"))
        assertEquals("present (32 B)", L10n.t("m.key_yes", 32))
        assertEquals("Evening diary · 09.12", L10n.t("d.title", "09.12"))
        assertEquals("anything about the day — the assistant will read it", L10n.t("d.more_hint"))
        assertEquals("Assistant is busy, try again later", L10n.t("tk.busy"))
        assertEquals("Awakenings: 00:12 (6 min)", L10n.t("ch.wakes", "00:12 (6 min)"))
        assertEquals(listOf("recovery", "calm", "tension", "stress"), L10n.t("ch.zones").split(","))
        assertEquals(" · HR 92", L10n.t("ch.hr", 92))
    }

    @Test fun serviceStringsInEnglish() {
        assertEquals("Ring sync", L10n.t("w.channel"))
        assertEquals("Ring: battery 15 %", L10n.t("w.battery", 15))
        assertEquals("phone OK (screen 2, steps 30, battery 80)", L10n.t("push.ok", 2, 30, "80"))
        assertEquals("Recovery", L10n.t("rp.title"))
        assertEquals("Mon", L10n.t("tv.dow").split(",")[0])
        assertEquals("HR 50–70", L10n.t("tv.hr", 50, 70))
        assertEquals("Assistant voice", L10n.t("va.channel"))
        assertEquals("no database yet", L10n.t("db.none"))
    }
}
