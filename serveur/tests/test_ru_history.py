"""Тесты ru.history: страница /history и данные /history/data по истории сна."""
import importlib
import json
import os
import sqlite3
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from ru import history  # noqa: E402
from ru.schema import ensure_ru_schema  # noqa: E402
from tests.test_ru_report import add_hist  # noqa: E402
from ruenv import EnvMixin, setUpModule, tearDownModule  # noqa: F401,E402

try:
    from fastapi.testclient import TestClient
except ImportError:  # pragma: no cover
    TestClient = None


class HistoryDataTest(EnvMixin, unittest.TestCase):
    def setUp(self):
        self.con = sqlite3.connect(":memory:")
        ensure_ru_schema(self.con)

    def tearDown(self):
        self.con.close()

    def test_history_data_months(self):
        add_hist(self.con, "2026-03-10", "2026-03-09 23:50", total=400, hr_min=60, hrv=30,
                 wakes=[{"start": "01:00", "end": "01:20", "min": 20.0}])
        add_hist(self.con, "2026-03-11", "2026-03-11 00:10", total=420, hr_min=62, hrv=40)
        add_hist(self.con, "2026-04-01", "2026-03-31 23:00")
        d = history.history_data(self.con)
        self.assertEqual([m["month"] for m in d["months"]], ["2026-03", "2026-04"])
        m = d["months"][0]
        self.assertEqual((m["nights"], m["wake_nights"]), (2, 1))
        self.assertEqual(m["bedtime"], "00:00")
        self.assertEqual(m["wake_time"], "08:00")
        self.assertEqual((m["total_min"], m["hr_min"], m["hrv"]), (410.0, 61.0, 35.0))
        n = d["nights"][0]
        self.assertEqual(sorted(n), sorted(["night", "bedtime", "wake_time", "total_min", "hr_min", "hrv",
                                            "wakes", "tags", "workouts", "source", "sleep_score", "readiness"]))
        self.assertEqual((n["night"], n["bedtime"], n["wake_time"], n["source"]),
                         ("2026-03-10", "23:50", "07:50", "oura_export"))
        self.assertEqual(n["wakes"], [{"start": "01:00", "end": "01:20", "min": 20.0}])

    def test_tags_translated(self):
        add_hist(self.con, "2026-03-10", "2026-03-09 23:50")
        self.con.execute("INSERT INTO hist_tag VALUES ('t1','2026-03-09',0,?,'')",
                         (json.dumps(["tag_generic_meditation", "tag_generic_xyz_abc", "tag_sleep_alcohol"]),))
        self.con.execute("INSERT INTO hist_tag VALUES ('t2','2026-03-10',0,?,'')",
                         (json.dumps(["tag_generic_flu"]),))          # метка следующего дня — не этой ночи
        self.con.execute("INSERT INTO hist_workout VALUES ('w1','2026-03-09','walking','easy',?,?,10,'auto')",
                         (1773072000, 1773073800))                     # 19:00–19:30 МСК
        n = history.history_data(self.con)["nights"][0]
        self.assertEqual(n["tags"], ["медитация", "xyz_abc", "алкоголь"])
        self.assertEqual(n["workouts"], [{"activity": "ходьба", "start": "19:00", "end": "19:30"}])
        with self.env(OURA_LANG="en"):
            n = history.history_data(self.con)["nights"][0]
            self.assertEqual(history.activity_label("strengthTraining"), "strength training")
        self.assertEqual(n["tags"], ["meditation", "xyz_abc", "alcohol"])
        self.assertEqual(n["workouts"][0]["activity"], "walking")

    def test_scores_and_sources(self):
        import derive_night
        derive_night.ensure_schema(self.con)
        add_hist(self.con, "2026-03-10", "2026-03-09 23:50", sleep_score=80, readiness=75)
        add_hist(self.con, "2026-03-11", "2026-03-11 00:10", sleep_score=84, readiness=79)
        self.con.execute("INSERT INTO sleep_scores (night, score, total, start_unix) VALUES (?,?,?,?)",
                         ("2026-03-12", 70.4, 7.0, 1773262800))
        self.con.execute("INSERT INTO readiness (day, score, contributors, n_base, provisional) VALUES (?,?,?,?,?)",
                         ("2026-03-12", 66.2, "{}", 5, 0))
        d = history.history_data(self.con)
        ring = d["nights"][-1]
        self.assertEqual((ring["sleep_score"], ring["readiness"], ring["source"]), (70, 66, "ring"))
        self.assertEqual((d["nights"][0]["sleep_score"], d["nights"][0]["readiness"]), (80, 75))
        m = d["months"][0]
        self.assertEqual((m["sleep_score"], m["readiness"]), (80.0, 75.0))
        self.assertEqual(m["sources"], ["oura_export", "ring"])

    def test_history_empty(self):
        self.assertEqual(history.history_data(sqlite3.connect(":memory:")), {"months": [], "nights": []})
        self.assertEqual(history.history_data(None), {"months": [], "nights": []})


@unittest.skipIf(TestClient is None, "fastapi не установлен")
class HistoryPageTest(EnvMixin, unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["OURA_RAW_DB"] = os.path.join(self.tmp.name, "oura.db")
        os.environ["OURA_DERIVED_DB"] = os.path.join(self.tmp.name, "derived.db")
        os.environ["OURA_PHONE_TOKEN"] = "t"
        import oura_web
        importlib.reload(history)
        self.c = TestClient(importlib.reload(oura_web).app)

    def tearDown(self):
        self.tmp.cleanup()

    def test_history_page_html(self):
        r = self.c.get("/history")
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.headers["content-type"].startswith("text/html"))
        self.assertIn("history/data", r.text)
        self.assertIn("готовность", r.text)

    def test_history_page_english(self):
        with self.env(OURA_LANG="en"):
            r = self.c.get("/history")
        self.assertIn('lang="en"', r.text)
        self.assertIn("readiness", r.text)
        self.assertNotRegex(r.text, "[А-Яа-яЁё]")

    def test_history_data_no_db(self):
        r = self.c.get("/history/data")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json(), {"months": [], "nights": []})

    def test_history_data_from_db(self):
        con = sqlite3.connect(os.environ["OURA_DERIVED_DB"])
        add_hist(con, "2026-03-10", "2026-03-09 23:50")
        con.close()
        r = self.c.get("/history/data")
        self.assertEqual([n["night"] for n in r.json()["nights"]], ["2026-03-10"])


if __name__ == "__main__":
    unittest.main()
