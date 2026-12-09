"""Тесты ru.notify: что сессии сказать сейчас (ночь, вечерний вопрос, стресс, перерыв)."""
import os
import sqlite3
import sys
import unittest
from datetime import datetime
from unittest import mock
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

from ru import notify, stress  # noqa: E402
from ruenv import EnvMixin, setUpModule, tearDownModule  # noqa: F401,E402

MSK = ZoneInfo("Europe/Moscow")


def msk(s):
    return int(datetime.strptime(s, "%Y-%m-%d %H:%M").replace(tzinfo=MSK).timestamp())


def derived(nights=()):
    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE sleep_scores (night TEXT PRIMARY KEY, start_unix INTEGER, stop_unix INTEGER,"
                " onset_unix INTEGER, end_unix INTEGER)")
    for n, end in nights:
        con.execute("INSERT INTO sleep_scores VALUES (?, 0, ?, 0, ?)", (n, end, end))
    return con


def ep(a, b, hr=90.0, base=65.0):
    return {"start_unix": a, "end_unix": b, "hr_mean": hr, "hr_base": base, "hrv": None, "hrv_base": None}


def pend(con, now, episodes=None, status="ok", con_raw=None):
    res = {"status": status, "episodes": episodes or []}
    with mock.patch.object(stress, "stress_episodes", lambda *a, **k: res):
        return notify.pending(con, con_raw if con_raw is not None else sqlite3.connect(":memory:"), now)


def raw(push_unix=None):
    """oura.db в памяти; push_unix=None — без таблицы push_telemetry."""
    con = sqlite3.connect(":memory:")
    if push_unix is not None:
        con.execute("CREATE TABLE push_telemetry (source TEXT PRIMARY KEY, last_push_unix INTEGER, cursor INTEGER,"
                    " events_pushed INTEGER, last_status TEXT)")
        con.execute("INSERT INTO push_telemetry VALUES ('ring', ?, 0, 0, 'ok')", (push_unix - 3600,))
        con.execute("INSERT INTO push_telemetry VALUES ('phone', ?, 0, 0, 'ok')", (push_unix,))
    return con


def full(day="2026-12-08", ready=None):
    """derived.db полной схемы; ready — готовность ночи day (план: 90 → level 0, 75 → level 1)."""
    import derive_night
    from ru.schema import ensure_ru_schema
    con = sqlite3.connect(":memory:")
    derive_night.ensure_schema(con)
    ensure_ru_schema(con)
    if ready is not None:
        con.execute("INSERT INTO sleep_scores (night, score, total, start_unix) VALUES (?,?,?,?)",
                    (day, 80, 7.0, msk(day + " 00:00") - 3600))
        con.execute("INSERT INTO readiness (day, score, contributors, n_base, provisional) VALUES (?,?,?,?,?)",
                    (day, ready, "{}", 5, 0))
    return con


def screen(con, *spans):
    for a, b in spans:
        con.execute("INSERT INTO screen_intervals VALUES (?, ?)", (msk("2026-12-08 " + a), msk("2026-12-08 " + b)))


def kinds(items):
    return [i["kind"] for i in items]


class NightTest(unittest.TestCase):
    def test_night_after_5am_only(self):
        con = derived([("2026-12-08", msk("2026-12-08 04:30"))])
        self.assertEqual(kinds(pend(con, msk("2026-12-08 04:50"))), [])
        items = pend(con, msk("2026-12-08 05:00"))
        self.assertEqual(items, [{"kind": "night", "key": "2026-12-08", "text": "[oura] ночь 08.12 готова"}])

    def test_night_once(self):
        con = derived([("2026-12-08", msk("2026-12-08 06:30"))])
        now = msk("2026-12-08 07:00")
        self.assertEqual(kinds(pend(con, now)), ["night"])
        notify.mark_sent(con, "night", "2026-12-08", now)
        notify.mark_sent(con, "night", "2026-12-08", now + 60)     # повтор не ломает
        self.assertEqual(kinds(pend(con, now + 300)), [])

    def test_night_unfinished_or_old_skipped(self):
        con = derived([("2026-12-08", None)])
        self.assertEqual(kinds(pend(con, msk("2026-12-08 07:00"))), [])
        # первая выгрузка истории: о ночах старше вчерашней не пишем
        con = derived([("2026-12-01", msk("2026-12-01 07:00"))])
        self.assertEqual(kinds(pend(con, msk("2026-12-08 07:00"))), [])

    def test_empty_derived(self):
        self.assertEqual(pend(sqlite3.connect(":memory:"), msk("2026-12-08 22:00")), [])


class DiaryNoteTest(unittest.TestCase):
    """Вечерний вопрос задаёт приложение; сессии — только «что ещё» (diary_note)."""

    def note(self, con, day, text, ts, source="app"):
        con.execute("INSERT OR REPLACE INTO factors VALUES (?, 'note', ?, ?, ?)", (day, text, source, ts))

    def test_no_evening_question(self):
        self.assertEqual(kinds(pend(derived(), msk("2026-12-09 21:40"))), [])

    def test_diary_note_pending(self):
        con = full()
        ts = msk("2026-12-09 21:35")
        self.note(con, "2026-12-09", "соседи шумели", ts)
        self.assertEqual([i for i in pend(con, msk("2026-12-09 21:40")) if i["kind"] == "diary_note"],
                         [{"kind": "diary_note", "key": f"2026-12-09@{ts}",
                           "text": "[oura] дневник 09.12: соседи шумели"}])
        # после полуночи — ещё вчерашняя
        self.assertEqual(kinds(pend(con, msk("2026-12-10 00:20"))), ["diary_note"])

    def test_diary_note_once(self):
        con = full()
        ts = msk("2026-12-09 21:35")
        self.note(con, "2026-12-09", "соседи шумели", ts)
        notify.mark_sent(con, "diary_note", f"2026-12-09@{ts}", msk("2026-12-09 21:40"))
        self.assertEqual(kinds(pend(con, msk("2026-12-09 21:45"))), [])
        self.note(con, "2026-12-09", "соседи шумели до полуночи", ts + 600)
        items = pend(con, msk("2026-12-09 21:50"))
        self.assertEqual([i["key"] for i in items], [f"2026-12-09@{ts + 600}"])

    def test_diary_note_only_app_and_recent(self):
        con = full()
        self.note(con, "2026-12-09", "из телеграма", msk("2026-12-09 21:35"), source="tg")
        self.note(con, "2026-12-07", "давно", msk("2026-12-07 21:35"))
        self.assertEqual(kinds(pend(con, msk("2026-12-09 21:40"))), [])


class StepsTest(unittest.TestCase):
    """В 17:00 МСК — сколько шагов прошёл (раз в день, окно до 18:00)."""

    def act(self, steps=3650, low=87, med=28, high=1, ts="2026-12-08 16:45"):
        con = full()
        con.execute("INSERT INTO activity_daily (day, steps, low_min, medium_min, high_min, ts) VALUES (?,?,?,?,?,?)",
                    ("2026-12-08", steps, low, med, high, msk(ts)))
        return con

    def test_steps_window_and_text(self):
        con = self.act()
        self.assertEqual(kinds(pend(con, msk("2026-12-08 16:59"))), [])
        self.assertEqual(pend(con, msk("2026-12-08 17:00")),
                         [{"kind": "steps", "key": "2026-12-08",
                           "text": "[oura] шаги к 17:00: 3650 (данные на 16:45), активность: "
                                   "лёгкая 87 мин, средняя 28 мин, высокая 1 мин"}])
        self.assertEqual(kinds(pend(con, msk("2026-12-08 17:59"))), ["steps"])
        self.assertEqual(kinds(pend(con, msk("2026-12-08 18:00"))), [])

    def test_steps_ring_k_label(self):
        """Автокалибровка 08.12: k кольца ≠ 1,0 — подпись «(кольцо ×1,6)» после числа."""
        for k, label in ((1.6, " (кольцо ×1,6)"), (1.02, ""), (None, "")):
            with self.subTest(k=k):
                con = self.act()
                con.execute("UPDATE activity_daily SET steps_k=? WHERE day='2026-12-08'", (k,))
                self.assertEqual(pend(con, msk("2026-12-08 17:00"))[0]["text"],
                                 f"[oura] шаги к 17:00: 3650{label} (данные на 16:45), активность: "
                                 "лёгкая 87 мин, средняя 28 мин, высокая 1 мин")

    def test_steps_once(self):
        con = self.act()
        notify.mark_sent(con, "steps", "2026-12-08", msk("2026-12-08 17:01"))
        self.assertEqual(kinds(pend(con, msk("2026-12-08 17:10"))), [])

    def test_steps_no_data(self):
        for con in (full(), derived()):
            with self.subTest(con=con):
                self.assertEqual(pend(con, msk("2026-12-08 17:05")),
                                 [{"kind": "steps", "key": "2026-12-08",
                                   "text": "[oura] шаги к 17:00: нет данных за сегодня"}])

    def test_steps_not_in_hint_limit(self):
        con = self.act()
        for t in ("09:00", "11:00", "13:00"):
            notify.mark_sent(con, "stress", t, msk("2026-12-08 " + t))
        self.assertEqual(kinds(pend(con, msk("2026-12-08 17:05"))), ["steps"])


class CardTest(unittest.TestCase):
    """Инфографика: день 09:00–10:00 МСК, неделя — суббота 10:00–11:00 МСК."""

    def cards(self, con, at):
        return [i for i in pend(con, msk(at)) if i["kind"].startswith("card_")]

    def test_card_day_window(self):
        con = derived()
        self.assertEqual(self.cards(con, "2026-12-08 09:05"),
                         [{"kind": "card_day", "key": "2026-12-08", "text": "[oura] инфографика дня 08.12"}])
        self.assertEqual(self.cards(con, "2026-12-08 08:59"), [])
        self.assertEqual(self.cards(con, "2026-12-08 10:00"), [])

    def test_card_day_once(self):
        con = derived()
        notify.mark_sent(con, "card_day", "2026-12-08", msk("2026-12-08 09:01"))
        self.assertEqual(self.cards(con, "2026-12-08 09:30"), [])

    def test_card_week_saturday(self):
        con = derived()
        self.assertIn({"kind": "card_week", "key": "2026-12-12", "text": "[oura] инфографика недели 05.12–11.12"},
                      self.cards(con, "2026-12-12 10:05"))
        self.assertEqual([i["kind"] for i in self.cards(con, "2026-12-12 09:59")], ["card_day"])
        self.assertEqual([i["kind"] for i in self.cards(con, "2026-12-12 11:00")], [])
        self.assertEqual(self.cards(con, "2026-12-11 10:05"), [])

    def test_card_week_once(self):
        con = derived()
        notify.mark_sent(con, "card_week", "2026-12-12", msk("2026-12-12 10:01"))
        self.assertEqual(self.cards(con, "2026-12-12 10:30"), [])


class WeekReviewTest(unittest.TestCase):
    """Выводы недели: суббота 11:15–12:15 МСК, после сброса лимита."""

    def reviews(self, con, at):
        return [i for i in pend(con, msk(at)) if i["kind"] == "week_review"]

    def test_saturday_window(self):
        con = derived()
        self.assertEqual(self.reviews(con, "2026-12-12 11:20"),
                         [{"kind": "week_review", "key": "2026-12-12",
                           "text": "[oura] выводы недели 05.12–11.12"}])
        self.assertEqual(self.reviews(con, "2026-12-12 11:10"), [])
        self.assertEqual(self.reviews(con, "2026-12-12 12:15"), [])
        self.assertEqual(self.reviews(con, "2026-12-11 11:20"), [])

    def test_once(self):
        con = derived()
        notify.mark_sent(con, "week_review", "2026-12-12", msk("2026-12-12 11:16"))
        self.assertEqual(self.reviews(con, "2026-12-12 11:40"), [])


class StressNotifyTest(unittest.TestCase):
    def test_stress_text_and_key(self):
        a = msk("2026-12-08 14:05")
        items = pend(derived(), msk("2026-12-08 14:40"), [ep(a, a + 1200, 88.3, 65.0)])
        self.assertEqual(items, [{"kind": "stress", "key": str(a),
                                  "text": "[oura] стресс 14:05–14:25, пульс 88 при норме покоя 65 → медитация 10 мин"}])

    def test_stress_quiet_hours(self):
        a = msk("2026-12-08 21:40")
        self.assertNotIn("stress", kinds(pend(derived(), msk("2026-12-08 22:05"), [ep(a, a + 900)])))
        a = msk("2026-12-08 07:30")
        self.assertEqual(kinds(pend(derived(), msk("2026-12-08 07:55"), [ep(a, a + 900)])), [])
        self.assertEqual(kinds(pend(derived(), msk("2026-12-08 08:05"), [ep(a + 1800, a + 2700)])), ["stress"])

    def test_hint_2h_gap(self):
        con = derived()
        notify.mark_sent(con, "stress", "1", msk("2026-12-08 12:00"))
        a = msk("2026-12-08 13:30")
        self.assertEqual(kinds(pend(con, msk("2026-12-08 13:55"), [ep(a, a + 900)])), [])
        self.assertEqual(kinds(pend(con, msk("2026-12-08 14:05"), [ep(a, a + 900)])), ["stress"])
        con = derived()
        notify.mark_sent(con, "break", "screen:1", msk("2026-12-08 12:00"))     # break тоже держит паузу
        self.assertEqual(kinds(pend(con, msk("2026-12-08 13:55"), [ep(a, a + 900)])), [])

    def test_stress_max_3_per_day(self):
        con = derived()
        for h in ("08:10", "11:20", "14:30"):
            notify.mark_sent(con, "stress", h, msk(f"2026-12-08 {h}"))
        a = msk("2026-12-08 18:00")
        self.assertEqual(kinds(pend(con, msk("2026-12-08 18:20"), [ep(a, a + 900)])), [])
        # вчерашние не считаются
        a = msk("2026-12-09 12:00")     # вне окна card_day 09–10
        self.assertEqual(kinds(pend(con, msk("2026-12-09 12:20"), [ep(a, a + 900)])), ["stress"])

    def test_stress_already_sent_and_one_per_run(self):
        con = derived()
        a = msk("2026-12-08 13:00")
        b = msk("2026-12-08 13:40")
        items = pend(con, msk("2026-12-08 14:00"), [ep(a, a + 900), ep(b, b + 900)])
        self.assertEqual([i["key"] for i in items if i["kind"] == "stress"], [str(b)])   # самый свежий
        notify.mark_sent(con, "stress", str(b), msk("2026-12-08 14:00"))
        self.assertNotIn("stress", kinds(pend(con, msk("2026-12-08 17:30"), [ep(b, b + 900)])))   # 17:30 — ещё и шаги

    def test_stress_skips_when_no_day_data(self):
        for st in ("no_day_data", "no_baseline"):
            self.assertEqual(kinds(pend(derived(), msk("2026-12-08 14:00"), [], st)), [])


class BreakTest(unittest.TestCase):
    NOW = "2026-12-08 13:50"

    def go(self, con, now=None, push=None, episodes=None):
        now = msk(now or self.NOW)
        return [i for i in pend(con, now, episodes, con_raw=raw(now - 300 if push is None else push))
                if i["kind"] in ("stress", "break")]

    def test_screen_break_nida(self):
        con = full(ready=90)
        screen(con, ("12:00", "12:50"), ("12:53", "13:40"))           # пауза 3 мин склеивается
        self.assertEqual(self.go(con), [{"kind": "break", "key": "screen:" + str(msk("2026-12-08 12:00")),
                                         "text": "[oura] перерыв: экран 1 ч 40 мин без паузы → нидра 20 мин"}])

    def test_screen_break_nap_before_15(self):
        con = full(ready=75)
        screen(con, ("11:00", "11:50"), ("11:53", "12:50"))
        self.assertEqual([i["text"] for i in self.go(con, "2026-12-08 13:00")],
                         ["[oura] перерыв: экран 1 ч 50 мин без паузы → сон до 20 мин"])
        con = full(ready=75)
        screen(con, ("14:00", "15:40"))
        self.assertEqual([i["text"] for i in self.go(con, "2026-12-08 15:50")],
                         ["[oura] перерыв: экран 1 ч 40 мин без паузы → нидра 20 мин"])

    def test_screen_gap_breaks_run(self):
        con = full(ready=90)
        screen(con, ("12:00", "12:50"), ("12:56", "13:40"))           # пауза 6 мин рвёт сессию
        self.assertEqual(self.go(con), [])

    def test_screen_run_old(self):
        con = full(ready=90)
        screen(con, ("11:30", "13:20"))                               # кончилась 30 мин назад
        self.assertEqual(self.go(con), [])
        con = full(ready=90)
        screen(con, ("11:50", "13:20"), ("13:40", "13:45"))           # последняя сессия короткая
        self.assertEqual(self.go(con), [])

    def test_screen_once(self):
        con = full(ready=90)
        screen(con, ("12:00", "13:40"))
        item = self.go(con)[0]
        notify.mark_sent(con, "break", item["key"], msk(self.NOW))
        self.assertEqual(self.go(con, "2026-12-08 13:55"), [])

    def test_plan_reminder(self):
        con = full(ready=75)
        items = self.go(con, "2026-12-08 13:35")
        self.assertEqual(items, [{"kind": "break", "key": "plan:2026-12-08",
                                  "text": "[oura] перерыв: по утреннему плану (готовность 75) "
                                          "→ сон до 20 мин или нидра 20 мин"}])
        self.assertEqual(self.go(con, "2026-12-08 13:20"), [])
        self.assertEqual(self.go(con, "2026-12-08 15:05"), [])
        self.assertEqual(self.go(full(ready=90), "2026-12-08 13:35"), [])
        self.assertEqual(self.go(full(), "2026-12-08 13:35"), [])           # ночи нет — плана нет
        notify.mark_sent(con, "break", "plan:2026-12-08", msk("2026-12-08 13:35"))
        self.assertEqual(self.go(con, "2026-12-08 13:40"), [])

    def test_break_stale_phone(self):
        con = full(ready=90)
        screen(con, ("12:00", "13:40"))
        self.assertEqual(self.go(con, push=msk(self.NOW) - 40 * 60), [])
        self.assertEqual([i for i in pend(con, msk(self.NOW), con_raw=raw()) if i["kind"] == "break"], [])

    def test_break_after_rest(self):
        con = full(ready=90)
        screen(con, ("12:00", "13:40"))
        con.execute("INSERT INTO rests (start_unix, end_unix) VALUES (?, ?)",
                    (msk("2026-12-08 12:20"), msk("2026-12-08 12:50")))
        self.assertEqual(self.go(con), [])

    def test_break_quiet_hours(self):
        con = full(ready=90)
        con.execute("INSERT INTO screen_intervals VALUES (?, ?)", (msk("2026-12-08 20:30"), msk("2026-12-08 22:05")))
        self.assertEqual(self.go(con, "2026-12-08 22:10"), [])

    def test_shared_limit(self):
        con = full(ready=90)
        screen(con, ("13:20", "15:00"))
        for k, t in (("stress", "08:10"), ("stress", "10:20"), ("break", "12:30")):
            notify.mark_sent(con, k, t, msk("2026-12-08 " + t))
        a = msk("2026-12-08 14:40")
        self.assertEqual(self.go(con, "2026-12-08 15:05", episodes=[ep(a, a + 900)]), [])

    def test_stress_wins_one_hint_per_run(self):
        con = full(ready=90)
        screen(con, ("12:00", "13:40"))
        a = msk("2026-12-08 13:20")
        self.assertEqual(kinds(self.go(con, episodes=[ep(a, a + 900)])), ["stress"])


class CliTest(unittest.TestCase):
    def test_cli_pending_and_sent(self):
        import io
        import json
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            der = os.path.join(d, "derived.db")
            c = derived([("2026-12-08", msk("2026-12-08 06:00"))])
            c.commit()
            c.execute("VACUUM INTO ?", (der,))
            now = str(msk("2026-12-08 07:00"))
            args = ["--derived", der, "--raw", os.path.join(d, "none.db"), "--now", now]
            out = io.StringIO()
            with mock.patch("sys.stdout", out):
                self.assertEqual(notify.main(args + ["pending"]), 0)
            self.assertEqual([i["kind"] for i in json.loads(out.getvalue())], ["night"])
            self.assertEqual(notify.main(args + ["sent", "night", "2026-12-08"]), 0)
            self.assertEqual(notify.main(args + ["sent", "bogus", "x"]), 2)
            self.assertEqual(notify.main(args + ["sent", "break", "plan:2026-12-08"]), 0)
            self.assertEqual(notify.main(args + ["sent", "card_week", "2026-12-12"]), 0)
            self.assertEqual(notify.main(args + ["sent", "card_day", "2026-12-08"]), 0)
            out = io.StringIO()
            with mock.patch("sys.stdout", out):
                notify.main(args + ["pending"])
            self.assertEqual(json.loads(out.getvalue()), [])
            # нет derived.db — пустой список, не ошибка
            out = io.StringIO()
            with mock.patch("sys.stdout", out):
                self.assertEqual(notify.main(["--derived", os.path.join(d, "x.db"), "--now", now, "pending"]), 0)
            self.assertEqual(json.loads(out.getvalue()), [])


if __name__ == "__main__":
    unittest.main()


class EnglishTest(EnvMixin, unittest.TestCase):
    """OURA_LANG=en, TZ=UTC: тексты событий на английском, время по TZ."""

    def test_night_and_steps_english(self):
        with self.env(OURA_LANG="en", TZ="UTC"):
            utc = lambda s: int(datetime.strptime(s, "%Y-%m-%d %H:%M").replace(tzinfo=ZoneInfo("UTC")).timestamp())
            con = derived([("2026-12-08", utc("2026-12-08 06:30"))])
            self.assertEqual(pend(con, utc("2026-12-08 07:00")),
                             [{"kind": "night", "key": "2026-12-08", "text": "[oura] night Dec 08 ready"}])
            con = full()
            con.execute("INSERT INTO activity_daily (day, steps, low_min, medium_min, high_min, ts, steps_k)"
                        " VALUES (?,?,?,?,?,?,?)", ("2026-12-08", 3650, 87, 28, 1, utc("2026-12-08 16:45"), 1.6))
            self.assertEqual(pend(con, utc("2026-12-08 17:00"))[0]["text"],
                             "[oura] steps by 17:00: 3650 (ring ×1.6) (data as of 16:45), activity: "
                             "low 87 min, medium 28 min, high 1 min")
