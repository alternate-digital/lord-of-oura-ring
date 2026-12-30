"""Эндпоинты питания: /ingest/body, /ingest/food/*, блок food в /ingest/today (ru.food)."""
import importlib
import os
import sqlite3
import sys
import tempfile
import time
import unittest
from datetime import date, datetime, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)
from ruenv import setUpModule, tearDownModule  # noqa: F401,E402

from ru.i18n import tz  # noqa: E402
from ru.schema import ensure_ru_schema  # noqa: E402

try:
    from fastapi.testclient import TestClient
except ImportError:  # pragma: no cover
    TestClient = None

TOKEN = "jeton-de-test"
H = {"X-Oura-Token": TOKEN}


def _today() -> date:
    return datetime.fromtimestamp(time.time(), tz()).date()


@unittest.skipIf(TestClient is None, "fastapi не установлен")
class FoodApiTest(unittest.TestCase):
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
        self.today = _today()
        self.goal_day = (self.today + timedelta(days=140)).isoformat()
        import oura_web
        self.c = TestClient(importlib.reload(oura_web).app)

    def tearDown(self):
        os.environ["OURA_PHONE_TOKEN"] = TOKEN
        self.tmp.cleanup()

    def day(self, back=0) -> str:
        return (self.today - timedelta(days=back)).isoformat()

    def weight(self, back, kg, source="app"):
        return self.c.post("/ingest/body", headers=H,
                           json={"day": self.day(back), "kind": "weight", "value": kg, "source": source})

    def make_plan(self):
        self.assertEqual(self.weight(0, 78.5).status_code, 200)
        r = self.c.post("/ingest/food/settings", headers=H,
                        json={"goal_kg": 69, "goal_day": self.goal_day, "treats_week": 3})
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def food(self):
        return self.c.get("/ingest/today", headers=H).json()["food"]

    def test_today_food_null_without_plan(self):
        self.assertIsNone(self.food())
        r = self.c.post("/ingest/food/mark", headers=H, json={"day": self.day(), "kind": "treat"})
        self.assertEqual(r.status_code, 409)
        r = self.weight(0, 78.5)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["weight"]["last"], 78.5)
        self.assertIsNone(self.food())

    def test_settings_without_weight_409(self):
        r = self.c.post("/ingest/food/settings", headers=H,
                        json={"goal_kg": 69, "goal_day": self.goal_day})
        self.assertEqual(r.status_code, 409)

    def test_today_food_block(self):
        self.make_plan()
        self.weight(1, 78.9)
        self.weight(2, 79.1)
        f = self.food()
        self.assertIn(f["weight"]["zone"], ("green", "yellow", "red"))
        self.assertEqual(f["weight"]["avg"], 78.83)
        self.assertEqual(f["treats"]["left"], 3)
        self.assertIsInstance(f["rules"], list)
        self.assertEqual(f["plan"], {"goal_kg": 69.0, "goal_day": self.goal_day})
        self.assertEqual(f["marks_today"], [])
        self.assertIsNone(f["guests_today"])
        self.assertEqual(f["risk"], {"level": "low", "reasons": []})
        self.assertEqual(f["late_meal"], {"show": False, "sig": None})
        self.assertIn("streak", f)
        self.assertIsNone(f["body"])

    def test_today_food_body(self):
        self.make_plan()
        for back in (0, 2, 4):
            r = self.c.post("/ingest/body", headers=H,
                            json={"day": self.day(back), "kind": "fat_pct", "value": 24.2, "source": "hc"})
            self.assertEqual(r.status_code, 200, r.text)
        b = self.food()["body"]
        self.assertEqual(b["fat_pct"]["n"], 3)
        self.assertEqual(b["fat_pct"]["avg"], 24.2)
        self.assertFalse(b["muscle_warning"])

    def test_today_guests(self):
        self.make_plan()
        r = self.c.post("/ingest/food/mark", headers=H,
                        json={"day": self.day(), "kind": "guests",
                              "what": {"at": "19:00", "plan": "2 кружки", "limit": 2}})
        self.assertEqual(r.status_code, 200)
        f = self.food()
        self.assertEqual(f["guests_today"], "19:00")
        self.assertEqual(f["guests"]["limit"], 2)
        r = self.c.post("/ingest/food/mark", headers=H, json={"day": self.day(), "kind": "plus"})
        self.assertEqual(r.json()["text"], "1 из 2")

    def test_body_422(self):
        self.assertEqual(self.weight(0, 300).status_code, 422)
        self.assertEqual(self.weight(5, 78).status_code, 422)
        future = (self.today + timedelta(days=1)).isoformat()
        r = self.c.post("/ingest/body", headers=H,
                        json={"day": future, "kind": "weight", "value": 78, "source": "app"})
        self.assertEqual(r.status_code, 422)
        self.assertEqual(self.weight(0, 78, source="spy").status_code, 422)
        r = self.c.post("/ingest/body", headers=H, content=b"[1]")
        self.assertEqual(r.status_code, 422)

    def test_body_hc_keeps_manual(self):
        self.weight(0, 78.5)
        r = self.weight(0, 77.0, source="hc")
        self.assertEqual(r.status_code, 200)
        self.assertFalse(r.json()["stored"])
        self.assertEqual(r.json()["weight"]["last"], 78.5)

    def test_mark_and_what_and_delete(self):
        self.make_plan()
        r = self.c.post("/ingest/food/mark", headers=H, json={"day": self.day(), "kind": "treat"})
        self.assertEqual(r.status_code, 200)
        j = r.json()
        self.assertEqual((j["kind"], j["treats"]["left"]), ("treat", 2))
        mid = j["id"]
        r = self.c.post(f"/ingest/food/mark/{mid}", headers=H, json={"what": "сладкое"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.food()["marks_today"][0]["what"], "сладкое")
        self.assertEqual(self.c.post("/ingest/food/mark/99999", headers=H,
                                     json={"what": "x"}).status_code, 404)
        self.assertEqual(self.c.delete(f"/ingest/food/mark/{mid}", headers=H).status_code, 200)
        self.assertEqual(self.food()["treats"]["left"], 3)
        self.assertEqual(self.c.delete(f"/ingest/food/mark/{mid}", headers=H).status_code, 404)

    def test_mark_bad_input_422(self):
        self.make_plan()
        for body in ({"day": self.day(), "kind": "extra"},
                     {"day": self.day(5), "kind": "treat"},
                     {"day": self.day(), "kind": "guests", "what": {"at": "25:00"}},
                     {"day": self.day(), "kind": "treat", "what": "x" * 41}):
            with self.subTest(body=body):
                self.assertEqual(self.c.post("/ingest/food/mark", headers=H, json=body).status_code, 422)

    def test_settings_bounds(self):
        self.weight(0, 78.5)
        yesterday = self.day(1)
        for body in ({"goal_kg": 49, "goal_day": self.goal_day},
                     {"goal_kg": 69, "goal_day": yesterday},
                     {"goal_kg": 69, "goal_day": self.goal_day, "treats_week": 15},
                     {"goal_kg": 69, "goal_day": self.goal_day,
                      "rules": [{"if": "", "then": "x"}] * 21},
                     {"goal_kg": 69, "goal_day": self.goal_day, "rules": [{"if": "", "then": ""}]}):
            with self.subTest(body=body):
                r = self.c.post("/ingest/food/settings", headers=H, json=body)
                self.assertEqual(r.status_code, 422)
        # плохие правила не создают план и наоборот
        self.assertIsNone(self.food())
        good = {"goal_kg": 69, "goal_day": self.goal_day, "treats_week": 2,
                "rules": [{"if": "гости", "then": "число заранее"},
                          {"if": "", "then": "три приёма пищи", "active": False}]}
        r = self.c.post("/ingest/food/settings", headers=H, json=good)
        self.assertEqual(r.status_code, 200, r.text)
        g = self.c.get("/ingest/food/settings", headers=H).json()
        self.assertEqual((g["goal_kg"], g["goal_day"], g["treats_week"]), (69.0, self.goal_day, 2))
        self.assertEqual((g["start_day"], g["start_kg"]), (self.day(), 78.5))
        self.assertEqual([(x["if"], x["then"], x["active"]) for x in g["rules"]],
                         [("гости", "число заранее", True), ("", "три приёма пищи", False)])
        self.assertEqual([x["then"] for x in self.food()["rules"]], ["число заранее"])

    def test_settings_update_keeps_start_and_rules(self):
        self.make_plan()
        self.c.post("/ingest/food/settings", headers=H, json={"rules": [{"if": "", "then": "белок"}]})
        self.weight(0, 77.0)
        r = self.c.post("/ingest/food/settings", headers=H, json={"treats_week": 4})
        self.assertEqual(r.status_code, 200)
        g = self.c.get("/ingest/food/settings", headers=H).json()
        self.assertEqual((g["start_kg"], g["treats_week"], g["goal_kg"]), (78.5, 4, 69.0))
        self.assertEqual([x["then"] for x in g["rules"]], ["белок"])

    def test_settings_get_without_plan(self):
        g = self.c.get("/ingest/food/settings", headers=H).json()
        self.assertIsNone(g["goal_kg"])
        self.assertEqual(g["rules"], [])

    def test_no_token_401(self):
        for method, path in (("post", "/ingest/body"), ("post", "/ingest/food/mark"),
                             ("post", "/ingest/food/mark/1"), ("delete", "/ingest/food/mark/1"),
                             ("get", "/ingest/food/settings"), ("post", "/ingest/food/settings")):
            with self.subTest(path=path, method=method):
                r = getattr(self.c, method)(path, headers={"X-Oura-Token": "x"})
                self.assertEqual(r.status_code, 401)


if __name__ == "__main__":
    unittest.main()
