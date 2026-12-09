"""Тесты ru.talk_log: страница /talk и /talk/data — журнал «восьмёрки» за 30 дней (задача 9)."""
import importlib
import json
import os
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from ru import talk_log  # noqa: E402
from ruenv import EnvMixin, setUpModule, tearDownModule  # noqa: F401,E402

try:
    from fastapi.testclient import TestClient
except ImportError:  # pragma: no cover
    TestClient = None

DAY = 86400


def write(path, rows):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        for r in rows:
            f.write((r if isinstance(r, str) else json.dumps(r, ensure_ascii=False)) + "\n")


class TalkLogDataTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "talk", "log.jsonl")

    def tearDown(self):
        self.tmp.cleanup()

    def test_newest_first_30_days(self):
        now = 1_800_000_000
        write(self.path, [{"t": now - 31 * DAY, "who": "me", "text": "старое"}, "мусор",
                          {"t": now - 60, "who": "me", "text": "как спалось"},
                          {"t": now - 50, "who": "bot", "text": "Хорошо."}])
        self.assertEqual(talk_log.talk_data(self.path, now=now), {"items": [
            {"t": now - 50, "who": "bot", "text": "Хорошо."},
            {"t": now - 60, "who": "me", "text": "как спалось"}]})

    def test_no_file(self):
        self.assertEqual(talk_log.talk_data(self.path), {"items": []})


@unittest.skipIf(TestClient is None, "fastapi не установлен")
class TalkLogPageTest(EnvMixin, unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["OURA_RAW_DB"] = os.path.join(self.tmp.name, "oura.db")
        os.environ["OURA_DERIVED_DB"] = os.path.join(self.tmp.name, "derived.db")
        os.environ["OURA_PHONE_TOKEN"] = "t"
        self.path = os.path.join(self.tmp.name, "talk", "log.jsonl")
        os.environ["OURA_TALK_LOG"] = self.path
        import oura_web
        importlib.reload(talk_log)
        self.c = TestClient(importlib.reload(oura_web).app)

    def tearDown(self):
        os.environ.pop("OURA_TALK_LOG", None)
        self.tmp.cleanup()

    def test_page_html_no_inner_html(self):
        r = self.c.get("/talk")
        self.assertEqual(r.status_code, 200)
        self.assertIn("Разговоры с ассистентом", r.text)
        self.assertNotIn("Кир", r.text)
        self.assertIn("talk/data", r.text)
        self.assertNotIn("innerHTML", r.text)
        self.assertIn("timeZone:'Europe/Moscow'", r.text)

    def test_page_english(self):
        with self.env(OURA_LANG="en", TZ="Asia/Tokyo"):
            r = self.c.get("/talk")
        self.assertIn('lang="en"', r.text)
        self.assertIn("timeZone:'Asia/Tokyo'", r.text)
        self.assertNotRegex(r.text, "[А-Яа-яЁё]")

    def test_data_from_env_path(self):
        write(self.path, [{"t": time.time() - 10, "who": "me", "text": "<b>привет</b>"}])
        r = self.c.get("/talk/data")
        self.assertEqual(r.status_code, 200)
        self.assertEqual([x["text"] for x in r.json()["items"]], ["<b>привет</b>"])


if __name__ == "__main__":
    unittest.main()
