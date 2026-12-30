"""Вечерний дневник из приложения: ru.diary, POST /ingest/diary (дизайн 2026-12-09)."""
import importlib
import os
import sqlite3
import sys
import tempfile
import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

from ru import diary  # noqa: E402
from ru.factors import add_factors, get_factors  # noqa: E402
from ruenv import setUpModule, tearDownModule  # noqa: F401,E402

try:
    from fastapi.testclient import TestClient
except ImportError:  # pragma: no cover
    TestClient = None

MSK = ZoneInfo("Europe/Moscow")
TOKEN = "jeton-de-test"
H = {"X-Oura-Token": TOKEN}


def msk(y, mo, d, h, mi=0):
    return int(datetime(y, mo, d, h, mi, tzinfo=MSK).timestamp())


NOW = msk(2026, 12, 9, 22, 0)


def rows(con, day):
    return {k: (v, s, ts) for k, v, s, ts in
            con.execute("SELECT key, value, source, ts FROM factors WHERE day = ?", (day,))}


class DiaryTest(unittest.TestCase):
    def setUp(self):
        self.con = sqlite3.connect(":memory:")

    def test_diary_day_msk(self):
        self.assertEqual(diary.diary_day(msk(2026, 12, 9, 23, 50)), "2026-12-09")
        self.assertEqual(diary.diary_day(msk(2026, 12, 10, 5, 59)), "2026-12-09")
        self.assertEqual(diary.diary_day(msk(2026, 12, 10, 6, 0)), "2026-12-10")

    def test_clean_note(self):
        self.assertEqual(diary.clean_note("  плохо\n\nспал  "), "плохо спал")
        self.assertEqual(diary.clean_note(None), "")

    def test_clean_note_drops_control_chars(self):
        # «что ещё» уходит в окно сессии через tmux send-keys: ESC и Ctrl-C не должны дойти
        self.assertEqual(diary.clean_note("кофе\x1b[2J ещё\x03\u202e!"), "кофе[2J ещё!")

    def test_save_writes_app_source(self):
        diary.save(self.con, "2026-12-09", {"meditation": "1", "mind_load": "4"}, "соседи шумели", NOW)
        r = rows(self.con, "2026-12-09")
        self.assertEqual(set(r), {"meditation", "mind_load", "note"})
        self.assertEqual(r["note"][:2], ("соседи шумели", "app"))
        self.assertTrue(all(s == "app" for _, s, _ in r.values()))

    def test_save_replaces_form_keys(self):
        diary.save(self.con, "2026-12-09", {"caffeine_last": "15:00", "walk": "1"}, "кофе", NOW)
        diary.save(self.con, "2026-12-09", {"walk": "0"}, "  ", NOW + 60)
        self.assertEqual(get_factors(self.con, "2026-12-09"), {"walk": "0"})
        with self.assertRaises(ValueError):
            diary.save(self.con, "2026-12-09", {"x": "1"}, "", NOW)

    def test_save_keeps_note_ts_if_same(self):
        diary.save(self.con, "2026-12-09", {"walk": "1"}, "соседи шумели", NOW)
        ts = rows(self.con, "2026-12-09")["note"][2]
        diary.save(self.con, "2026-12-09", {"walk": "0"}, "соседи  шумели", NOW + 600)
        self.assertEqual(rows(self.con, "2026-12-09")["note"][2], ts)
        diary.save(self.con, "2026-12-09", {"walk": "0"}, "и кот", NOW + 1200)
        self.assertEqual(rows(self.con, "2026-12-09")["note"][2], NOW + 1200)

    def test_save_rejects(self):
        with self.assertRaises(ValueError):
            diary.save(self.con, "2026-12-09", {}, " ", NOW)
        with self.assertRaises(ValueError):
            diary.save(self.con, "2026-12-06", {"walk": "1"}, "", NOW)
        with self.assertRaises(ValueError):
            diary.save(self.con, "2026-12-10", {"walk": "1"}, "", NOW)
        diary.save(self.con, "2026-12-07", {"walk": "1"}, "", NOW)      # 2 дня назад — можно
        with self.assertRaises(ValueError):
            diary.save(self.con, "2026-12-09", {"walk": "1"}, "я" * 501, NOW)

    def test_late_diary_for_yesterday(self):
        # дневник за вчера, сохранённый после полуночи, всё равно засчитывает день серии
        diary.save(self.con, "2026-12-09", {"walk": "1"}, "", msk(2026, 12, 10, 0, 30))
        row = self.con.execute("SELECT kind FROM streak WHERE day = '2026-12-09'").fetchone()
        self.assertEqual(row, ("done",))

    def test_state_answered_any_source(self):
        self.assertEqual(diary.state(self.con, "2026-12-09"),
                         {"day": "2026-12-09", "answered": False, "factors": {}})
        add_factors(self.con, "2026-12-09", {"alcohol": "0"}, source="tg")
        st = diary.state(self.con, "2026-12-09")
        self.assertIs(st["answered"], True)
        self.assertEqual(st["factors"], {"alcohol": "0"})


@unittest.skipIf(TestClient is None, "fastapi не установлен")
class EndpointTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.der = os.path.join(self.tmp.name, "derived.db")
        os.environ.update(OURA_RAW_DB=os.path.join(self.tmp.name, "oura.db"),
                          OURA_DERIVED_DB=self.der, OURA_PHONE_TOKEN=TOKEN)
        import oura_web
        self.c = TestClient(importlib.reload(oura_web).app)

    def tearDown(self):
        self.tmp.cleanup()

    def test_endpoint(self):
        import time
        day = diary.diary_day(int(time.time()))
        body = {"day": day, "factors": {"meditation": "1"}, "note": "ок"}
        self.assertEqual(self.c.post("/ingest/diary", json=body).status_code, 401)
        r = self.c.post("/ingest/diary", json=body, headers=H)
        self.assertEqual(r.status_code, 200)
        self.assertIs(r.json()["answered"], True)
        self.assertEqual(r.json()["factors"], {"meditation": "1", "note": "ок"})
        bad = {"day": day, "factors": {"mind_load": "7"}, "note": ""}
        self.assertEqual(self.c.post("/ingest/diary", json=bad, headers=H).status_code, 422)
        self.assertEqual(self.c.post("/ingest/diary", json={"day": day}, headers=H).status_code, 422)
        today = self.c.get("/ingest/today", headers=H).json()
        self.assertEqual(today["diary"]["day"], day)
        self.assertIs(today["diary"]["answered"], True)


if __name__ == "__main__":
    unittest.main()
