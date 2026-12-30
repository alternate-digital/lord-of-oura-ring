"""ru.activity: баллы, пульсовая добавка, отрезки, статус недели (дизайн 09.12)."""
import os
import sqlite3
import sys
import unittest
from datetime import datetime
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)
from ruenv import setUpModule, tearDownModule  # noqa: E402,F401

from ru import activity as act  # noqa: E402
from ru.schema import ensure_ru_schema  # noqa: E402


def unix(s):
    return int(datetime.strptime(s, "%Y-%m-%d %H:%M").timestamp())


def der_db():
    der = sqlite3.connect(":memory:")
    der.execute("CREATE TABLE activity_daily (day TEXT PRIMARY KEY, worn_min INTEGER, low_min INTEGER,"
                " medium_min INTEGER, high_min INTEGER)")
    der.execute("CREATE TABLE sleep_scores (night TEXT, start_unix INTEGER, stop_unix INTEGER)")
    ensure_ru_schema(der)
    return der


class WeekStatusTest(unittest.TestCase):
    def test_done(self):
        self.assertEqual(act.week_status(600, 600, .5, 0, 0, [(0, 600), (0, 600)])[0], "idle2")
        self.assertEqual(act.week_status(600, 600, .5, 0, 0, [(50, 600), (0, 600)]), ("done", 0.0))

    def test_on_track(self):
        self.assertEqual(act.week_status(300, 600, .5, 20, 0, [(20, 600), (30, 600)]), ("on_track", 0.0))

    def test_on_plan_but_no_motion_is_behind_gap0(self):
        self.assertEqual(act.week_status(300, 600, .5, 0, 0, [(0, 600), (30, 600)]), ("behind", 0.0))

    def test_behind_gap(self):
        st, gap = act.week_status(100, 600, .5, 5, 0, [(0, 600), (30, 600)])
        self.assertEqual(st, "behind")
        self.assertAlmostEqual(gap, 200 / 600, places=3)

    def test_idle2(self):
        self.assertEqual(act.week_status(100, 600, .5, 5, 0, [(5, 600), (0, 500)])[0], "idle2")

    def test_idle2_needs_wear(self):
        self.assertNotEqual(act.week_status(100, 600, .5, 5, 0, [(5, 600), (0, 300)])[0], "idle2")
        self.assertNotEqual(act.week_status(100, 600, .5, 5, 0, [(5, None), (0, 600)])[0], "idle2")

    def test_gap_clamped(self):
        self.assertEqual(act.week_status(0, 600, 1.5, 0, 20, [(20, 600), (0, 600)]), ("behind", 1.0))


class PureTest(unittest.TestCase):
    def test_hr_bonus_counts_low_met_high_hr(self):
        t = unix("2026-12-08 12:00")
        mets = {t: 2.0, t + 60: 2.0, t + 120: 2.0, t + 180: 4.0, t + 240: 1.2}
        hr = {t: 120, t + 60: 140, t + 120: 100, t + 180: 150, t + 240: 150}
        # возраст 40 → HRmax 180: 64 % = 115,2; 77 % = 138,6
        self.assertEqual(act.hr_bonus(mets, hr, 40, []), 3)
        self.assertEqual(act.hr_bonus(mets, hr, 40, [(t + 50, t + 70)]), 1)   # минута во сне/отдыхе
        self.assertIsNone(act.hr_bonus(mets, hr, None, []))

    def test_find_segments_rule(self):
        t = unix("2026-12-08 10:00")
        mets = {t + 60 * i: 4.5 for i in range(20)}                # 20 мин
        mets.update({t + 3600 + 60 * i: 4.5 for i in range(10)})   # 10 мин отдельно
        segs = act.find_segments(mets)
        self.assertEqual([(s["start"], s["min"]) for s in segs], [(t, 20), (t + 3600, 10)])
        self.assertEqual(segs[0]["points"], 20)

    def test_find_segments_vigorous_points(self):
        t = unix("2026-12-08 10:00")
        mets = {t + 60 * i: 7.0 for i in range(16)}
        self.assertEqual(act.find_segments(mets)[0]["points"], 32)

    def test_week_bounds_monday_0300_is_previous_week(self):
        start, days, share = act.week_bounds(unix("2026-12-14 03:00"))   # пн 03:00 — ещё воскресенье
        self.assertEqual(start, "2026-12-07")
        self.assertEqual(days[-1], "2026-12-13")
        self.assertAlmostEqual(share, 1.0 - 1 / (7 * 24), places=3)
        start, _, share = act.week_bounds(unix("2026-12-14 04:00"))
        self.assertEqual((start, share), ("2026-12-14", 0.0))


class DbTest(unittest.TestCase):
    def setUp(self):
        self.der = der_db()
        self.raw = sqlite3.connect(":memory:")

    def test_points_base(self):
        self.der.execute("INSERT INTO activity_daily VALUES ('2026-12-08', 900, 100, 40, 10)")
        with mock.patch.object(act, "_minutes", return_value=({}, {})):
            p = act.day_points(self.der, self.raw, "2026-12-08", None)
        self.assertEqual(p, {"base": 60, "hr_bonus": None, "points": 60, "worn_min": 900})

    def test_points_no_data(self):
        with mock.patch.object(act, "_minutes", return_value=({}, {})):
            p = act.day_points(self.der, self.raw, "2026-12-08", 40)
        self.assertEqual(p, {"base": 0, "hr_bonus": 0, "points": 0, "worn_min": None})

    def test_points_exclude_sleep(self):
        t = unix("2026-12-08 12:00")
        self.der.execute("INSERT INTO activity_daily VALUES ('2026-12-08', 900, 100, 0, 0)")
        self.der.execute("INSERT INTO sleep_scores VALUES ('2026-12-09', ?, ?)", (t - 600, t + 30))
        with mock.patch.object(act, "_minutes", return_value=({t: 2.0, t + 60: 2.0}, {t: 150, t + 60: 150})):
            p = act.day_points(self.der, self.raw, "2026-12-08", 40)
        self.assertEqual(p["hr_bonus"], 2)
        self.assertEqual(p["points"], 2)

    def test_segments_min_15_and_label(self):
        t = unix("2026-12-08 10:00")
        mets = {t + 60 * i: 4.5 for i in range(20)}
        mets.update({t + 3600 + 60 * i: 4.5 for i in range(10)})
        hr = {t + 60 * i: 100 + i for i in range(20)}
        self.der.execute("INSERT INTO activity_labels VALUES ('2026-12-08', ?, ?, 'house', 'app', 0)",
                         (t + 120, t + 1140))
        with mock.patch.object(act, "_minutes", return_value=(mets, hr)):
            segs = act.segments(self.der, self.raw, "2026-12-08")
        self.assertEqual(len(segs), 1)
        s = segs[0]
        self.assertEqual((s["start"], s["min"], s["label"], s["hr_max"]), (t, 20, "house", 119))

    def test_settings_default(self):
        self.assertEqual(act.settings(self.der), {"week_goal": 600, "age": None, "tg_notify": True})

    def test_week_on_db(self):
        now = unix("2026-12-10 12:00")        # чт: f = (3 сут + 8 ч)/7 сут
        for d, med in (("2026-12-07", 100), ("2026-12-08", 50), ("2026-12-09", 0), ("2026-12-10", 20)):
            self.der.execute("INSERT INTO activity_daily VALUES (?, 900, 0, ?, 0)", (d, med))
        with mock.patch.object(act, "_minutes", return_value=({}, {})):
            w = act.week(self.der, self.raw, now)
        self.assertEqual(w["start"], "2026-12-07")
        self.assertEqual(w["days"], [100, 50, 0, 20, None, None, None])
        self.assertEqual((w["points"], w["goal"]), (170, 600))
        self.assertEqual(w["status"], "behind")
        self.assertAlmostEqual(w["share"], (3 * 24 + 8) / (7 * 24), places=3)


if __name__ == "__main__":
    unittest.main()


class AxisCacheTest(unittest.TestCase):
    def test_axis_built_once_per_raw_state(self):
        raw = sqlite3.connect(":memory:")
        raw.execute("CREATE TABLE events (id INTEGER PRIMARY KEY, tag INT, ring_timestamp INT,"
                    " captured_unix INT, decoded_json TEXT)")
        act._axis_cache.clear()
        with mock.patch.object(act.oura_core, "TimeAxis") as ta, \
             mock.patch.object(act.oura_core, "activity_minutes", return_value={}), \
             mock.patch.object(act.oura_core, "day_hr_minutes", return_value={}):
            act._minutes(raw, "2026-12-08")
            act._minutes(raw, "2026-12-09")
            self.assertEqual(ta.call_count, 1)
            raw.execute("INSERT INTO events (tag) VALUES (1)")
            act._minutes(raw, "2026-12-09")
            self.assertEqual(ta.call_count, 2)

    def test_minutes_empty_raw(self):
        act._axis_cache.clear()
        self.assertEqual(act._minutes(sqlite3.connect(":memory:"), "2026-12-08"), ({}, {}))


class SegmentHrIntTest(unittest.TestCase):
    def test_segment_hr_values_are_int(self):
        der = der_db()
        t = unix("2026-12-08 10:00")
        mets = {t + 60 * i: 4.5 for i in range(20)}
        hr = {t + 60 * i: 96.5 for i in range(20)}
        with mock.patch.object(act, "_minutes", return_value=(mets, hr)):
            s = act.segments(der, sqlite3.connect(":memory:"), "2026-12-08")[0]
        self.assertIsInstance(s["hr_max"], int)
        self.assertIsInstance(s["hr"], int)
