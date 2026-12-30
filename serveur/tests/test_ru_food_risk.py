"""ru.food: риск трудного дня, признак позднего ужина, проверка в correlate (дизайн 10.12)."""
import os
import sqlite3
import sys
import unittest
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)
from ruenv import setUpModule, tearDownModule  # noqa: E402,F401

import derive_night  # noqa: E402
from ru import food, report  # noqa: E402
from ru.i18n import tz  # noqa: E402
from ru.schema import ensure_ru_schema  # noqa: E402


def msk(s):
    return int(datetime.strptime(s, "%Y-%m-%d %H:%M").replace(tzinfo=tz()).timestamp())


def db():
    der = sqlite3.connect(":memory:")
    derive_night.ensure_schema(der)
    ensure_ru_schema(der)
    return der


def add_night(der, night, total_h=7.0, recovery_h=None, start="2026-12-08 23:00"):
    der.execute("INSERT INTO sleep_scores (night, total, start_unix, stop_unix, recovery_index)"
                " VALUES (?, ?, ?, ?, ?)",
                (night, total_h, msk(start), msk(start) + int(total_h * 3600), recovery_h))
    der.commit()


class RiskScoreTest(unittest.TestCase):
    def test_sleep_deficit_mid(self):
        r = food.risk_score(330, 450, False, False, 0)
        self.assertEqual(r["level"], "mid")
        self.assertEqual(r["reasons"], ["недосып: аппетит обычно выше на 250–400 ккал"])

    def test_high_by_norm_stress_guests(self):
        r = food.risk_score(400, 470, True, True, 0)
        self.assertEqual(r["level"], "high")
        self.assertEqual(r["reasons"], ["недосып: аппетит обычно выше на 250–400 ккал",
                                        "стресс днём", "сегодня гости"])

    def test_low(self):
        self.assertEqual(food.risk_score(480, 470, False, False, 30),
                         {"level": "low", "reasons": []})

    def test_late_bedtime_alone_is_mid(self):
        r = food.risk_score(480, 470, False, False, 60)
        self.assertEqual(r["level"], "mid")
        self.assertEqual(r["reasons"], ["поздний отбой"])


class RiskTodayTest(unittest.TestCase):
    def test_today_uses_last_night_and_guests(self):
        der = db()
        now = msk("2026-12-10 10:00")
        food.set_plan(der, "2026-12-10", 78.5, 69, "2027-04-30", 3, now=now)
        add_night(der, "2026-12-10", total_h=5.5)
        der.execute("INSERT INTO food_marks (day, at_unix, kind, what, source)"
                    " VALUES ('2026-12-10', ?, 'guests', ?, 'app')",
                    (now, '{"at": "19:00", "plan": "2 кружки", "limit": 2}'))
        der.commit()
        raw = sqlite3.connect(":memory:")
        f = food.today(der, raw, now)
        self.assertEqual(f["risk"]["level"], "high")          # недосып + гости
        self.assertIn("сегодня гости", f["risk"]["reasons"])

    def test_no_night_is_low(self):
        der = db()
        now = msk("2026-12-10 10:00")
        food.set_plan(der, "2026-12-10", 78.5, 69, "2027-04-30", 3, now=now)
        f = food.today(der, sqlite3.connect(":memory:"), now)
        self.assertEqual(f["risk"], {"level": "low", "reasons": []})
        self.assertEqual(f["late_meal"], {"show": False, "sig": None})


class LateMealSigTest(unittest.TestCase):
    def fill_median(self, der):
        # 7 ночей с медианой 6,8 ч
        for i in range(1, 8):
            add_night(der, f"2026-12-0{i}", total_h=7.0, recovery_h=6.8)

    def test_sig_against_median(self):
        der = db()
        self.fill_median(der)
        add_night(der, "2026-12-08", total_h=5.2, recovery_h=5.2)      # 6,8 − 1,5 = 5,3
        self.assertIs(food.late_meal_sig(der, "2026-12-08"), True)
        add_night(der, "2026-12-09", total_h=6.0, recovery_h=6.0)
        self.assertIs(food.late_meal_sig(der, "2026-12-09"), False)

    def test_none_without_index_or_history(self):
        der = db()
        self.fill_median(der)
        add_night(der, "2026-12-08", total_h=5.0, recovery_h=None)
        self.assertIsNone(food.late_meal_sig(der, "2026-12-08"))
        der2 = db()
        add_night(der2, "2026-12-01", total_h=7.0, recovery_h=6.8)      # одна ночь — мало
        add_night(der2, "2026-12-02", total_h=5.0, recovery_h=5.0)
        self.assertIsNone(food.late_meal_sig(der2, "2026-12-02"))

    def test_show_flag_and_today_block(self):
        der = db()
        now = msk("2026-12-08 10:00")
        food.set_plan(der, "2026-12-08", 78.5, 69, "2027-04-30", 3, now=now)
        self.fill_median(der)
        add_night(der, "2026-12-08", total_h=5.2, recovery_h=5.2)
        f = food.today(der, sqlite3.connect(":memory:"), now)
        self.assertEqual(f["late_meal"], {"show": False, "sig": None})
        self.assertIs(food.set_late_meal_show(der, True), True)
        self.assertTrue(food.late_meal_show(der))
        f = food.today(der, sqlite3.connect(":memory:"), now)
        self.assertEqual(f["late_meal"], {"show": True, "sig": True})



class CorrelateLateMealTest(unittest.TestCase):
    def test_not_ready_with_three_nights(self):
        der, raw = db(), sqlite3.connect(":memory:")
        for i, total in enumerate((5.0, 6.0, 7.0)):
            add_night(der, f"2026-12-{8 + i:02d}", total_h=6.0, recovery_h=total)
        der.execute("INSERT INTO factors VALUES ('2026-12-07', 'late_meal', '1', 'app', 0)")
        der.execute("INSERT INTO factors VALUES ('2026-12-08', 'late_meal', '0', 'app', 0)")
        der.commit()
        lm = report.correlate(der, raw)["late_meal"]
        self.assertEqual(lm["nights"], 3)
        self.assertFalse(lm["ready"])

    def test_ready_after_fourteen_nights(self):
        der, raw = db(), sqlite3.connect(":memory:")
        marked = {"2026-12-02", "2026-12-04", "2026-12-06", "2026-12-08"}
        for i in range(14):
            night = f"2026-12-{i + 1:02d}"
            add_night(der, night, total_h=6.0,
                      recovery_h=5.0 if night in marked else 6.8,
                      start="2026-12-01 23:00")
            eve = "2026-11-30" if i == 0 else f"2026-12-{i:02d}"
            der.execute("INSERT INTO factors VALUES (?, 'late_meal', ?, 'app', 0)",
                        (eve, "1" if night in marked else "0"))
        der.commit()
        lm = report.correlate(der, raw)["late_meal"]
        self.assertEqual(lm["nights"], 14)
        self.assertEqual(lm["marked"], 4)
        self.assertTrue(lm["ready"])
        self.assertEqual(lm["diff_h"], 1.8)
        self.assertEqual(lm["match"], 1.0)


if __name__ == "__main__":
    unittest.main()
