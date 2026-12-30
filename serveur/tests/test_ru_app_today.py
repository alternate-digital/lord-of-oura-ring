"""Экран «Сегодня» в приложении кольца: GET /ingest/today, POST /ingest/refresh (ru.app_today)."""
import importlib
import os
import sqlite3
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)
from ruenv import setUpModule, tearDownModule  # noqa: F401,E402

try:
    from fastapi.testclient import TestClient
except ImportError:  # pragma: no cover
    TestClient = None

TOKEN = "jeton-de-test"
H = {"X-Oura-Token": TOKEN}
KEYS = {"generated", "day", "illness", "scores", "sleep", "vitals", "plan", "stress", "activity", "battery", "week", "voice", "recovery", "diary", "food", "stress_prev"}


@unittest.skipIf(TestClient is None, "fastapi не установлен")
class EndpointTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.raw = os.path.join(self.tmp.name, "oura.db")
        self.der = os.path.join(self.tmp.name, "derived.db")
        os.environ.update(OURA_RAW_DB=self.raw, OURA_DERIVED_DB=self.der, OURA_PHONE_TOKEN=TOKEN)
        import oura_web
        from ru import app_today
        app_today._last_refresh = 0.0
        self.c = TestClient(importlib.reload(oura_web).app)

    def tearDown(self):
        os.environ["OURA_PHONE_TOKEN"] = TOKEN
        self.tmp.cleanup()

    def test_token(self):
        self.assertEqual(self.c.get("/ingest/today", headers={"X-Oura-Token": "nope"}).status_code, 401)
        self.assertEqual(self.c.post("/ingest/refresh").status_code, 401)
        os.environ["OURA_PHONE_TOKEN"] = ""
        self.assertEqual(self.c.get("/ingest/today", headers=H).status_code, 503)

    def test_empty_dbs(self):
        r = self.c.get("/ingest/today", headers=H)
        self.assertEqual(r.status_code, 200)
        j = r.json()
        self.assertEqual(set(j), KEYS)
        self.assertIsNone(j["sleep"])
        self.assertIsNone(j["scores"])
        self.assertIsNone(j["vitals"])
        self.assertEqual(j["stress"]["status"], "no_day_data")
        self.assertEqual(j["stress"]["day"], j["day"])
        prev = (date.fromisoformat(j["day"]) - timedelta(days=1)).isoformat()
        self.assertEqual(j["stress_prev"]["day"], prev)     # сегодня пусто → сразу вчера
        self.assertEqual(len(j["week"]["nights"]), 7)

    def test_stress_day(self):
        from ru.i18n import tz
        today = datetime.now(tz()).date()
        self.assertEqual(self.c.get("/ingest/stress?day=2026-12-11").status_code, 401)
        y = (today - timedelta(days=1)).isoformat()
        r = self.c.get(f"/ingest/stress?day={y}", headers=H)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["day"], y)
        self.assertIn("windows", r.json())
        old = (today - timedelta(days=60)).isoformat()
        self.assertEqual(self.c.get(f"/ingest/stress?day={old}", headers=H).status_code, 200)
        for bad in ("abc", "2026-13-01", (today + timedelta(days=1)).isoformat(),
                    (today - timedelta(days=61)).isoformat(), ""):
            self.assertEqual(self.c.get(f"/ingest/stress?day={bad}", headers=H).status_code, 400, bad)
        self.assertEqual(self.c.get("/ingest/stress", headers=H).status_code, 400)

    def test_refresh_without_events(self):
        sqlite3.connect(self.raw).close()      # пустая сырая база без events
        r = self.c.post("/ingest/refresh", headers=H)
        self.assertEqual(r.status_code, 200)
        self.assertIs(r.json()["refreshed"], False)
        self.assertIn("week", r.json())


class BuildTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import derive_night as dn
        import synth
        cls.tmp = tempfile.TemporaryDirectory()
        cls.raw = os.path.join(cls.tmp.name, "oura.db")
        cls.der = os.path.join(cls.tmp.name, "derived.db")
        synth.build(cls.raw, nights=3)
        dn.run(cls.raw, cls.der, recompute_all=True, log=lambda *_: None)
        con = sqlite3.connect(cls.der)
        cls.night, cls.stop, cls.epochs = con.execute(
            "SELECT s.night, s.stop_unix, (SELECT COUNT(*) FROM night_staging n WHERE n.night=s.night)"
            " FROM sleep_scores s ORDER BY night DESC LIMIT 1").fetchone()
        con.close()

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def conns(self):
        der, raw = sqlite3.connect(self.der), sqlite3.connect(self.raw)
        self.addCleanup(der.close)
        self.addCleanup(raw.close)
        return der, raw

    def test_today_with_night(self):
        from ru.app_today import build_today
        der, raw = self.conns()
        j = build_today(der, raw, self.stop + 6 * 3600)
        self.assertEqual(set(j), KEYS)
        self.assertEqual(j["day"], self.night)
        self.assertGreater(j["sleep"]["total_min"], 0)
        hyp = j["sleep"]["hypnogram"]
        self.assertEqual(len(hyp["stages"]), self.epochs)
        self.assertEqual(hyp["epoch_s"], 30)
        self.assertTrue(set(hyp["stages"]) <= set("WLDRX"))
        self.assertEqual(set(j["sleep"]["stages"]), {"deep", "rem", "light", "awake"})
        self.assertIn("score", j["scores"]["sleep"])
        self.assertIn("hr_min", j["vitals"])
        self.assertEqual(len(j["week"]["nights"]), 7)
        self.assertEqual(j["week"]["nights"][-1]["night"], self.night)
        self.assertIsNotNone(j["week"]["nights"][-1]["total_min"])
        self.assertIn(j["stress"]["status"], ("ok", "no_day_data"))
        for w in j["stress"]["windows"]:
            self.assertEqual(len(w), 3)
        self.assertIn("hr", j["stress"])
        self.assertIn("hr_last", j["stress"])
        for p in j["stress"]["hr"]:
            self.assertEqual(len(p), 2)

    def test_stress_prev_morning(self):
        """Сразу после подъёма сегодня пусто → вчерашний день до начала этой ночи."""
        from ru.app_today import build_today
        der, raw = self.conns()
        start = der.execute("SELECT start_unix FROM sleep_scores WHERE night=?", (self.night,)).fetchone()[0]
        j = build_today(der, raw, self.stop + 60)
        self.assertNotEqual(j["stress"]["status"], "ok")
        prev = j["stress_prev"]
        self.assertEqual(prev["day"], (date.fromisoformat(self.night) - timedelta(days=1)).isoformat())
        self.assertEqual(prev["t1"], start)
        self.assertLess(prev["t0"], prev["t1"])

    def test_activity_steps_k(self):
        """Множитель кольца уходит в приложение как есть (не округляется до целого)."""
        from ru.app_today import _activity
        der = sqlite3.connect(":memory:")
        self.addCleanup(der.close)
        raw = sqlite3.connect(":memory:")
        self.addCleanup(raw.close)
        der.execute("CREATE TABLE activity_daily (day TEXT, steps INTEGER, low_min REAL, medium_min REAL,"
                    " high_min REAL, active_kcal REAL, total_kcal REAL, steps_k REAL)")
        der.execute("INSERT INTO activity_daily VALUES ('2026-12-08', 9850, 60.4, 20, 5, 300.6, 2500, 1.625)")
        der.execute("INSERT INTO activity_daily VALUES ('2026-12-07', 8276, 60, 20, 5, 300, 2500, NULL)")
        a = _activity(der, raw, "2026-12-08", self.stop)
        self.assertEqual(a["steps_k"], 1.625)
        self.assertEqual(a["steps"], 9850)
        self.assertEqual(a["low_min"], 60)
        self.assertEqual(a["week"]["goal"], 600)
        self.assertEqual(a["segments"], [])
        self.assertIsNone(_activity(der, raw, "2026-12-07", self.stop)["steps_k"])

    def test_day_hr_windows(self):
        from ru.app_today import day_hr
        self.assertEqual(day_hr({600: 60, 660: 70, 960: 90}, 600, 1500),
                         {"hr": [[600, 65], [900, 90]], "last": {"bpm": 90, "t": 960}})
        self.assertEqual(day_hr({300: 50, 1500: 99}, 600, 1500), {"hr": [], "last": None})
        self.assertEqual(day_hr({}, 0, 900), {"hr": [], "last": None})

    def test_refresh_runs_and_lock(self):
        from ru import app_today
        app_today._last_refresh = 0.0
        self.assertTrue(app_today.refresh(self.raw, self.der, now=self.stop + 7200))
        # не чаще раза в 60 с
        self.assertFalse(app_today.refresh(self.raw, self.der, now=self.stop + 7230))
        # занятый lock → без второго пересчёта
        app_today._last_refresh = 0.0
        self.assertTrue(app_today._lock.acquire(blocking=False))
        try:
            self.assertFalse(app_today.refresh(self.raw, self.der, now=self.stop + 9000))
        finally:
            app_today._lock.release()


if __name__ == "__main__":
    unittest.main()
