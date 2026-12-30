"""ru.food: подсказки про еду, серия и вечерний разбор в ленте (дизайн 10.12)."""
import os
import sqlite3
import sys
import unittest
from datetime import date, datetime, timedelta
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)
from ruenv import setUpModule, tearDownModule  # noqa: E402,F401

import derive_night  # noqa: E402
from ru import food, notify  # noqa: E402
from ru.i18n import tz  # noqa: E402
from ru.schema import ensure_ru_schema  # noqa: E402


def msk(s):
    return int(datetime.strptime(s, "%Y-%m-%d %H:%M").replace(tzinfo=tz()).timestamp())


def raw():
    return sqlite3.connect(":memory:")


def der_db(with_plan=True):
    con = sqlite3.connect(":memory:")
    derive_night.ensure_schema(con)
    ensure_ru_schema(con)
    if with_plan:
        food.set_plan(con, "2026-12-10", 78.5, 69, "2027-04-30", 3, now=msk("2026-12-10 08:00"))
        food.add_rule(con, "", "три приёма пищи")
        food.add_rule(con, "если гости, бар или застолье", "число напитков заранее")
        food.add_rule(con, "если поздно и устал", "хлебцы вместо хлеба")
    return con


def add_night(con, night="2026-12-10", total_h=5.5):
    con.execute("INSERT INTO sleep_scores (night, total, start_unix, stop_unix) VALUES (?, ?, ?, ?)",
                (night, total_h, msk(night + " 00:00") - 3600, msk(night + " 00:00")))
    con.commit()


def guests(con, day="2026-12-10", at="19:00", limit=2):
    food.add_mark(con, day, "guests", {"at": at, "plan": "2 кружки", "limit": limit},
                  "app", msk(day + " 12:00"))


def kinds(items):
    return [i["kind"] for i in items]


def food_rows(con):
    return [r[0] for r in con.execute("SELECT kind FROM app_alerts WHERE kind LIKE 'food%'"
                                      " OR kind LIKE 'streak%' ORDER BY id")]


class NoPlanTest(unittest.TestCase):
    def test_no_plan_no_alerts(self):
        con = der_db(with_plan=False)
        guests(con)
        food.streak_done(con, "2026-12-10")
        con.commit()
        now = msk("2026-12-10 18:40")
        self.assertEqual(food.alerts(con, raw(), now), [])
        self.assertEqual([i for i in notify.generate(con, raw(), now) if i["kind"].startswith("food")], [])
        self.assertEqual(food_rows(con), [])


class WindowTest(unittest.TestCase):
    def test_limit_two(self):
        con = der_db()
        add_night(con)
        guests(con)
        first = notify.generate(con, raw(), msk("2026-12-10 09:05"))
        self.assertEqual([i["kind"] for i in first if i["kind"].startswith("food")], ["food_weight"])
        items = notify.generate(con, raw(), msk("2026-12-10 18:40"))
        self.assertIn("food_guests", kinds(items))
        self.assertNotIn("food_risk", kinds(items))       # гости важнее, риск не дублируется
        self.assertEqual(food_rows(con), ["food_weight", "food_guests"])
        # третий кандидат (застолье в 20:30) в лимит 2 не влезает
        notify.generate(con, raw(), msk("2026-12-10 19:00"))
        notify.generate(con, raw(), msk("2026-12-10 20:40"))
        self.assertEqual(food_rows(con), ["food_weight", "food_guests"])

    def test_guests_early_window(self):
        con = der_db()
        guests(con, at="08:15")
        self.assertNotIn("food_guests", kinds(notify.generate(con, raw(), msk("2026-12-10 07:50"))))
        self.assertIn("food_guests", kinds(notify.generate(con, raw(), msk("2026-12-10 08:00"))))

    def test_party_outside_window(self):
        con = der_db()
        guests(con, at=None, limit=2)
        # без времени: отметка 21:30 + 90 мин = 23:00 — в окно 08:00–22:30 не попадает
        con.execute("UPDATE food_marks SET at_unix = ? WHERE kind = 'guests'", (msk("2026-12-10 21:30"),))
        con.commit()
        items = notify.generate(con, raw(), msk("2026-12-10 23:00"))
        self.assertNotIn("food_party", kinds(items))
        self.assertNotIn("food_guests", kinds(items))

    def test_guests_without_time_at_1830(self):
        con = der_db()
        guests(con, at=None, limit=None)   # без лимита напитков: застолье не занимает лимит подсказок
        con.execute("UPDATE food_marks SET at_unix = ? WHERE kind = 'guests'", (msk("2026-12-10 10:00"),))
        con.commit()
        self.assertNotIn("food_guests", kinds(notify.generate(con, raw(), msk("2026-12-10 12:00"))))
        self.assertIn("food_guests", kinds(notify.generate(con, raw(), msk("2026-12-10 18:30"))))

    def test_risk_high_without_guests(self):
        con = der_db()
        risk = {"level": "high", "reasons": ["недосып: аппетит обычно выше на 250–400 ккал", "стресс днём"]}
        with mock.patch.object(food, "risk", lambda *a, **k: risk):
            items = notify.generate(con, raw(), msk("2026-12-10 18:30"))
        self.assertIn({"kind": "food_risk", "key": "2026-12-10",
                       "text": "Трудный день: недосып: аппетит обычно выше на 250–400 ккал, стресс днём. "
                               "На вечер: хлебцы вместо хлеба"}, items)


class ReviewTest(unittest.TestCase):
    def test_review_after_diary_and_2230(self):
        con = der_db()
        food.streak_done(con, "2026-12-10")
        con.commit()
        items = notify.generate(con, raw(), msk("2026-12-10 21:40"))
        self.assertIn({"kind": "food_review", "key": "2026-12-10",
                       "text": "[oura] питание 10.12"}, items)
        # без дневника — только с 22:30
        con = der_db()
        self.assertNotIn("food_review", kinds(notify.generate(con, raw(), msk("2026-12-10 22:29"))))
        self.assertIn("food_review", kinds(notify.generate(con, raw(), msk("2026-12-10 22:30"))))

    def test_review_with_tg_notify_off(self):
        con = der_db()
        con.execute("INSERT OR REPLACE INTO activity_settings (id, week_goal, tg_notify, updated_unix)"
                    " VALUES (1, 600, 0, 0)")
        con.commit()
        items = notify.pending(con, raw(), msk("2026-12-10 22:30"))
        self.assertEqual([i["kind"] for i in items if i["kind"] == "food_review"], ["food_review"])


class TelegramTest(unittest.TestCase):
    def test_food_kinds_not_in_telegram(self):
        con = der_db()
        guests(con)
        items = notify.pending(con, raw(), msk("2026-12-10 18:40"))
        self.assertNotIn("food_guests", kinds(items))
        self.assertNotIn("food_weight", kinds(items))
        self.assertIsNotNone(con.execute("SELECT 1 FROM app_alerts WHERE kind = 'food_guests'").fetchone())
        row = con.execute("SELECT title, text FROM app_alerts WHERE kind = 'food_guests'").fetchone()
        self.assertEqual(row, ("Гости", "Сегодня гости. Ваше правило: число напитков заранее"))


class StreakAlertTest(unittest.TestCase):
    def test_streak_milestone_once(self):
        con = der_db()
        d = date(2026, 12, 4)
        for _ in range(7):
            food.streak_done(con, d.isoformat())
            d += timedelta(days=1)
        con.commit()
        self.assertEqual(food.streak(con, "2026-12-10")["current"], 7)
        items = notify.generate(con, raw(), msk("2026-12-10 21:00"))
        self.assertIn({"kind": "streak_milestone", "key": "7:2026-12-10",
                       "text": "Серия 7 дней 🔥"}, items)
        self.assertNotIn("streak_milestone", kinds(notify.generate(con, raw(), msk("2026-12-10 21:05"))))


if __name__ == "__main__":
    unittest.main()
