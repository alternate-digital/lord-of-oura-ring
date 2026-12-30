"""Эндпоинты активности: activity в /ingest/today, метки отрезков, настройки (ru.activity)."""
import importlib
import os
import sqlite3
import sys
import tempfile
import time
import unittest
from datetime import datetime
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)
from ruenv import setUpModule, tearDownModule  # noqa: F401,E402

import oura_core  # noqa: E402
from ru.i18n import tz  # noqa: E402
from ru.schema import ensure_ru_schema  # noqa: E402

try:
    from fastapi.testclient import TestClient
except ImportError:  # pragma: no cover
    TestClient = None

TOKEN = "jeton-de-test"
H = {"X-Oura-Token": TOKEN}
WHO = ("ВОЗ рекомендует взрослым не меньше 150 минут умеренной или 75 минут интенсивной"
       " нагрузки в неделю — это 150 баллов.")


@unittest.skipIf(TestClient is None, "fastapi не установлен")
class ActivityApiTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.raw = os.path.join(self.tmp.name, "oura.db")
        self.der = os.path.join(self.tmp.name, "derived.db")
        os.environ.update(OURA_RAW_DB=self.raw, OURA_DERIVED_DB=self.der, OURA_PHONE_TOKEN=TOKEN)
        con = sqlite3.connect(self.der)
        con.execute("CREATE TABLE activity_daily (day TEXT PRIMARY KEY, steps INTEGER,"
                    " low_min REAL, medium_min REAL, high_min REAL, active_kcal REAL,"
                    " total_kcal REAL, steps_k REAL, worn_min INTEGER)")
        ensure_ru_schema(con)
        con.commit()
        con.close()
        # отрезок 20 мин MET 4,5 в 10:00 МСК — его и метим
        self.start = int(datetime(2026, 12, 9, 10, 0, tzinfo=tz()).timestamp())
        self.day = oura_core.activity_day(self.start)
        self.mets = {self.start + 60 * i: 4.5 for i in range(20)}
        self.hr = {t: 100 + i for i, t in enumerate(sorted(self.mets))}
        self.patch = mock.patch(
            "ru.activity._minutes",
            side_effect=lambda _raw, d: ((self.mets, self.hr) if d == self.day else ({}, {})))
        self.patch.start()
        self.addCleanup(self.patch.stop)
        import oura_web
        self.c = TestClient(importlib.reload(oura_web).app)

    def tearDown(self):
        os.environ["OURA_PHONE_TOKEN"] = TOKEN
        self.tmp.cleanup()

    def db(self):
        con = sqlite3.connect(self.der)
        self.addCleanup(con.close)
        return con

    def test_today_activity_has_week(self):
        day = oura_core.activity_day(int(time.time()))
        con = self.db()
        con.execute("INSERT OR REPLACE INTO activity_daily (day, steps, medium_min, high_min, worn_min)"
                    " VALUES (?, 5000, 40, 10, 900)", (day,))
        con.commit()
        j = self.c.get("/ingest/today", headers=H).json()
        a = j["activity"]
        for k in ("steps", "low_min", "medium_min", "high_min", "active_kcal", "total_kcal", "steps_k"):
            self.assertIn(k, a)
        self.assertEqual(a["medium_min"], 40)
        self.assertIn("points", a)
        self.assertIn("hr_bonus", a)
        self.assertEqual(set(a["week"]), {"start", "goal", "points", "days", "share", "status", "gap"})
        self.assertEqual(a["week"]["goal"], 600)
        self.assertIsInstance(a["segments"], list)

    def test_activity_without_daily_has_week(self):
        a = self.c.get("/ingest/today", headers=H).json()["activity"]
        self.assertIsNone(a["steps"])
        self.assertEqual(a["points"], 0)
        self.assertIn("week", a)
        self.assertIn("segments", a)

    def test_label_unknown_segment_422(self):
        r = self.c.post("/ingest/activity/label", headers=H,
                        json={"start": self.start + 7200, "kind": "house"})
        self.assertEqual(r.status_code, 422)
        self.assertEqual(self.db().execute("SELECT COUNT(*) FROM activity_labels").fetchone()[0], 0)

    def test_label_bad_kind_422(self):
        r = self.c.post("/ingest/activity/label", headers=H,
                        json={"start": self.start, "kind": "flying"})
        self.assertEqual(r.status_code, 422)

    def test_label_workout_writes_factor(self):
        r = self.c.post("/ingest/activity/label", headers=H,
                        json={"start": self.start, "kind": "workout"})
        self.assertEqual(r.status_code, 200)
        j = r.json()
        self.assertEqual((j["ok"], j["day"], j["start"]), (True, self.day, self.start))
        con = self.db()
        label = con.execute("SELECT start_unix, end_unix, kind, source FROM activity_labels"
                            " WHERE day=? AND start_unix=?", (self.day, self.start)).fetchone()
        self.assertEqual((label[0], label[1], label[2], label[3]),
                         (self.start, self.start + 19 * 60, "workout", "app"))
        factor = con.execute("SELECT value FROM factors WHERE day=? AND key='workout'",
                             (self.day,)).fetchone()
        self.assertEqual(factor[0], datetime.fromtimestamp(self.start + 19 * 60, tz()).strftime("%H:%M"))

    def test_relabel_workout_to_house_removes_factor(self):
        self.c.post("/ingest/activity/label", headers=H, json={"start": self.start, "kind": "workout"})
        r = self.c.post("/ingest/activity/label", headers=H, json={"start": self.start, "kind": "house"})
        self.assertEqual(r.status_code, 200)
        con = self.db()
        self.assertEqual(con.execute("SELECT kind FROM activity_labels WHERE day=? AND start_unix=?",
                                     (self.day, self.start)).fetchone()[0], "house")
        self.assertIsNone(con.execute("SELECT value FROM factors WHERE day=? AND key='workout'",
                                      (self.day,)).fetchone())

    def test_settings_bounds_422(self):
        for body in ({"week_goal": 49}, {"week_goal": 3001}, {"age": 9}, {"age": 101}):
            with self.subTest(body=body):
                self.assertEqual(self.c.post("/ingest/settings", headers=H, json=body).status_code, 422)

    def test_settings_roundtrip(self):
        r = self.c.post("/ingest/settings", headers=H,
                        json={"week_goal": 700, "age": 42, "tg_notify": False})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json(), {"week_goal": 700, "age": 42, "tg_notify": False, "who_text": WHO})
        self.assertEqual(self.c.get("/ingest/settings", headers=H).json(),
                         {"week_goal": 700, "age": 42, "tg_notify": False, "who_text": WHO})
        # частичная правка не сбрасывает остальное
        self.c.post("/ingest/settings", headers=H, json={"week_goal": 800})
        self.assertEqual(self.c.get("/ingest/settings", headers=H).json(),
                         {"week_goal": 800, "age": 42, "tg_notify": False, "who_text": WHO})

    def test_no_token_401(self):
        self.assertEqual(self.c.get("/ingest/settings").status_code, 401)
        self.assertEqual(self.c.post("/ingest/settings", json={"week_goal": 700}).status_code, 401)
        self.assertEqual(self.c.post("/ingest/activity/label",
                                     json={"start": self.start, "kind": "house"}).status_code, 401)


if __name__ == "__main__":
    unittest.main()
