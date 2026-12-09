"""Тесты ru.stress_calib: квантильная шкала стресса по истории Oura."""
import os
import random
import sqlite3
import sys
import unittest
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from ru import stress_calib as sc  # noqa: E402
from zoneinfo import ZoneInfo  # noqa: E402
MSK = ZoneInfo("Europe/Moscow")
from ru.schema import ensure_ru_schema  # noqa: E402
from ruenv import setUpModule, tearDownModule  # noqa: F401,E402


def _der():
    con = sqlite3.connect(":memory:")
    ensure_ru_schema(con)
    return con


def _fill(con, days=6, seed=1):
    """Дневные окна 08:00–16:55 МСК: пульс 70 + d, шкала Oura = 5·d."""
    rnd = random.Random(seed)
    for k in range(days):
        t0 = int(datetime(2026, 3, 2 + k, 8, 0, tzinfo=MSK).timestamp())
        for w in range(108):
            t = t0 + w * 300
            d = rnd.uniform(-15, 15)
            for m in range(5):
                con.execute("INSERT INTO hist_hr VALUES (?,?,?)", (t + m * 60, 70 + d, "awake"))
            s = 5 * d
            con.execute("INSERT INTO hist_stress VALUES (?,?,?)",
                        (t, s if s > 0 else None, -s if s < 0 else None))


class ScoreZone(unittest.TestCase):
    def test_score_knots(self):
        self.assertAlmostEqual(sc.score(-1.5, sc.DEFAULT_KNOTS), -2)
        self.assertAlmostEqual(sc.score(-1.1, sc.DEFAULT_KNOTS), 0.5, places=6)
        self.assertEqual(sc.score(-50, sc.DEFAULT_KNOTS), -100)
        self.assertEqual(sc.score(99, sc.DEFAULT_KNOTS), 100)

    def test_default_knots(self):
        self.assertEqual(len(sc.DEFAULT_KNOTS), 21)
        xs = [x for x, _ in sc.DEFAULT_KNOTS]
        self.assertEqual(xs, sorted(xs))

    def test_zone(self):
        self.assertEqual(sc.zone(55), 3)
        self.assertEqual(sc.zone(54.9), 2)
        self.assertEqual(sc.zone(0), 2)
        self.assertEqual(sc.zone(-0.1), 1)
        self.assertEqual(sc.zone(-59.9), 1)
        self.assertEqual(sc.zone(-60), 0)


class Fit(unittest.TestCase):
    def test_fit_linear(self):
        rnd = random.Random(3)
        ps = []
        for i in range(1000):
            d = rnd.uniform(-15, 15)
            ps.append((i * 300, d, 5 * d))
        r = sc.fit(ps)
        self.assertGreaterEqual(r["test_zone"], 0.9)
        self.assertGreaterEqual(r["test_near"], r["test_zone"])
        self.assertEqual(r["n"], 1000)
        xs = [x for x, _ in r["knots"]]
        self.assertTrue(all(a < b for a, b in zip(xs, xs[1:])))

    def test_pairs_day_median(self):
        con = _der()
        _fill(con, days=2)
        ps = sc.pairs(con)
        self.assertEqual(len(ps), 216)
        # dhr — отклонение от медианы дня: медиана dhr за день ≈ 0, signed = 5·(dhr + медиана d)
        day1 = [p[1] for p in ps[:108]]
        self.assertAlmostEqual(sorted(day1)[54] + sorted(day1)[53], 0, delta=1e-6)

    def test_pairs_skip_night(self):
        con = _der()
        t = int(datetime(2026, 3, 2, 3, 0, tzinfo=MSK).timestamp())   # 03:00 МСК — сон
        con.execute("INSERT INTO hist_hr VALUES (?,?,?)", (t, 55, "rest"))
        con.execute("INSERT INTO hist_stress VALUES (?,?,?)", (t, None, 80))
        self.assertEqual(sc.pairs(con), [])


class Store(unittest.TestCase):
    def test_load_default(self):
        self.assertEqual(sc.load_knots(_der()), sc.DEFAULT_KNOTS)
        self.assertEqual(sc.load_knots(sqlite3.connect(":memory:")), sc.DEFAULT_KNOTS)

    def test_calibrate_roundtrip(self):
        con = _der()
        _fill(con, days=6)
        r = sc.calibrate(con)
        self.assertGreaterEqual(r["n"], 500)
        k = sc.load_knots(con)
        self.assertEqual(k, [tuple(p) for p in r["knots"]])
        self.assertNotEqual(k, sc.DEFAULT_KNOTS)
        sc.calibrate(con)                                   # повтор — без дублей
        self.assertEqual(len(sc.load_knots(con)), len(k))

    def test_calibrate_too_few(self):
        con = _der()
        _fill(con, days=1)
        with self.assertRaises(ValueError):
            sc.calibrate(con)


if __name__ == "__main__":
    unittest.main()
