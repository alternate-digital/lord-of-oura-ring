"""ru.alerts: лента событий приложения, события активности, лимит подсказок (дизайн 09.12)."""
import importlib
import os
import sqlite3
import sys
import tempfile
import unittest
from datetime import datetime
from unittest import mock
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)
from ruenv import setUpModule, tearDownModule  # noqa: F401,E402

import oura_core  # noqa: E402
from ru import activity as act  # noqa: E402
from ru import alerts, notify  # noqa: E402
from ru.schema import ensure_ru_schema  # noqa: E402

try:
    from fastapi.testclient import TestClient
except ImportError:  # pragma: no cover
    TestClient = None

MSK = ZoneInfo("Europe/Moscow")
TOKEN = "jeton-de-test"
H = {"X-Oura-Token": TOKEN}


def msk(s):
    return int(datetime.strptime(s, "%Y-%m-%d %H:%M").replace(tzinfo=MSK).timestamp())


def der_db():
    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE activity_daily (day TEXT PRIMARY KEY, worn_min INTEGER, low_min INTEGER,"
                " medium_min INTEGER, high_min INTEGER)")
    con.execute("CREATE TABLE sleep_scores (night TEXT PRIMARY KEY, score INTEGER, start_unix INTEGER,"
                " stop_unix INTEGER, onset_unix INTEGER, end_unix INTEGER, ring_data_unix INTEGER)")
    con.execute("CREATE TABLE readiness (day TEXT PRIMARY KEY, score INTEGER)")
    ensure_ru_schema(con)
    return con


def week(points=0, goal=600, share=0.0, status="behind", start="2026-12-07"):
    return {"start": start, "goal": goal, "points": points, "days": [], "share": share,
            "status": status, "gap": 0.0}


def raw():
    return sqlite3.connect(":memory:")


def pend(con, now, wk=None, mets=None):
    """notify.pending с подменённой неделей и поминутным MET (сырая база пустая)."""
    with mock.patch.object(act, "week", return_value=wk or week()), \
         mock.patch.object(act, "_minutes", return_value=(mets or {}, {})):
        return notify.pending(con, raw(), now)


def kinds(items):
    return [i["kind"] for i in items]


def still(now, minutes=120, met=1.0):
    return {now - 60 * i: met for i in range(minutes)}


class GoalTest(unittest.TestCase):
    NOW = msk("2026-12-10 12:00")

    def test_goal_once_per_week(self):
        con = der_db()
        items = pend(con, self.NOW, week(points=612, share=.5, status="done"))
        self.assertIn({"kind": "act_goal", "key": "2026-12-07",
                       "text": "[oura] активность: цель недели выполнена: 612 баллов. Молодец!"}, items)
        row = con.execute("SELECT kind, key, title, text FROM app_alerts WHERE kind='act_goal'").fetchone()
        self.assertEqual(row, ("act_goal", "2026-12-07", "Цель недели",
                               "цель недели выполнена: 612 баллов. Молодец!"))
        notify.mark_sent(con, "act_goal", "2026-12-07", self.NOW)
        self.assertNotIn("act_goal", kinds(pend(con, self.NOW + 300, week(points=620, status="done"))))
        # новая неделя — новый ключ
        self.assertIn("act_goal", kinds(pend(con, self.NOW + 7 * 86400,
                                             week(points=610, status="done", start="2026-12-14"))))


class BehindTest(unittest.TestCase):
    NOW = msk("2026-12-08 12:00")

    def test_behind_third_at_f_034(self):
        con = der_db()
        self.assertEqual(pend(con, self.NOW, week(points=100, share=.32)), [])
        items = pend(con, self.NOW + 60, week(points=100, share=.34))
        self.assertEqual([i for i in items if i["kind"] == "act_behind"],
                         [{"kind": "act_behind", "key": "2026-12-07:third",
                           "text": "[oura] активность: прошла треть недели, а набрано 100 из 600"}])
        notify.mark_sent(con, "act_behind", "2026-12-07:third", self.NOW + 60)
        self.assertNotIn("act_behind", kinds(pend(con, self.NOW + 600, week(points=110, share=.36))))

    def test_behind_half_and_3q(self):
        con = der_db()
        items = pend(con, self.NOW, week(points=300, share=.5))
        self.assertEqual([(i["key"], i["text"]) for i in items if i["kind"] == "act_behind"],
                         [("2026-12-07:half",
                           "[oura] активность: прошла половина недели, а набрано 300 из 600")])
        items = pend(con, self.NOW + 3600, week(points=450, share=.75))
        self.assertEqual([i["key"] for i in items if i["kind"] == "act_behind"], ["2026-12-07:3q"])
        self.assertEqual([i["text"] for i in items if i["kind"] == "act_behind"],
                         ["[oura] активность: прошли три четверти недели, а набрано 450 из 600"])

    def test_behind_skips_missed_threshold(self):
        con = der_db()
        items = pend(con, self.NOW, week(points=330, share=.55))
        self.assertEqual([i["key"] for i in items if i["kind"] == "act_behind"], ["2026-12-07:half"])
        notify.mark_sent(con, "act_behind", "2026-12-07:half", self.NOW + 60)
        # треть уже пропущена — не досылается, хотя порог 1/3 пройден
        self.assertEqual([i["text"] for i in pend(con, self.NOW + 300, week(points=360, share=.6))
                          if i["kind"] == "act_behind"], [])
        self.assertEqual([i["key"] for i in pend(con, self.NOW + 600, week(points=480, share=.8))
                          if i["kind"] == "act_behind"], ["2026-12-07:3q"])

    def test_no_behind_when_idle2(self):
        con = der_db()
        self.assertEqual([i for i in pend(con, self.NOW, week(points=40, share=.5, status="idle2"))
                          if i["kind"].startswith("act_")], [])
        self.assertEqual([i for i in pend(con, self.NOW, week(points=40, share=.5, status="on_track"))
                          if i["kind"].startswith("act_")], [])

    def test_no_act_alerts_at_night(self):
        con = der_db()
        night = msk("2026-12-08 22:00")
        self.assertEqual([i for i in pend(con, night, week(points=100, share=.34)) if i["kind"].startswith("act_")], [])
        self.assertEqual([i for i in pend(con, night, week(points=650, status="done")) if i["kind"].startswith("act_")], [])
        # 09:00 — уже можно
        self.assertIn("act_goal", kinds(pend(con, msk("2026-12-08 09:00"), week(points=650, status="done"))))


class WalkTest(unittest.TestCase):
    NOW = msk("2026-12-08 14:00")
    DAY = oura_core.activity_day(msk("2026-12-08 14:00"))

    def test_walk_after_2h_still(self):
        con = der_db()
        items = pend(con, self.NOW, week(points=200, share=.5), still(self.NOW))
        self.assertEqual([i for i in items if i["kind"] == "walk"],
                         [{"kind": "walk", "key": f"{self.DAY}:14",
                           "text": "[oura] пора прогуляться: 2 ч без движения, за неделю 200 из 600 баллов"}])
        # движение в окне — не «засиделся»
        self.assertNotIn("walk", kinds(pend(der_db(), self.NOW, week(points=200, share=.5),
                                            still(self.NOW, minutes=110) | {self.NOW - 600: 4.0})))
        # мало записанных минут — молчим
        self.assertNotIn("walk", kinds(pend(der_db(), self.NOW, week(points=200, share=.5),
                                            still(self.NOW, minutes=80))))
        # не отстаём — не торопим
        self.assertNotIn("walk", kinds(pend(der_db(), self.NOW, week(points=400, share=.5, status="on_track"),
                                            still(self.NOW))))
        # после 20:00 — не шлём
        self.assertNotIn("walk", kinds(pend(der_db(), msk("2026-12-08 21:00"), week(points=200, share=.5),
                                            still(msk("2026-12-08 21:00")))))

    def test_walk_counts_in_hint_limit(self):
        con = der_db()
        for h in ("09:00", "11:00", "13:00"):
            notify.mark_sent(con, "stress", h, msk("2026-12-08 " + h))
        self.assertNotIn("walk", kinds(pend(con, self.NOW, week(points=200, share=.5), still(self.NOW))))
        # сама прогулка держит паузу 2 ч в общем лимите (запись в app_alerts)
        con = der_db()
        self.assertIn("walk", kinds(pend(con, self.NOW, week(points=200, share=.5), still(self.NOW))))
        self.assertFalse(notify._hint_allowed(con, self.NOW + 300,
                                              datetime.fromtimestamp(self.NOW + 300, MSK)))


class FeedTest(unittest.TestCase):
    def test_first_poll_limited(self):
        con = der_db()
        now = msk("2026-12-08 22:00")
        con.execute("INSERT INTO factors VALUES ('2026-12-08', 'walk', '1', 'app', 0)")  # без diary_ask 19:04
        for h in ("15:00", "16:30", "18:00", "20:00", "21:30"):
            con.execute("INSERT INTO app_alerts (kind, key, title, text, created_unix)"
                        " VALUES ('stress', ?, 'Стресс', 'текст', ?)", (h, msk("2026-12-08 " + h)))
        j = alerts.fetch(con, raw(), 0, now)
        self.assertEqual([a["id"] for a in j["alerts"]], [3, 4, 5])
        self.assertTrue(all(a["created"] >= now - 6 * 3600 for a in j["alerts"]))
        self.assertEqual(j["last"], 5)
        self.assertEqual(alerts.fetch(con, raw(), 5, now)["alerts"], [])

    def test_feed_has_night_title_and_scores(self):
        con = der_db()
        now = msk("2026-12-08 07:00")
        con.execute("INSERT INTO sleep_scores (night, score, start_unix, stop_unix, onset_unix, end_unix,"
                    " ring_data_unix) VALUES ('2026-12-08', 81, ?, ?, ?, ?, ?)",
                    (msk("2026-12-07 23:00"), msk("2026-12-08 06:30"),
                     msk("2026-12-07 23:10"), msk("2026-12-08 06:30"), msk("2026-12-08 06:55")))
        con.execute("INSERT INTO readiness (day, score) VALUES ('2026-12-08', 73)")
        alerts.collect(con, raw(), now)
        row = con.execute("SELECT title, text FROM app_alerts WHERE kind='night'").fetchone()
        self.assertEqual(row, ("Утренний разбор готов", "оценка сна 81, готовность 73"))

    def test_feed_serves_night_fix_and_sync_as_night(self):
        """Приложение знает только свои виды: поправка и «синхронизируй» приходят как night."""
        con = der_db()
        now = msk("2026-12-08 10:00")
        end = msk("2026-12-08 09:33")
        alerts.record(con, [{"kind": "night_sync", "key": "2026-12-08:sync", "text": "x"},
                            {"kind": "night_fix", "key": f"2026-12-08@{end}", "text": "y"}], now)
        j = alerts.fetch(con, raw(), 0, now)
        self.assertEqual([(a["kind"], a["title"], a["text"]) for a in j["alerts"]],
                         [("night", "Синхронизируй кольцо", "нажми «Обновить», чтобы собрать утренний разбор"),
                          ("night", "Утренний разбор обновлён", "подъём в 09:33 — открой разбор")])

    def test_tg_off_still_feeds_the_app(self):
        con = der_db()
        con.execute("INSERT INTO activity_settings (id, week_goal, tg_notify, updated_unix)"
                    " VALUES (1, 600, 0, 0)")
        now = msk("2026-12-10 12:00")
        self.assertEqual(kinds(pend(con, now, week(points=612, share=.5, status="done"))), [])
        self.assertIsNotNone(
            con.execute("SELECT 1 FROM app_alerts WHERE kind='act_goal'").fetchone())


class TgDeliveryTest(unittest.TestCase):
    """Лента приложения не съедает Telegram: событие в pending, пока oura-notify не отметит sent."""
    NOW = msk("2026-12-08 14:00")
    WK = week(points=200, share=.5)

    def test_app_poll_first_keeps_telegram_events(self):
        con = der_db()
        with mock.patch.object(act, "week", return_value=self.WK), \
             mock.patch.object(act, "_minutes", return_value=(still(self.NOW), {})):
            alerts.collect(con, raw(), self.NOW)
        items = pend(con, self.NOW + 300, self.WK, still(self.NOW + 300))
        self.assertEqual(kinds(items), ["act_behind", "walk"])
        self.assertTrue(items[1]["text"].startswith("[oura] пора прогуляться: "))

    def test_second_item_waits_for_next_run(self):
        con = der_db()
        first = pend(con, self.NOW, self.WK, still(self.NOW))
        self.assertEqual(kinds(first), ["act_behind", "walk"])
        notify.mark_sent(con, "act_behind", first[0]["key"], self.NOW + 60)
        self.assertEqual(pend(con, self.NOW + 300, self.WK, still(self.NOW + 300)), first[1:])
        notify.mark_sent(con, "walk", first[1]["key"], self.NOW + 360)
        self.assertEqual(pend(con, self.NOW + 600, self.WK, still(self.NOW + 600)), [])

    def test_unsent_stale_dropped(self):
        con = der_db()
        pend(con, self.NOW, self.WK, still(self.NOW))
        self.assertEqual(kinds(pend(con, self.NOW + 31 * 60, self.WK, {})), ["act_behind"])
        self.assertEqual(pend(con, self.NOW + 6 * 3600 + 60, self.WK, {}), [])   # 20:01 — уже 6 ч
        con = der_db()
        pend(con, msk("2026-12-08 20:50"), self.WK, {})
        self.assertEqual(pend(con, msk("2026-12-08 21:05"), self.WK, {}), [])   # после 21:00 молчим


@unittest.skipIf(TestClient is None, "fastapi не установлен")
class AlertsApiTest(unittest.TestCase):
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
        import oura_web
        self.c = TestClient(importlib.reload(oura_web).app)

    def tearDown(self):
        os.environ["OURA_PHONE_TOKEN"] = TOKEN
        self.tmp.cleanup()

    def test_alerts_shape_and_since(self):
        con = sqlite3.connect(self.der)
        con.execute("INSERT INTO app_alerts (kind, key, title, text, created_unix)"
                    " VALUES ('stress', '1', 'Стресс', 'текст', ?)", (int(datetime.now().timestamp()),))
        con.commit()
        con.close()
        j = self.c.get("/ingest/alerts?since=0", headers=H).json()
        self.assertEqual(set(j), {"alerts", "last"})
        self.assertTrue(any(a["kind"] == "stress" and a["text"] == "текст" for a in j["alerts"]))
        self.assertEqual(self.c.get(f"/ingest/alerts?since={j['last']}", headers=H).json()["alerts"], [])

    def test_no_token_401(self):
        self.assertEqual(self.c.get("/ingest/alerts").status_code, 401)


if __name__ == "__main__":
    unittest.main()
