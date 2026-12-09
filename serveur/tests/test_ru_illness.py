"""Тесты ru.illness: сигнал «похоже на начало простуды»."""
import os
import sqlite3
import sys
import unittest
from datetime import date, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import derive_night  # noqa: E402
from ru import illness  # noqa: E402
from ru.schema import ensure_ru_schema  # noqa: E402
from ruenv import setUpModule, tearDownModule  # noqa: F401,E402


def db():
    con = sqlite3.connect(":memory:")
    derive_night.ensure_schema(con)
    ensure_ru_schema(con)
    return con


def d(i):
    return (date(2026, 4, 1) + timedelta(days=i)).isoformat()


def add_hist(con, night, temp=0.0, hr=60.0, hrv=40.0):
    con.execute("INSERT INTO hist_night (night, start_unix, end_unix, total_min, hr_min, hrv_avg, temp_dev) "
                "VALUES (?,?,?,?,?,?,?)", (night, 1775000000, 1775028800, 420, hr, hrv, temp))


def add_ring(con, night, temp=None, hr=60.0, hrv=40.0):
    con.execute("INSERT INTO sleep_scores (night, start_unix, total, hr_min, hrv_rmssd, temp_dev) VALUES (?,?,?,?,?,?)",
                (night, 1775000000, 7.0, hr, hrv, temp))


def base(con, n=10):
    """n спокойных ночей истории: пульс 60, HRV 40, температура 0."""
    for i in range(n):
        add_hist(con, d(i))


class FlagsTest(unittest.TestCase):
    @staticmethod
    def flags(temp, hr, hrv):
        con = db()
        base(con)
        add_hist(con, d(10), temp=temp, hr=hr, hrv=hrv)
        return illness.night_flags(con, d(10))

    def test_thresholds(self):
        f = self.flags(0.4, 64, 40)                          # ровно пороги: +0,4 и +4
        self.assertEqual((f["temp_dev"], f["d_hr"], f["sign"], f["strong"], f["source"]),
                         (0.4, 4.0, True, False, "oura_export"))
        self.assertFalse(self.flags(0.39, 70, 20)["sign"])  # температура ниже порога
        self.assertFalse(self.flags(0.5, 63.9, 34.1)["sign"])  # нет второго признака
        f = self.flags(0.5, 60, 34)                          # HRV −15 %
        self.assertTrue(f["sign"])
        self.assertEqual(f["d_hrv_pct"], -15)

    def test_norm_uses_30_nights(self):
        con = db()
        for i in range(40):
            add_hist(con, d(i), hr=50 if i < 20 else 60)   # по 60 ночам медиана 55, по 30 — 60
        add_hist(con, d(40), temp=0.5, hr=64)
        self.assertEqual(illness.night_flags(con, d(40))["d_hr"], 4.0)

    def test_no_temp_no_flags(self):
        con = db()
        base(con)
        add_ring(con, d(10), temp=None, hr=70, hrv=20)     # кольцо в калибровке температуры
        self.assertIsNone(illness.night_flags(con, d(10)))
        self.assertIsNone(illness.night_flags(con, d(20)))  # ночи нет

    def test_ring_over_history(self):
        con = db()
        base(con)
        add_hist(con, d(10), temp=0.0, hr=60)
        add_ring(con, d(10), temp=0.6, hr=66, hrv=40)
        f = illness.night_flags(con, d(10))
        self.assertEqual((f["source"], f["temp_dev"]), ("ring", 0.6))
        self.assertTrue(f["sign"])


class CheckTest(unittest.TestCase):
    def test_two_nights_in_a_row(self):
        con = db()
        base(con)
        add_hist(con, d(10), temp=0.5, hr=65)
        self.assertFalse(illness.check(con, d(10))["alert"])          # одна ночь — ещё нет
        add_hist(con, d(11), temp=0.6, hr=65, hrv=32)
        c = illness.check(con, d(11))
        self.assertTrue(c["alert"])
        self.assertEqual(c["reason"], "2 ночи")
        self.assertEqual(c["text"], "похоже на начало простуды: температура +0,6 °C, пульс покоя +5, HRV −20 % — "
                                    "снизьте нагрузку, ложитесь раньше, понаблюдайте")

    def test_gap_breaks_series(self):
        con = db()
        base(con)
        add_hist(con, d(10), temp=0.5, hr=65)
        add_hist(con, d(12), temp=0.5, hr=65)                         # 11-й ночи нет
        self.assertFalse(illness.check(con, d(12))["alert"])

    def test_previous_night_needs_full_sign(self):
        con = db()
        base(con)
        add_hist(con, d(10), temp=0.8, hr=60, hrv=40)                 # только температура
        add_hist(con, d(11), temp=0.6, hr=66)
        self.assertFalse(illness.check(con, d(11))["alert"])

    def test_strong_temp_at_once(self):
        con = db()
        base(con)
        add_hist(con, d(10), temp=1.0, hr=60, hrv=40)
        c = illness.check(con, d(10))
        self.assertTrue(c["alert"])
        self.assertEqual(c["reason"], "температура ≥ +1,0")
        self.assertEqual(c["text"], "похоже на начало простуды: температура +1,0 °C — "
                                    "снизьте нагрузку, ложитесь раньше, понаблюдайте")

    def test_no_data(self):
        con = db()
        self.assertEqual(illness.check(con, d(10)), {"alert": False})


class PlanTest(unittest.TestCase):
    def test_adjust_plan(self):
        from ru.scores import make_plan
        ill = {"alert": True}
        p = illness.adjust_plan(make_plan(90, 0), ill)
        self.assertEqual(p["steps"], ["отдельного перерыва не нужно — только по сигналам",
                                      "интенсивную тренировку не планировать"])
        self.assertEqual(p["reason"], "готовность 90, недосыпа нет, признаки болезни")
        p = illness.adjust_plan(make_plan(60, 0), ill)
        self.assertEqual(p["steps"].count("интенсивную тренировку не планировать"), 1)
        p = illness.adjust_plan(make_plan(None, None), ill)
        self.assertEqual(p["steps"], ["интенсивную тренировку не планировать"])
        self.assertEqual(p["reason"], "признаки болезни")
        self.assertEqual(illness.adjust_plan(make_plan(90, 0), {"alert": False}), make_plan(90, 0))
        self.assertIsNone(illness.adjust_plan(None, ill))


class BacktestTest(unittest.TestCase):
    def test_backtest_lists_alerts(self):
        con = db()
        base(con)
        add_hist(con, d(10), temp=0.97, hr=70, hrv=20)
        add_hist(con, d(11), temp=1.4, hr=70, hrv=20)
        add_hist(con, d(12), temp=0.1)
        add_ring(con, d(13), temp=None)
        self.assertEqual([(a["night"], a["reason"]) for a in illness.backtest(con)],
                         [(d(11), "2 ночи")])


if __name__ == "__main__":
    unittest.main()
