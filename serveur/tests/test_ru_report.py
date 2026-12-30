"""Тесты ru.report: пробуждения 0:30–3:30 МСК, отчёт ночи, корреляции."""
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

from ru import report  # noqa: E402
from ruenv import EnvMixin, setUpModule, tearDownModule  # noqa: F401,E402

MSK = ZoneInfo("Europe/Moscow")


def msk(s):
    """'2026-09-02 23:00' (МСК) → unix."""
    return int(datetime.strptime(s, "%Y-%m-%d %H:%M").replace(tzinfo=MSK).timestamp())


def stages_with_wake(start, wake_at, n_awake, total=900):
    """Сон 'light' от start, эпохи 'awake' с момента wake_at, n_awake штук."""
    st = ["light"] * total
    i0 = (wake_at - start) // 30
    for i in range(i0, i0 + n_awake):
        st[i] = "awake"
    return st


class WakesTest(unittest.TestCase):
    START = msk("2026-09-01 23:00")

    def test_wake_detected(self):
        st = stages_with_wake(self.START, msk("2026-09-02 01:10"), 12)
        self.assertEqual(report.wakes(st, self.START),
                         [{"start": "01:10", "end": "01:16", "min": 6.0}])

    def test_short_wake_ignored(self):
        st = stages_with_wake(self.START, msk("2026-09-02 01:10"), 9)
        self.assertEqual(report.wakes(st, self.START), [])

    def test_wake_clipped_to_window(self):
        st = stages_with_wake(self.START, msk("2026-09-02 00:25"), 24)   # 00:25–00:37
        st2 = stages_with_wake(self.START, msk("2026-09-02 03:25"), 16)  # 03:25–03:33
        for i, s in enumerate(st2):
            if s == "awake":
                st[i] = "awake"
        self.assertEqual(report.wakes(st, self.START), [
            {"start": "00:30", "end": "00:37", "min": 7.0},
            {"start": "03:25", "end": "03:30", "min": 5.0},
        ])
        # до окна 8 мин бодрствования, внутри окна — 4 мин → не пробуждение
        st4 = stages_with_wake(self.START, msk("2026-09-02 00:22"), 24)  # 00:22–00:34
        self.assertEqual(report.wakes(st4, self.START), [])

    def test_wake_before_midnight_start(self):
        # отход ко сну после полуночи: окно считается по времени суток МСК
        start = msk("2026-09-02 00:40")
        st = stages_with_wake(start, msk("2026-09-02 02:00"), 20)
        self.assertEqual(report.wakes(st, start),
                         [{"start": "02:00", "end": "02:10", "min": 10.0}])


    def test_sleep_onset_not_a_wake(self):
        # отбой в 01:00, засыпание 15 мин — это латентность, не пробуждение
        start = msk("2026-09-02 01:00")
        st = ["awake"] * 30 + ["light"] * 200
        self.assertEqual(report.wakes(st, start), [])
        # а бодрствование после первого сна — пробуждение
        st2 = ["awake"] * 30 + ["light"] * 20 + ["awake"] * 20 + ["light"] * 100
        self.assertEqual(report.wakes(st2, start),
                         [{"start": "01:25", "end": "01:35", "min": 10.0}])


def add_hist(con, night, start, total=420.0, hr_min=60.0, hrv=30.0, wakes=None, sleep_score=None, readiness=None):
    """Ночь из выгрузки Oura в hist_night; start — 'YYYY-MM-DD HH:MM' МСК."""
    from ru.schema import ensure_ru_schema
    ensure_ru_schema(con)
    t0 = msk(start)
    con.execute("INSERT INTO hist_night (night, start_unix, end_unix, total_min, hr_min, hrv_avg, wakes, "
                "sleep_score, readiness) VALUES (?,?,?,?,?,?,?,?,?)",
                (night, t0, t0 + 8 * 3600, total, hr_min, hrv, json.dumps(wakes or []), sleep_score, readiness))
    con.commit()


class HistoryTest(unittest.TestCase):
    def setUp(self):
        self.con = sqlite3.connect(":memory:")
        self.raw = sqlite3.connect(":memory:")

    def tearDown(self):
        self.con.close()
        self.raw.close()

    def test_norms_median_and_bedtime_wrap(self):
        add_hist(self.con, "2026-03-01", "2026-02-28 23:50", total=400, hr_min=60, hrv=30)
        add_hist(self.con, "2026-03-02", "2026-03-02 00:10", total=420, hr_min=62, hrv=40)
        self.assertEqual(report.norms(self.con, "2026-03-10"),
                         {"n": 2, "hr_min": 61.0, "hrv": 35.0, "total_min": 410.0, "bedtime": "00:00"})
        self.assertEqual(report.norms(self.con, "2026-03-02")["n"], 1)
        self.assertEqual(report.norms(self.con, "2026-03-01")["n"], 0)

    def test_correlate_uses_history(self):
        w = [{"start": "01:00", "end": "01:20", "min": 20.0}]
        add_hist(self.con, "2026-03-02", "2026-03-01 23:30", wakes=w)
        add_hist(self.con, "2026-03-03", "2026-03-03 00:30", wakes=w)
        add_hist(self.con, "2026-03-04", "2026-03-03 23:00")
        for d, summ in (("2026-03-01", "stressful"), ("2026-03-02", "normal"), ("2026-03-03", "restored")):
            self.con.execute("INSERT INTO hist_day VALUES (?, ?, 80, 60, 30, ?)", (d, 3000 if d == "2026-03-03" else 9000, summ))
        self.con.execute("INSERT INTO hist_workout VALUES ('w1', '2026-03-01', 'walking', 'easy', ?, ?, 100, 'manual')",
                         (msk("2026-03-01 18:00"), msk("2026-03-01 19:00")))
        self.con.execute("INSERT INTO hist_tag VALUES ('t1', '2026-03-02', ?, '[\"tag_generic_meditation\"]', NULL)",
                         (msk("2026-03-02 21:00"),))
        self.con.commit()
        c = report.correlate(self.con, self.raw)
        self.assertEqual(c["sources"], {"ring": 0, "oura_export": 3})
        self.assertEqual((c["n"], c["nights_with_wakes"]), (3, 2))
        f = c["factors"]
        self.assertEqual((f["workout_evening"]["with"], f["workout_evening"]["without"]), (1, 2))
        self.assertEqual(f["workout_evening"]["wake_share_with"], 1.0)
        self.assertEqual((f["meditation_tag"]["with"], f["meditation_tag"]["without"]), (1, 2))
        self.assertEqual((f["stressful_day"]["with"], f["stressful_day"]["wake_share_with"]), (1, 1.0))
        self.assertEqual(f["steps_day_low"]["with"], 1)
        self.assertEqual((f["late_bedtime"]["with"], f["late_bedtime"]["wake_share_with"]), (1, 1.0))
        self.assertEqual(f["caffeine_late"]["unknown"], 3)

    def test_correlate_no_hist_day_unknown(self):
        add_hist(self.con, "2026-03-02", "2026-03-01 23:30")
        c = report.correlate(self.con, self.raw)
        self.assertEqual(c["factors"]["workout_evening"]["unknown"], 1)
        self.assertEqual(c["factors"]["meditation_tag"]["unknown"], 1)


class FoodReportTest(unittest.TestCase):
    """Данные вечернего разбора питания (ru.report.food)."""
    DAY = "2026-12-10"
    NEXT = "2026-12-11"

    def setUp(self):
        from ru.schema import ensure_ru_schema
        self.der = sqlite3.connect(":memory:")
        self.raw = sqlite3.connect(":memory:")
        ensure_ru_schema(self.der)
        self.addCleanup(self.der.close)
        self.addCleanup(self.raw.close)

    def set_plan(self, start_kg=78.5, goal_kg=69.0):
        from ru import food
        food.set_plan(self.der, self.DAY, start_kg, goal_kg, "2027-04-30", 3, now=msk("2026-12-10 09:00"))

    def weights(self, kg):
        from ru import food
        for back, v in zip((2, 1, 0), kg):
            day = f"2026-12-{10 - back:02d}"
            food.put_body(self.der, day, "weight", v, "tg", msk(f"{day} 08:00"))

    def test_without_plan_none(self):
        self.assertIsNone(report.food_report(self.der, self.raw, self.DAY))

    def test_fields(self):
        from ru import food
        from ru.factors import add_factors
        self.set_plan()
        self.weights((78.0, 78.6, 78.2))
        add_factors(self.der, self.DAY, {"rules": "0", "trigger": "компания", "late_meal": "1"})
        food.add_mark(self.der, self.DAY, "treat", "сладкое", "voice", msk("2026-12-10 16:00"))
        food.streak_done(self.der, self.DAY)
        self.der.commit()
        r = report.food_report(self.der, self.raw, self.DAY)
        self.assertEqual(set(r), {"day", "diary", "rules", "trigger", "late_meal", "marks", "treats",
                                  "weight", "body", "to_goal", "zone_text", "streak", "tomorrow", "risk",
                                  "red_week_plan"})
        self.assertEqual(r["day"], self.DAY)
        self.assertTrue(r["diary"])
        self.assertEqual((r["rules"], r["trigger"], r["late_meal"]), (0, "компания", 1))
        self.assertEqual([(m["kind"], m["what"]) for m in r["marks"]], [("treat", "сладкое")])
        self.assertEqual(r["treats"], {"week": 3, "used": 1, "left": 2})
        self.assertEqual((r["weight"]["avg"], r["weight"]["zone"]), (78.27, "green"))
        self.assertEqual(r["to_goal"], round(78.27 - 69.0, 1))
        self.assertEqual(r["zone_text"], "зелёная")
        self.assertTrue(r["streak"]["today_done"])
        self.assertEqual(r["tomorrow"], {"guests": False})
        self.assertEqual(r["risk"]["level"], "low")
        self.assertFalse(r["red_week_plan"])

    def test_red_zone_plans_week(self):
        self.set_plan()
        self.weights((101.0, 101.2, 100.8))
        r = report.food_report(self.der, self.raw, self.DAY)
        self.assertEqual(r["weight"]["zone"], "red")
        self.assertEqual(r["zone_text"], "красная")
        self.assertTrue(r["red_week_plan"])

    def test_guests_tomorrow(self):
        from ru import food
        self.set_plan()
        food.add_mark(self.der, self.NEXT, "guests", {"at": "19:00", "plan": "2 кружки", "limit": 2},
                      "app", msk("2026-12-10 20:00"))
        r = report.food_report(self.der, self.raw, self.DAY)
        self.assertEqual(r["tomorrow"], {"guests": True})
        self.assertEqual(r["marks"], [])

    def test_no_diary(self):
        self.set_plan()
        r = report.food_report(self.der, self.raw, self.DAY)
        self.assertFalse(r["diary"])
        self.assertEqual((r["rules"], r["trigger"], r["late_meal"]), (None, None, None))


class ReportTest(EnvMixin, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import derive_night as dn
        import synth
        cls.tmp = tempfile.TemporaryDirectory()
        cls.raw = os.path.join(cls.tmp.name, "oura.db")
        cls.der = os.path.join(cls.tmp.name, "derived.db")
        synth.build(cls.raw, nights=3)
        dn.run(cls.raw, cls.der, recompute_all=True, log=lambda *_: None)
        con = sqlite3.connect(cls.der)
        con.row_factory = sqlite3.Row
        cls.nights = [n["night"] for n in dn.nights_table(con)]
        con.close()
        cls.empty_raw = os.path.join(cls.tmp.name, "empty.db")
        sqlite3.connect(cls.empty_raw).close()

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def connect(self, raw=None):
        der = sqlite3.connect(self.der)
        rawc = sqlite3.connect(raw or self.raw)
        self.addCleanup(der.close)
        self.addCleanup(rawc.close)
        return der, rawc

    def copy_der(self):
        path = os.path.join(self.tmp.name, f"der-{self._testMethodName}.db")
        shutil.copy(self.der, path)
        der, raw = sqlite3.connect(path), sqlite3.connect(self.raw)
        self.addCleanup(der.close)
        self.addCleanup(raw.close)
        return der, raw

    def test_history_nights_ring_priority(self):
        der, raw = self.copy_der()
        ring = self.nights[-1]
        add_hist(der, ring, "2026-01-01 23:00", total=1.0)
        add_hist(der, "2020-01-02", "2020-01-01 23:00")
        h = report.history_nights(der)
        self.assertEqual([x["night"] for x in h], sorted([*self.nights, "2020-01-02"]))
        by = {x["night"]: x for x in h}
        self.assertEqual(by[ring]["source"], "ring")
        self.assertNotEqual(by[ring]["total_min"], 1.0)
        self.assertEqual(by["2020-01-02"]["source"], "oura_export")
        self.assertEqual(by["2020-01-02"]["bedtime"], "23:00")
        self.assertEqual(set(by[ring]), {"night", "bedtime", "wake_time", "total_min", "hr_min", "hrv", "wakes", "source",
                                         "sleep_score", "readiness"})

    def test_history_wake_threshold_same_for_ring(self):
        """История и correlate: пробуждение ≥ 10 мин и для ночей кольца (как в выгрузке Oura)."""
        der, raw = self.copy_der()
        ring = self.nights[-1]
        start = der.execute("SELECT start_unix FROM sleep_scores WHERE night=?", (ring,)).fetchone()[0]
        n = der.execute("SELECT COUNT(*) FROM night_staging WHERE night=?", (ring,)).fetchone()[0]
        st = stages_with_wake(start, start + 20 * 60, 12, total=n)          # синт. отбой 02:30 → 02:50, 6 мин
        der.execute("DELETE FROM night_staging WHERE night=?", (ring,))
        der.executemany("INSERT INTO night_staging VALUES (?,?,?)", [(ring, i, x) for i, x in enumerate(st)])
        self.assertEqual(len(report.night_report(der, raw, ring)["wakes"]), 1)   # утренний разбор — от 5 мин
        by = {x["night"]: x for x in report.history_nights(der)}
        self.assertEqual(by[ring]["wakes"], [])
        c = report.correlate(der, raw)
        self.assertEqual(c["nights_with_wakes"], sum(1 for x in by.values() if x["wakes"]))

    def test_night_report_diff(self):
        der, raw = self.copy_der()
        night = self.nights[-1]
        st = der.execute("SELECT start_unix FROM sleep_scores WHERE night=?", (night,)).fetchone()[0]
        from ru.schema import ensure_ru_schema
        ensure_ru_schema(der)
        der.execute("INSERT INTO hist_night (night, start_unix, total_min, hr_min, hrv_avg, wakes) VALUES (?,?,?,?,?,'[]')",
                    (night, st - 600, 400.0, 50.0, 20.0))
        der.commit()
        r = report.night_report(der, raw, night)
        self.assertEqual(r["diff"], {"total_min": round(r["total_sleep_min"] - 400.0, 1),
                                     "hr_min": round(r["hr_min"] - 50.0, 1),
                                     "hrv": round(r["hrv_rmssd"] - 20.0, 1), "bedtime_min": 10})
        self.assertIsNone(report.night_report(der, raw, self.nights[0])["diff"])
        self.assertEqual(r["norm"]["n"], len(self.nights) - 1)

    def test_night_report_has_activity(self):
        """Активность вечера: баллы дня, неделя на конец дня, цель, статус (план, Task 4)."""
        from datetime import date, timedelta
        der, raw = self.copy_der()
        night = self.nights[-1]
        evening = (date.fromisoformat(night) - timedelta(days=1)).isoformat()
        der.execute("INSERT OR REPLACE INTO activity_daily (day, steps, low_min, medium_min, high_min, worn_min)"
                    " VALUES (?, 5000, 20, 40, 10, 600)", (evening,))
        der.commit()
        a = report.night_report(der, raw, night)["activity"]
        self.assertEqual(set(a), {"day", "points", "week_points", "goal", "status"})
        self.assertEqual((a["day"], a["points"], a["goal"]), (evening, 60, 600))
        self.assertGreaterEqual(a["week_points"], 60)
        self.assertIn(a["status"], ("on_track", "done", "behind", "idle2"))

    def test_night_report_food_line(self):
        """Строка питания утром: средняя, зона, до цели, запас, риск; поздний ужин — при показе."""
        from datetime import date, timedelta
        from ru import food
        der, raw = self.copy_der()
        night = self.nights[-1]
        self.assertIsNone(report.night_report(der, raw, night)["food"])
        goal_day = (date.fromisoformat(night) + timedelta(days=120)).isoformat()
        food.set_plan(der, night, 78.5, 69.0, goal_day, 3)
        food.put_body(der, night, "weight", 78.1, "tg", msk(f"{night} 09:00"))
        f = report.night_report(der, raw, night)["food"]
        self.assertEqual(set(f), {"avg", "zone", "to_goal", "treats", "risk", "body"})
        self.assertEqual((f["avg"], f["zone"], f["to_goal"]), (78.1, "green", 9.1))
        self.assertIsNone(f["body"])
        self.assertEqual(f["treats"], {"week": 3, "used": 0, "left": 3})
        self.assertIn("level", f["risk"])
        food.set_late_meal_show(der, True)
        self.assertIn("late_meal", report.night_report(der, raw, night)["food"])

    def test_night_report_illness(self):
        der, raw = self.copy_der()
        night = self.nights[-1]
        der.execute("UPDATE sleep_scores SET temp_dev=1.2 WHERE night=?", (night,))
        der.commit()
        r = report.night_report(der, raw, night)
        self.assertTrue(r["illness"]["alert"])
        self.assertTrue(r["illness"]["text"].startswith("похоже на начало простуды: температура +1,2 °C"))
        self.assertIn("интенсивную тренировку не планировать", r["plan"]["steps"])
        self.assertTrue(r["plan"]["reason"].endswith("признаки болезни"))
        der.execute("UPDATE sleep_scores SET temp_dev=0.1 WHERE night=?", (night,))
        der.commit()
        r = report.night_report(der, raw, night)
        self.assertFalse(r["illness"]["alert"])
        self.assertNotIn("признаки болезни", r["plan"]["reason"])

    def test_night_report_keys(self):
        der, raw = self.connect()
        night = self.nights[-1]
        from ru.factors import add_factors
        from datetime import date, timedelta
        evening = (date.fromisoformat(night) - timedelta(days=1)).isoformat()
        add_factors(der, evening, {"caffeine_last": "16:30", "walk": "1"})
        r = report.night_report(der, raw, night)
        for k in ("night", "bedtime", "wake_time", "total_sleep_min", "efficiency", "wakes",
                  "awakenings_total", "hr_min", "hrv_rmssd", "temp_dev", "readiness",
                  "sleep_score", "battery_pct", "evening", "stress", "missing", "norm", "diff", "plan", "illness"):
            self.assertIn(k, r)
        self.assertEqual(set(r["evening"]), {"steps_3h", "screen_min_1h", "factors", "workout_end",
                                             "meditation_tag", "day_summary", "steps_day"})
        self.assertEqual(set(r["stress"]) >= {"status", "episodes"}, True)
        self.assertEqual(r["night"], night)
        self.assertRegex(r["bedtime"], r"^\d\d:\d\d$")
        self.assertEqual(r["sleep_score"]["source"], "ring")
        self.assertEqual(set(r["plan"]), {"level", "nap", "reason", "steps"})
        self.assertEqual(set(r["readiness"]), {"score", "rating", "provisional", "weak", "calibration", "source"})
        sc = der.execute("SELECT score FROM sleep_scores WHERE night=?", (night,)).fetchone()[0]
        self.assertEqual(r["sleep_score"]["score"], None if sc is None else round(sc))
        self.assertIsInstance(r["wakes"], list)
        self.assertGreater(r["total_sleep_min"], 0)
        self.assertEqual(r["evening"]["factors"], {"caffeine_last": "16:30", "walk": "1"})
        self.assertIsInstance(r["evening"]["steps_3h"], int)
        # время в МСК, независимо от TZ процесса
        row = der.execute("SELECT start_unix FROM sleep_scores WHERE night=?", (night,)).fetchone()
        self.assertEqual(r["bedtime"], datetime.fromtimestamp(row[0], MSK).strftime("%H:%M"))

    def test_screen_minutes_and_battery(self):
        der, raw = self.connect()
        night = self.nights[-1]
        onset = der.execute("SELECT COALESCE(onset_unix, start_unix) FROM sleep_scores WHERE night=?",
                            (night,)).fetchone()[0]
        from ru.ingest_phone import add_screen_interval
        from ru.schema import ensure_ru_schema
        ensure_ru_schema(der)
        add_screen_interval(der, onset - 7200, onset - 3000)   # 10 мин внутри часа
        add_screen_interval(der, onset - 600, onset + 600)     # 10 мин внутри часа
        der.execute("INSERT OR REPLACE INTO ring_battery VALUES (?, ?)", (onset, 42))
        der.commit()
        try:
            r = report.night_report(der, raw, night)
            self.assertEqual(r["evening"]["screen_min_1h"], 20.0)
            self.assertEqual(r["battery_pct"], 42)
        finally:
            der.execute("DELETE FROM screen_intervals")
            der.execute("DELETE FROM ring_battery")
            der.commit()

    def test_missing_evening_is_null(self):
        der, raw = self.connect(self.empty_raw)
        r = report.night_report(der, raw, self.nights[-1])
        self.assertIsNone(r["evening"]["steps_3h"])
        self.assertIsNone(r["evening"]["screen_min_1h"])
        self.assertIsNone(r["battery_pct"])
        text = " ".join(r["missing"])
        self.assertIn("шаг", text)
        self.assertIn("экран", text)

    def test_missing_english(self):
        der, raw = self.connect(self.empty_raw)
        with self.env(OURA_LANG="en", TZ="UTC"):
            r = report.night_report(der, raw, self.nights[-1])
        text = " ".join(r["missing"])
        self.assertIn("no steps for 3 h before bed", text)
        self.assertIn("no screen data", text)
        self.assertNotRegex(text, "[а-яА-Я]")
        self.assertRegex(r["bedtime"], r"^\d\d:\d\d$")

    def test_unknown_night(self):
        der, raw = self.connect()
        with self.assertRaises(KeyError):
            report.night_report(der, raw, "2000-01-01")

    def test_week_report(self):
        der, raw = self.connect()
        w = report.week_report(der, raw, self.nights[-1])
        self.assertEqual(w["nights"], len(self.nights))
        self.assertIn("avg_total_sleep_min", w)
        self.assertIsInstance(w["nights_with_wakes"], list)

    def test_correlate_early_flag(self):
        der, raw = self.connect()
        c = report.correlate(der, raw)
        self.assertEqual(c["n"], 3)
        self.assertTrue(c["early"])
        self.assertIn("caffeine_late", c["factors"])
        f = c["factors"]["walk"]
        self.assertEqual(set(f), {"with", "without", "unknown", "wake_share_with", "wake_share_without"})


if __name__ == "__main__":
    unittest.main()
