"""Тесты ru.scores: шкала Oura, слабые составляющие, калибровка, оценки ночи, план дня."""
import json
import os
import sqlite3
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import derive_night  # noqa: E402
from ru import scores  # noqa: E402
from ruenv import setUpModule, tearDownModule  # noqa: F401,E402

CONTRIB = {"rhr": {"score": 60}, "sleep": {"score": 90}, "sleep_balance": {"score": 55},
           "temperature": {"score": None}}


def db():
    con = sqlite3.connect(":memory:")
    derive_night.ensure_schema(con)
    return con


def add_night(con, night, score=None, total=7.0):
    con.execute("INSERT INTO sleep_scores (night, score, total, start_unix) VALUES (?,?,?,?)",
                (night, score, total, 1764964800))


def add_readiness(con, day, score, provisional=0, contrib=CONTRIB):
    con.execute("INSERT INTO readiness (day, score, contributors, n_base, provisional) VALUES (?,?,?,?,?)",
                (day, score, json.dumps(contrib), 5, provisional))


class ScaleTest(unittest.TestCase):
    def test_rating_bounds(self):
        self.assertEqual(scores.rating_ru(85), "оптимально")
        self.assertEqual(scores.rating_ru(84), "хорошо")
        self.assertEqual(scores.rating_ru(70), "хорошо")
        self.assertEqual(scores.rating_ru(69), "обратить внимание")
        self.assertIsNone(scores.rating_ru(None))

    def test_weak_two_lowest(self):
        self.assertEqual(scores.weak_contributors(CONTRIB), ["баланс сна", "пульс покоя"])

    def test_calibration_plural(self):
        self.assertEqual(scores.calibration(0), "калибровка: нужно ещё 3 ночи")
        self.assertEqual(scores.calibration(2), "калибровка: нужно ещё 1 ночь")
        self.assertEqual(scores.calibration(5), "калибровка: нужно ещё 1 ночь")


class NightScoresTest(unittest.TestCase):
    def test_night_scores_full(self):
        con = db()
        add_night(con, "2026-12-06", 81)
        add_readiness(con, "2026-12-06", 77, provisional=1)
        r = scores.night_scores(con, "2026-12-06")
        self.assertEqual(r["sleep_score"]["score"], 81)
        self.assertEqual(r["sleep_score"]["rating"], "хорошо")
        self.assertEqual(r["sleep_score"]["source"], "ring")
        self.assertIsNone(r["sleep_score"]["calibration"])
        rd = r["readiness"]
        self.assertEqual(rd["score"], 77)
        self.assertEqual(rd["rating"], "хорошо")
        self.assertIs(rd["provisional"], True)
        self.assertEqual(rd["weak"], ["баланс сна", "пульс покоя"])
        self.assertIsNone(rd["calibration"])
        self.assertEqual(rd["source"], "ring")

    def test_night_scores_calibrating(self):
        con = db()
        add_night(con, "2026-12-05", 70)
        add_night(con, "2026-12-06", 75)
        rd = scores.night_scores(con, "2026-12-06")["readiness"]
        self.assertIsNone(rd["score"])
        self.assertIsNone(rd["rating"])
        self.assertEqual(rd["weak"], [])
        self.assertEqual(rd["calibration"], "калибровка: нужно ещё 2 ночи")
        add_readiness(con, "2026-12-06", None)
        rd = scores.night_scores(con, "2026-12-06")["readiness"]
        self.assertIsNone(rd["score"])
        self.assertEqual(rd["calibration"], "калибровка: нужно ещё 2 ночи")

    def test_sleep_score_missing(self):
        con = db()
        add_night(con, "2026-12-06", None)
        s = scores.night_scores(con, "2026-12-06")["sleep_score"]
        self.assertIsNone(s["score"])
        self.assertEqual(s["calibration"], "калибровка: нужно ещё 3 ночи")


class PlanTest(unittest.TestCase):
    def test_plan_levels(self):
        for ready, deficit, level in ((90, 10, 0), (90, 40, 1), (75, 0, 1), (65, 0, 2), (90, 95, 2),
                                      (75, 95, 2), (None, 40, 1), (85, 29, 0), (90, 30, 1), (90, 90, 1)):
            with self.subTest(ready=ready, deficit=deficit):
                p = scores.make_plan(ready, deficit)
                self.assertEqual(p["level"], level)
                self.assertEqual(p["nap"], level in (1, 2))
        p = scores.make_plan(None, None)
        self.assertIsNone(p["level"])
        self.assertIs(p["nap"], False)
        self.assertEqual(p["steps"], ["нет данных для плана"])
        self.assertEqual(scores.make_plan(90, 0)["steps"], ["отдельного перерыва не нужно — только по сигналам"])
        self.assertEqual(scores.make_plan(75, 0)["steps"], ["перерыв 13:00–15:00: сон до 20 мин или нидра 20 мин"])
        self.assertEqual(scores.make_plan(65, 0)["steps"], ["сон до 20 мин до 15:00", "нидра или медитация 16:00–18:00",
                                                            "интенсивную тренировку не планировать"])

    def test_plan_reason(self):
        self.assertEqual(scores.make_plan(72, 40)["reason"], "готовность 72, недосып 40 мин")
        self.assertEqual(scores.make_plan(None, -15)["reason"], "недосыпа нет")
        self.assertEqual(scores.make_plan(72, None)["reason"], "готовность 72")

    def test_day_plan_from_db(self):
        con = db()
        for d in ("2026-12-03", "2026-12-04", "2026-12-05"):
            add_night(con, d, 80, total=7.0)
        add_night(con, "2026-12-06", 70, total=6.0)
        add_readiness(con, "2026-12-06", 88)
        p = scores.day_plan(con, "2026-12-06")
        self.assertEqual(p["level"], 1)
        self.assertEqual(p["reason"], "готовность 88, недосып 60 мин")
        self.assertIsNone(scores.day_plan(con, "2026-12-07"))

    def test_day_plan_no_history(self):
        con = db()
        add_night(con, "2026-12-06", 70, total=6.0)
        self.assertIsNone(scores.day_plan(con, "2026-12-06")["level"])


if __name__ == "__main__":
    unittest.main()
