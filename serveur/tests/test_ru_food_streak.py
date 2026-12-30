"""ru.food: серия по вечернему дневнику с заморозками (дизайн 10.12)."""
import os
import sqlite3
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)
from ruenv import setUpModule, tearDownModule  # noqa: E402,F401

from ru import food  # noqa: E402
from ru.factors import validate  # noqa: E402
from ru.schema import ensure_ru_schema  # noqa: E402


def days(a: str, b: str) -> set:
    """Все даты от a до b включительно."""
    from datetime import date, timedelta
    d, end, out = date.fromisoformat(a), date.fromisoformat(b), set()
    while d <= end:
        out.add(d.isoformat())
        d += timedelta(days=1)
    return out


class StreakCalcTest(unittest.TestCase):
    def test_streak_basic(self):
        st = food.streak_calc(days("2026-12-01", "2026-12-05"), "2026-12-05")
        self.assertEqual(st["current"], 5)
        self.assertIs(st["today_done"], True)
        self.assertEqual(st["frozen"], [])
        self.assertEqual(st["freezes_left"], 2)

        st = food.streak_calc(days("2026-12-01", "2026-12-05"), "2026-12-06")
        self.assertEqual(st["current"], 5)
        self.assertIs(st["today_done"], False)

    def test_streak_freeze(self):
        # дня 4.12 нет — его закрывает заморозка, серия не рвётся
        st = food.streak_calc(days("2026-12-01", "2026-12-03") | days("2026-12-05", "2026-12-06"),
                              "2026-12-06")
        self.assertEqual(st["current"], 6)
        self.assertEqual(st["frozen"], ["2026-12-04"])
        self.assertEqual(st["freezes_left"], 1)
        self.assertEqual(st["best"], 6)

    def test_streak_reset_after_two_freezes(self):
        # пропуски 4, 5 и 6.12: две заморозки, третий пропуск обнуляет серию
        st = food.streak_calc(days("2026-12-01", "2026-12-03") | days("2026-12-07", "2026-12-08"),
                              "2026-12-08")
        self.assertEqual(st["frozen"], ["2026-12-04", "2026-12-05"])
        self.assertEqual(st["current"], 2)
        self.assertEqual(st["best"], 5)            # 1–3.12 + две заморозки
        self.assertEqual(st["freezes_left"], 0)
        self.assertIs(st["today_done"], True)

    def test_streak_month_boundary(self):
        # обе заморозки ноября потрачены, пропуск 30.11 обнуляет; 1–2.12 без done — не серия
        st = food.streak_calc(days("2026-11-01", "2026-11-03") | days("2026-11-25", "2026-11-29"),
                              "2026-12-03")
        self.assertEqual(st["frozen"], ["2026-11-04", "2026-11-05"])
        self.assertEqual(st["current"], 0)
        self.assertEqual(st["best"], 5)
        self.assertEqual(st["freezes_left"], 2)    # декабрь ещё не тратил

    def test_streak_december_freeze_closes_gap(self):
        # заморозки ноября исчерпаны, пропуск 1.12 закрывается декабрьской
        st = food.streak_calc(days("2026-11-01", "2026-11-02") | days("2026-11-29", "2026-11-30")
                              | days("2026-12-02", "2026-12-03"), "2026-12-03")
        self.assertEqual(st["frozen"], ["2026-11-03", "2026-11-04", "2026-12-01"])
        self.assertEqual(st["current"], 5)         # 29.11, 30.11, 1.12 (заморозка), 2.12, 3.12
        self.assertEqual(st["freezes_left"], 1)

    def test_streak_empty(self):
        self.assertEqual(food.streak_calc(set(), "2026-12-10"),
                         {"current": 0, "best": 0, "freezes_left": 2, "today_done": False,
                          "frozen": []})


class StreakTableTest(unittest.TestCase):
    def setUp(self):
        self.der = sqlite3.connect(":memory:")
        ensure_ru_schema(self.der)

    def test_streak_done_idempotent_and_streak(self):
        for d in ("2026-12-08", "2026-12-09"):
            food.streak_done(self.der, d)
        food.streak_done(self.der, "2026-12-09")           # повтор — без ошибки
        self.der.commit()
        st = food.streak(self.der, "2026-12-09")
        self.assertEqual(st["current"], 2)
        self.assertIs(st["today_done"], True)
        self.assertEqual(self.der.execute("SELECT COUNT(*) FROM streak").fetchone()[0], 2)


class FactorTriggerTest(unittest.TestCase):
    def test_factor_trigger_len(self):
        day = "2026-12-10"
        with self.assertRaises(ValueError):
            validate(day, {"trigger": "x" * 101})
        with self.assertRaises(ValueError):
            validate(day, {"trigger": ""})
        validate(day, {"trigger": "голод, усталость"})
        validate(day, {"rules": "1"})
        with self.assertRaises(ValueError):
            validate(day, {"rules": "2"})


if __name__ == "__main__":
    unittest.main()
