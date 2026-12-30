"""POST /ingest/phone: экран и заряд кольца с телефона (ru.ingest_phone)."""
import os
import sqlite3
import tempfile
import unittest
from ruenv import setUpModule, tearDownModule  # noqa: F401,E402

try:
    from fastapi.testclient import TestClient
except ImportError:  # pragma: no cover
    TestClient = None

TOKEN = "jeton-de-test"
H = {"X-Oura-Token": TOKEN}


@unittest.skipIf(TestClient is None, "fastapi не установлен")
class TestRuIngest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.der = os.path.join(self.tmp.name, "derived.db")
        os.environ.update(OURA_RAW_DB=os.path.join(self.tmp.name, "oura.db"),
                          OURA_DERIVED_DB=self.der, OURA_PHONE_TOKEN=TOKEN)
        import importlib
        import oura_web
        self.c = TestClient(importlib.reload(oura_web).app)

    def tearDown(self):
        self.tmp.cleanup()

    def rows(self, sql):
        con = sqlite3.connect(self.der)
        try:
            return con.execute(sql).fetchall()
        finally:
            con.close()

    def post(self, body, headers=H):
        return self.c.post("/ingest/phone", json=body, headers=headers)

    def test_rejects_bad_token(self):
        r = self.post({"screen": [], "ring_battery_pct": None, "captured_unix": 1},
                      headers={"X-Oura-Token": "nope"})
        self.assertEqual(r.status_code, 401)
        r = self.post({"screen": [], "ring_battery_pct": None, "captured_unix": 1}, headers={})
        self.assertEqual(r.status_code, 401)

    def test_screen_and_battery_stored(self):
        r = self.post({"screen": [{"start_unix": 1000, "end_unix": 1600},
                                  {"start_unix": 5000, "end_unix": 5300}],
                       "ring_battery_pct": 64, "captured_unix": 9000})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json(), {"screen_added": 2, "steps_added": 0, "battery": True, "skipped": 0})
        self.assertEqual(self.rows("select * from screen_intervals order by 1"),
                         [(1000, 1600), (5000, 5300)])
        self.assertEqual(self.rows("select * from ring_battery"), [(9000, 64)])

    def test_battery_null(self):
        r = self.post({"screen": [], "ring_battery_pct": None, "captured_unix": 9000})
        self.assertEqual(r.json(), {"screen_added": 0, "steps_added": 0, "battery": False, "skipped": 0})
        self.assertEqual(self.rows("select * from ring_battery"), [])

    def test_screen_duplicates_ignored(self):
        body = {"screen": [{"start_unix": 1000, "end_unix": 1600},
                           {"start_unix": 5000, "end_unix": 5300}],
                "ring_battery_pct": None, "captured_unix": 9000}
        self.assertEqual(self.post(body).json()["screen_added"], 2)
        self.assertEqual(self.post(body).json()["screen_added"], 0)
        self.assertEqual(len(self.rows("select * from screen_intervals")), 2)

    def test_screen_overlap_merged(self):
        self.post({"screen": [{"start_unix": 100, "end_unix": 200}],
                   "ring_battery_pct": None, "captured_unix": 1})
        self.post({"screen": [{"start_unix": 150, "end_unix": 300}],
                   "ring_battery_pct": None, "captured_unix": 2})
        self.assertEqual(self.rows("select * from screen_intervals"), [(100, 300)])

    def test_overlap_within_one_request_and_bridging(self):
        self.post({"screen": [{"start_unix": 100, "end_unix": 200},
                              {"start_unix": 400, "end_unix": 500}],
                   "ring_battery_pct": None, "captured_unix": 1})
        # Один интервал накрывает оба прежних — остаётся одна строка.
        self.post({"screen": [{"start_unix": 150, "end_unix": 450}],
                   "ring_battery_pct": None, "captured_unix": 2})
        self.assertEqual(self.rows("select * from screen_intervals"), [(100, 500)])

    def test_bad_screen_interval_skipped(self):
        # 11.12: интервал короче секунды (end == start) отклонял весь пакет телефона — 422 сутками
        for iv in ({"start_unix": 200, "end_unix": 200},
                   {"start_unix": 300, "end_unix": 200},
                   {"start_unix": 0, "end_unix": 24 * 3600 + 1},
                   {"start_unix": "x"}):
            r = self.post({"screen": [iv, {"start_unix": 1000, "end_unix": 1600}],
                           "ring_battery_pct": 50, "captured_unix": 1})
            self.assertEqual(r.status_code, 200, iv)
            self.assertEqual(r.json()["skipped"], 1, iv)
        self.assertEqual(self.rows("select * from screen_intervals"), [(1000, 1600)])
        self.assertEqual(self.rows("select * from ring_battery"), [(1, 50)])

    def test_rejects_bad_battery(self):
        r = self.post({"screen": [], "ring_battery_pct": 150, "captured_unix": 1})
        self.assertEqual(r.status_code, 422)
        self.assertFalse(os.path.exists(self.der) and self.rows(
            "select name from sqlite_master where name='screen_intervals'") and
            self.rows("select * from screen_intervals"))


    # дизайн шагов 08.12, Б: интервалы шагомера телефона
    def test_steps_stored_and_not_duplicated(self):
        body = {"screen": [], "captured_unix": 9000,
                "steps": [{"start_unix": 1000, "end_unix": 1900, "steps": 640}]}
        r = self.post(body)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["steps_added"], 1)
        self.assertEqual(self.post(body).json()["steps_added"], 0)
        self.assertEqual(self.rows("SELECT * FROM phone_steps"), [(1000, 1900, 640)])

    def test_without_steps_ok(self):
        r = self.post({"screen": [], "captured_unix": 9000})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["steps_added"], 0)

    def test_bad_steps_skipped(self):
        for iv in ({"start_unix": 1000, "end_unix": 1900, "steps": -1},
                   {"start_unix": 1000, "end_unix": 1900, "steps": 50001},
                   {"start_unix": 1000, "end_unix": 1000 + 12 * 3600 + 1, "steps": 10},
                   {"start_unix": 1900, "end_unix": 1000, "steps": 10}):
            r = self.post({"screen": [], "captured_unix": 9000,
                           "steps": [iv, {"start_unix": 5000, "end_unix": 5600, "steps": 70}]})
            self.assertEqual(r.status_code, 200, iv)
            self.assertEqual(r.json()["skipped"], 1, iv)
        self.assertEqual(self.rows("SELECT * FROM phone_steps"), [(5000, 5600, 70)])


@unittest.skipIf(TestClient is None, "fastapi не установлен")
class TestIngestEventsFreshDb(unittest.TestCase):
    """Телефон без ПК-сборщика: /ingest/events на пустом каталоге создаёт таблицу events (07.12)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.raw = os.path.join(self.tmp.name, "oura.db")
        os.environ.update(OURA_RAW_DB=self.raw,
                          OURA_DERIVED_DB=os.path.join(self.tmp.name, "derived.db"),
                          OURA_PHONE_TOKEN=TOKEN)
        import importlib
        import oura_web
        self.c = TestClient(importlib.reload(oura_web).app)

    def tearDown(self):
        self.tmp.cleanup()

    def test_events_on_fresh_db(self):
        body = {"serial": "S1", "cursor": 2, "events": [
            {"tag": 66, "ring_timestamp": 1, "body_hex": "00ff", "decoded_json": {"unix_time": 1}},
            {"tag": 128, "ring_timestamp": 2, "body_hex": "01"}]}
        # прежний приём с телефона создал oura.db только с push_telemetry
        self.assertEqual(self.c.post("/ingest/events", json={"events": []}, headers=H).status_code, 200)
        r = self.c.post("/ingest/events", json=body, headers=H)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["inserted"], 2)
        r = self.c.post("/ingest/events", json=body, headers=H)
        self.assertEqual(r.json()["inserted"], 0, "дедупликация")
        con = sqlite3.connect(self.raw)
        try:
            self.assertEqual(con.execute("select serial, tag, ring_timestamp from events order by id").fetchall(),
                             [("S1", 66, 1), ("S1", 128, 2)])
            idx = {r[0] for r in con.execute("select name from sqlite_master where type='index'")}
            self.assertTrue({"idx_events_serial_tag", "idx_events_capture", "idx_events_tag_time"} <= idx)
        finally:
            con.close()


if __name__ == "__main__":
    unittest.main()
