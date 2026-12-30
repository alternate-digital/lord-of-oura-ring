"""ru.food: жир и сухая масса в body, 30 дней для HC, composition_state (0.13.0, Task 1)."""
import os
import sqlite3
import sys
import unittest
from datetime import datetime, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)
from ruenv import setUpModule, tearDownModule  # noqa: E402,F401

from ru import food  # noqa: E402
from ru.i18n import tz  # noqa: E402
from ru.schema import ensure_ru_schema  # noqa: E402

WARNING_RU = "сухая масса уходит быстрее жира — добавьте белок и силовые 2 раза в неделю"


def msk(s):
    return int(datetime.strptime(s, "%Y-%m-%d %H:%M").replace(tzinfo=tz()).timestamp())


def der_db(with_plan=True):
    der = sqlite3.connect(":memory:")
    ensure_ru_schema(der)
    if with_plan:
        food.set_plan(der, "2026-12-10", 78.5, 69, "2027-04-30", 3, now=msk("2026-12-10 09:00"))
    return der


def day_minus(day, n):
    return (datetime.strptime(day, "%Y-%m-%d").date() - timedelta(days=n)).isoformat()


def put_series(der, kind, days, values, source="hc", now=None):
    now = now or msk("2026-12-17 08:00")
    for d, v in zip(days, values):
        food.put_body(der, d, kind, v, source, now)


class BoundsTest(unittest.TestCase):
    def test_bounds(self):
        der = der_db()
        now = msk("2026-12-10 08:00")
        with self.assertRaises(ValueError):
            food.put_body(der, "2026-12-10", "fat_pct", 2.9, "hc", now)
        with self.assertRaises(ValueError):
            food.put_body(der, "2026-12-10", "lean_kg", 151, "hc", now)
        self.assertTrue(food.put_body(der, "2026-12-10", "fat_pct", 24.2, "hc", now))
        self.assertTrue(food.put_body(der, "2026-12-10", "lean_kg", 58.8, "hc", now))

    def test_hc_keeps_manual(self):
        der = der_db()
        now = msk("2026-12-10 10:00")
        self.assertTrue(food.put_body(der, "2026-12-10", "fat_pct", 23.1, "app", now))
        self.assertFalse(food.put_body(der, "2026-12-10", "fat_pct", 24.9, "hc", now))
        row = der.execute("SELECT value, source FROM body WHERE day = ? AND kind = 'fat_pct'",
                          ("2026-12-10",)).fetchone()
        self.assertEqual(row, (23.1, "app"))


class PostBodyDepthTest(unittest.TestCase):
    def test_hc_history_30_days(self):
        der = der_db()
        now = msk("2026-12-11 09:00")
        self.assertEqual(food.HC_DAYS, 30)
        day = day_minus("2026-12-11", 29)
        r = food.post_body(der, {"day": day, "kind": "fat_pct", "value": 24.2, "source": "hc"}, now)
        self.assertTrue(r["stored"])
        r = food.post_body(der, {"day": day, "kind": "lean_kg", "value": 58.8, "source": "hc"}, now)
        self.assertTrue(r["stored"])
        with self.assertRaises(ValueError):
            food.post_body(der, {"day": day_minus("2026-12-11", 31), "kind": "weight",
                                 "value": 78, "source": "hc"}, now)
        with self.assertRaises(ValueError):
            food.post_body(der, {"day": day_minus("2026-12-11", 3), "kind": "weight",
                                 "value": 78, "source": "app"}, now)
        # телефонный вес за 2 дня назад по-прежнему принят
        self.assertTrue(food.post_body(der, {"day": day_minus("2026-12-11", 2), "kind": "weight",
                                             "value": 78, "source": "app"}, now)["stored"])


class CompositionTest(unittest.TestCase):
    def test_state_none_without_composition(self):
        der = der_db()
        days = [day_minus("2026-12-17", n) for n in range(0, 5)]
        put_series(der, "weight", days, [78.0, 78.2, 78.1, 78.3, 78.2])
        self.assertIsNone(food.composition_state(der, "2026-12-17"))

    def test_state_sparse(self):
        der = der_db()
        days = [day_minus("2026-12-17", n) for n in (0, 3)]
        put_series(der, "fat_pct", days, [24.2, 24.4])
        put_series(der, "lean_kg", days, [58.8, 59.0])
        st = food.composition_state(der, "2026-12-17")
        self.assertTrue(st["sparse"])
        self.assertEqual(st["fat_pct"]["n"], 2)
        self.assertEqual(st["lean_kg"]["n"], 2)
        self.assertIsNone(st["fat_pct"]["delta"])
        self.assertIsNone(st["lean_kg"]["delta"])
        self.assertFalse(st["muscle_warning"])
        self.assertIsNone(st["warning_text"])

    def test_state_delta(self):
        der = der_db()
        cur = [day_minus("2026-12-17", n) for n in (0, 2, 4, 6)]
        prev = [day_minus("2026-12-17", n) for n in (7, 9, 11, 13)]
        fat_cur, fat_prev = [24.2, 24.3, 24.2, 24.4], [23.8, 23.9, 23.8, 23.9]
        lean_cur, lean_prev = [58.8, 58.9, 58.8, 58.7], [58.2, 58.3, 58.2, 58.3]
        put_series(der, "fat_pct", cur, fat_cur)
        put_series(der, "fat_pct", prev, fat_prev)
        put_series(der, "lean_kg", cur, lean_cur)
        put_series(der, "lean_kg", prev, lean_prev)
        st = food.composition_state(der, "2026-12-17")
        self.assertFalse(st["sparse"])
        f = st["fat_pct"]
        self.assertEqual(f["n"], 4)
        self.assertEqual(f["prev_n"], 4)
        self.assertEqual(f["avg"], round(sum(fat_cur) / 4, 1))
        self.assertEqual(f["prev_avg"], round(sum(fat_prev) / 4, 1))
        self.assertEqual(f["delta"], round(f["avg"] - f["prev_avg"], 1))
        ln = st["lean_kg"]
        self.assertEqual(ln["avg"], round(sum(lean_cur) / 4, 1))
        self.assertEqual(ln["delta"], round(ln["avg"] - ln["prev_avg"], 1))
        # только вес и жир — дни без пары в fat_kg не считаются
        self.assertEqual(st["fat_kg"]["n"], 0)
        self.assertIsNone(st["fat_kg"]["avg"])
        self.assertIsNone(st["fat_kg"]["delta"])
        self.assertFalse(st["muscle_warning"])

    def test_muscle_warning(self):
        der = der_db()
        cur = [day_minus("2026-12-17", n) for n in (0, 2, 4, 6)]
        prev = [day_minus("2026-12-17", n) for n in (7, 9, 11, 13)]
        put_series(der, "weight", cur, [79.0] * 4)
        put_series(der, "weight", prev, [80.0] * 4)
        put_series(der, "fat_pct", cur, [30.0] * 4)
        put_series(der, "fat_pct", prev, [30.0] * 4)
        put_series(der, "lean_kg", cur, [69.4] * 4)
        put_series(der, "lean_kg", prev, [70.0] * 4)
        st = food.composition_state(der, "2026-12-17")
        self.assertEqual(st["fat_kg"]["avg"], 23.7)
        self.assertEqual(st["fat_kg"]["delta"], -0.3)
        self.assertEqual(st["lean_kg"]["delta"], -0.6)
        self.assertTrue(st["muscle_warning"])
        self.assertEqual(st["warning_text"], WARNING_RU)

    def test_no_warning_on_noise(self):
        der = der_db()
        cur = [day_minus("2026-12-17", n) for n in (0, 2, 4, 6)]
        prev = [day_minus("2026-12-17", n) for n in (7, 9, 11, 13)]
        # Δlean −0,2 — меньше порога
        put_series(der, "weight", cur, [79.0] * 4)
        put_series(der, "weight", prev, [80.0] * 4)
        put_series(der, "fat_pct", cur, [30.0] * 4)
        put_series(der, "fat_pct", prev, [30.0] * 4)
        put_series(der, "lean_kg", cur, [69.8] * 4)
        put_series(der, "lean_kg", prev, [70.0] * 4)
        st = food.composition_state(der, "2026-12-17")
        self.assertEqual(st["lean_kg"]["delta"], -0.2)
        self.assertFalse(st["muscle_warning"])
        self.assertIsNone(st["warning_text"])
        # жир уходит быстрее мышц: Δlean −0,5 > Δfat_kg −1,0
        put_series(der, "weight", cur, [76.7] * 4)
        put_series(der, "fat_pct", cur, [30.0] * 4)
        put_series(der, "lean_kg", cur, [69.5] * 4)
        st = food.composition_state(der, "2026-12-17")
        self.assertEqual(st["fat_kg"]["delta"], -1.0)
        self.assertEqual(st["lean_kg"]["delta"], -0.5)
        self.assertFalse(st["muscle_warning"])


class TodayBodyTest(unittest.TestCase):
    """Блок body в food.today: состав тела за сегодня (Task 2)."""

    DAY = "2026-12-17"

    def test_today_body_with_measurements(self):
        der = der_db()
        now = msk("2026-12-17 08:00")
        cur = [day_minus(self.DAY, n) for n in (0, 2, 4)]
        put_series(der, "fat_pct", cur, [24.2, 24.4, 24.3], now=now)
        put_series(der, "lean_kg", cur, [58.8, 58.9, 58.8], now=now)
        f = food.today(der, sqlite3.connect(":memory:"), now)
        self.assertEqual(f["body"], food.composition_state(der, self.DAY))
        self.assertEqual(f["body"]["fat_pct"]["avg"], 24.3)
        self.assertIn("muscle_warning", f["body"])

    def test_today_body_null_without_composition(self):
        der = der_db()
        now = msk("2026-12-17 08:00")
        food.put_body(der, self.DAY, "weight", 78.0, "app", now)
        self.assertIsNone(food.today(der, sqlite3.connect(":memory:"), now)["body"])


class ReportBodyTest(unittest.TestCase):
    """Блок body в ru.report food и в строке питания утра (Task 2)."""

    DAY = "2026-12-17"

    def setUp(self):
        from ru import report

        self.report = report
        self.der = der_db()
        self.raw = sqlite3.connect(":memory:")
        self.addCleanup(self.raw.close)
        now = msk("2026-12-17 08:00")
        cur = [day_minus(self.DAY, n) for n in (0, 2, 4)]
        put_series(self.der, "fat_pct", cur, [24.2, 24.4, 24.3], now=now)
        put_series(self.der, "lean_kg", cur, [58.8, 58.9, 58.8], now=now)

    def test_food_report_body(self):
        r = self.report.food_report(self.der, self.raw, self.DAY)
        self.assertEqual(r["body"], food.composition_state(self.der, self.DAY))
        self.assertEqual(r["body"]["fat_pct"]["avg"], 24.3)

    def test_food_line_body(self):
        f = self.report._food_line(self.der, self.raw, self.DAY)
        self.assertEqual(f["body"], food.composition_state(self.der, self.DAY))
        self.assertEqual(f["body"]["lean_kg"]["avg"], 58.8)

    def test_report_body_null_without_composition(self):
        der = der_db()
        r = self.report.food_report(der, self.raw, self.DAY)
        self.assertIsNone(r["body"])
        self.assertIsNone(self.report._food_line(der, self.raw, self.DAY)["body"])


if __name__ == "__main__":
    unittest.main()
