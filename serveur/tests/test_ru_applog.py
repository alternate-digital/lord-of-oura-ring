"""Тесты ru.applog: журнал приложения — сохранение по МСК, 30 файлов, CLI и событие applog."""
import contextlib
import importlib
import io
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

from ru import applog, notify  # noqa: E402
from ru.schema import ensure_ru_schema  # noqa: E402
from ruenv import setUpModule, tearDownModule  # noqa: F401,E402

try:
    from fastapi.testclient import TestClient
except ImportError:  # pragma: no cover
    TestClient = None

MSK = ZoneInfo("Europe/Moscow")
TOKEN = "jeton-de-test"
H = {"X-Oura-Token": TOKEN}


def msk(s):
    return int(datetime.strptime(s, "%Y-%m-%d %H:%M:%S").replace(tzinfo=MSK).timestamp())


def touch(dirpath, name, when):
    with open(os.path.join(dirpath, name + ".log"), "wb") as f:
        f.write(b"x\n")
    os.utime(os.path.join(dirpath, name + ".log"), (when, when))


class SaveTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def test_name_by_msk(self):
        r = applog.save(self.dir, b"line\n", msk("2026-12-11 14:30:05"))
        self.assertEqual(r, {"name": "20261211-143005", "bytes": 5})
        with open(os.path.join(self.dir, "20261211-143005.log"), "rb") as f:
            self.assertEqual(f.read(), b"line\n")

    def test_same_second_gets_suffix(self):
        now = msk("2026-12-11 14:30:05")
        applog.save(self.dir, b"a", now)
        self.assertEqual(applog.save(self.dir, b"b", now)["name"], "20261211-143005-2")
        self.assertEqual(applog.save(self.dir, b"c", now)["name"], "20261211-143005-3")

    def test_empty_and_too_large(self):
        with self.assertRaises(ValueError):
            applog.save(self.dir, b"", msk("2026-12-11 14:30:05"))
        with self.assertRaises(applog.TooLarge):
            applog.save(self.dir, b"x" * (applog.MAX_BYTES + 1), msk("2026-12-11 14:30:05"))
        self.assertEqual(applog.save(self.dir, b"x" * applog.MAX_BYTES,
                                     msk("2026-12-11 14:30:05"))["bytes"], applog.MAX_BYTES)

    def test_keeps_30_newest(self):
        for d in range(1, 32):
            touch(self.dir, f"202611{d:02d}-120000", msk("2026-11-01 12:00:00"))
        applog.save(self.dir, b"new", msk("2026-12-11 14:30:05"))
        names = sorted(n for n in os.listdir(self.dir) if n.endswith(".log"))
        self.assertEqual(len(names), applog.KEEP)
        self.assertNotIn("20261101-120000.log", names)
        self.assertNotIn("20261102-120000.log", names)
        self.assertIn("20261211-143005.log", names)

    def test_recent_two_days_old_to_new(self):
        now = msk("2026-12-11 14:30:05")
        touch(self.dir, "20261209-100000", now - 3 * 24 * 3600)
        touch(self.dir, "20261210-100000", now - 3600)
        touch(self.dir, "20261211-100000", now - 60)
        self.assertEqual(applog.recent(self.dir, now), ["20261210-100000", "20261211-100000"])
        self.assertEqual(applog.recent(self.dir, now, days=5),
                         ["20261209-100000", "20261210-100000", "20261211-100000"])
        self.assertEqual(applog.recent(os.path.join(self.dir, "none"), now), [])


class CliTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name
        with open(os.path.join(self.dir, "20261211-143005.log"), "wb") as f:
            f.write("журнал\n".encode("utf-8"))

    def tearDown(self):
        self.tmp.cleanup()

    def run_cli(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = applog.main(["--dir", self.dir, *args])
        return code, out.getvalue()

    def test_cat(self):
        code, out = self.run_cli("cat", "20261211-143005")
        self.assertEqual((code, out), (0, "журнал\n"))

    def test_cat_rejects_bad_name(self):
        for name in ("../x", "20261211-143005.log", "x/20261211-143005", ""):
            self.assertEqual(self.run_cli("cat", name)[0], 2, name)

    def test_list(self):
        code, out = self.run_cli("list")
        self.assertEqual(code, 0)
        self.assertIn("20261211-143005", out)
        self.assertIn(str(len("журнал\n".encode("utf-8"))), out)


@unittest.skipIf(TestClient is None, "fastapi не установлен")
class ApiTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = os.path.join(self.tmp.name, "applog")
        os.environ.update(OURA_APPLOG_DIR=self.dir,
                          OURA_DERIVED_DB=os.path.join(self.tmp.name, "derived.db"),
                          OURA_PHONE_TOKEN=TOKEN)
        import oura_web
        self.c = TestClient(importlib.reload(oura_web).app)

    def tearDown(self):
        self.tmp.cleanup()

    def test_token_required(self):
        self.assertEqual(self.c.post("/ingest/applog", content=b"line\n").status_code, 401)
        self.assertFalse(os.path.isdir(self.dir) and os.listdir(self.dir))

    def test_save_and_file_on_disk(self):
        r = self.c.post("/ingest/applog", headers={**H, "Content-Type": "text/plain; charset=utf-8"},
                        content="строка\n".encode("utf-8"))
        self.assertEqual(r.status_code, 200, r.text)
        body = r.json()
        self.assertEqual(body["bytes"], len("строка\n".encode("utf-8")))
        with open(os.path.join(self.dir, body["name"] + ".log"), "rb") as f:
            self.assertEqual(f.read(), "строка\n".encode("utf-8"))

    def test_empty_422_and_large_413(self):
        self.assertEqual(self.c.post("/ingest/applog", headers=H, content=b"").status_code, 422)
        big = self.c.post("/ingest/applog", headers=H, content=b"x" * (applog.MAX_BYTES + 1))
        self.assertEqual(big.status_code, 413)
        self.assertFalse(os.path.isdir(self.dir) and os.listdir(self.dir))

    def test_large_chunked_413(self):
        def gen():                       # без Content-Length: лимит считается по прочитанному
            for _ in range(5):
                yield b"x" * (applog.MAX_BYTES // 4 + 1)
        r = self.c.post("/ingest/applog", headers=H, content=gen())
        self.assertEqual(r.status_code, 413)
        self.assertFalse(os.path.isdir(self.dir) and os.listdir(self.dir))


class NotifyTest(unittest.TestCase):
    NOW = "2026-12-11 20:00:00"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name
        os.environ["OURA_APPLOG_DIR"] = self.dir
        import derive_night
        self.con = sqlite3.connect(":memory:")
        derive_night.ensure_schema(self.con)
        ensure_ru_schema(self.con)

    def tearDown(self):
        os.environ.pop("OURA_APPLOG_DIR", None)
        self.tmp.cleanup()

    def pending(self, now):
        return notify.pending(self.con, sqlite3.connect(":memory:"), msk(now))

    def test_event_then_mark_sent(self):
        now = msk(self.NOW)
        touch(self.dir, "20261211-194500", now - 60)
        touch(self.dir, "20261210-120000", now - 3 * 24 * 3600)
        items = [i for i in self.pending(self.NOW) if i["kind"] == "applog"]
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["key"], "20261211-194500")
        self.assertEqual(items[0]["text"], "[oura] журнал приложения 20261211-194500")
        notify.mark_sent(self.con, "applog", "20261211-194500", now)
        self.assertEqual([i for i in self.pending(self.NOW) if i["kind"] == "applog"], [])

    def test_event_with_tg_off(self):
        self.con.execute("INSERT OR REPLACE INTO activity_settings (id, week_goal, tg_notify, updated_unix)"
                         " VALUES (1, 600, 0, 0)")
        touch(self.dir, "20261211-194500", msk(self.NOW) - 60)
        self.assertIn("applog", [i["kind"] for i in self.pending(self.NOW)])


if __name__ == "__main__":
    unittest.main()
