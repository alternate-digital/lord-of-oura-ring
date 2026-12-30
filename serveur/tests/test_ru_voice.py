"""Голосовые комментарии ассистента: ru.voice (хранение MP3, GET /ingest/voice/{id}, ключ voice в today)."""
import importlib
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

try:
    from fastapi.testclient import TestClient
except ImportError:  # pragma: no cover
    TestClient = None

from ru import voice  # noqa: E402
from ruenv import setUpModule, tearDownModule  # noqa: F401,E402

TOKEN = "jeton-de-test"
H = {"X-Oura-Token": TOKEN}
MP3 = b"ID3\x04\x00\x00\x00\x00\x00\x00" + b"\x00" * 100
FRAME = b"\xff\xfb\x90\x64" + b"\x00" * 100
NOW = 1796702333            # 2026-12-08 ~09:38 МСК
DAY = "2026-12-08"


class StoreTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.der = os.path.join(self.tmp.name, "derived.db")
        self.vdir = voice.voice_dir(self.der)
        self.con = sqlite3.connect(self.der)

    def tearDown(self):
        self.con.close()
        self.tmp.cleanup()

    def files(self):
        return sorted(os.listdir(self.vdir)) if os.path.isdir(self.vdir) else []

    def test_voice_dir_next_to_db(self):
        self.assertEqual(self.vdir, os.path.join(self.tmp.name, "voice"))

    def test_add_writes_file_and_row(self):
        vid = voice.add(self.con, self.vdir, "night", DAY, 65.4, MP3, NOW)
        row = self.con.execute("SELECT kind, day, created, duration_s, file FROM voice_comments WHERE id=?",
                               (vid,)).fetchone()
        self.assertEqual(row[:4], ("night", DAY, NOW, 65.4))
        with open(os.path.join(self.vdir, row[4]), "rb") as f:
            self.assertEqual(f.read(), MP3)
        self.assertEqual(voice.path_of(self.con, self.vdir, vid), os.path.join(self.vdir, row[4]))

    def test_frame_header_accepted(self):
        voice.add(self.con, self.vdir, "steps", DAY, 30, FRAME, NOW)

    def test_replace_same_kind_day(self):
        a = voice.add(self.con, self.vdir, "night", DAY, 60, MP3, NOW)
        b = voice.add(self.con, self.vdir, "night", DAY, 61, MP3 + b"x", NOW + 5)
        self.assertNotEqual(a, b)
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM voice_comments").fetchone()[0], 1)
        self.assertEqual(len(self.files()), 1)
        self.assertIsNone(voice.path_of(self.con, self.vdir, a))

    def test_other_kind_kept(self):
        voice.add(self.con, self.vdir, "night", DAY, 60, MP3, NOW)
        voice.add(self.con, self.vdir, "steps", DAY, 60, MP3, NOW)
        self.assertEqual(len(self.files()), 2)

    def test_food_kind(self):
        self.assertIn("food", voice.KINDS)
        vid = voice.add(self.con, self.vdir, "food", DAY, 60, MP3, NOW)
        self.assertEqual(self.con.execute("SELECT kind FROM voice_comments WHERE id=?",
                                          (vid,)).fetchone()[0], "food")

    def test_purge_older_than_30_days(self):
        old = voice.add(self.con, self.vdir, "night", "2026-11-01", 60, MP3, NOW - 31 * 86400)
        keep = voice.add(self.con, self.vdir, "night", "2026-11-20", 60, MP3, NOW - 29 * 86400)
        voice.add(self.con, self.vdir, "steps", DAY, 60, MP3, NOW)
        self.assertIsNone(voice.path_of(self.con, self.vdir, old))
        self.assertIsNotNone(voice.path_of(self.con, self.vdir, keep))
        self.assertEqual(len(self.files()), 2)

    def test_bad_input(self):
        bad = [("morning", DAY, 60, MP3), ("night", "08.12.2026", 60, MP3), ("night", "2026-13-40", 60, MP3),
               ("night", DAY, 0.5, MP3), ("night", DAY, 601, MP3), ("night", DAY, float("nan"), MP3),
               ("night", DAY, 60, b""), ("night", DAY, 60, b"<html>"), ("night", DAY, 60, b"\xff\x00abc"),
               ("night", DAY, 60, b"ID3" + b"\x00" * (10 * 1024 * 1024))]
        for kind, day, dur, data in bad:
            with self.subTest(kind=kind, day=day, dur=dur, n=len(data)):
                with self.assertRaises(ValueError):
                    voice.add(self.con, self.vdir, kind, day, dur, data, NOW)
        self.assertEqual(self.files(), [])

    def test_listing(self):
        voice.add(self.con, self.vdir, "week", "2026-12-05", 170, MP3, NOW - 3 * 86400)
        voice.add(self.con, self.vdir, "week", "2026-11-28", 170, MP3, NOW - 10 * 86400)
        voice.add(self.con, self.vdir, "night", "2026-12-07", 60, MP3, NOW - 86400)
        n = voice.add(self.con, self.vdir, "night", DAY, 60, MP3, NOW - 3600)
        s = voice.add(self.con, self.vdir, "steps", DAY, 55, MP3, NOW)
        got = voice.listing(self.con, DAY, NOW)
        self.assertEqual([(v["kind"], v["day"]) for v in got],
                         [("steps", DAY), ("night", DAY), ("week", "2026-12-05")])
        self.assertEqual(got[0], {"id": s, "kind": "steps", "day": DAY, "created": NOW, "duration_s": 55})
        self.assertEqual(got[1]["id"], n)

    def test_listing_week_today_not_doubled(self):
        voice.add(self.con, self.vdir, "week", DAY, 170, MP3, NOW)
        self.assertEqual(len(voice.listing(self.con, DAY, NOW)), 1)

    def test_listing_without_table(self):
        self.assertEqual(voice.listing(sqlite3.connect(":memory:"), DAY, NOW), [])

    def test_path_of_missing_file(self):
        vid = voice.add(self.con, self.vdir, "night", DAY, 60, MP3, NOW)
        os.remove(voice.path_of(self.con, self.vdir, vid))
        self.assertIsNone(voice.path_of(self.con, self.vdir, vid))
        self.assertIsNone(voice.path_of(self.con, self.vdir, 999))


class CliTest(unittest.TestCase):
    def run_cli(self, args, data):
        env = dict(os.environ, OURA_DERIVED_DB=self.der)
        return subprocess.run([sys.executable, "-m", "ru.voice", *args], input=data, capture_output=True,
                              cwd=os.path.dirname(HERE), env=env)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.der = os.path.join(self.tmp.name, "derived.db")

    def tearDown(self):
        self.tmp.cleanup()

    def test_add_and_rm(self):
        r = self.run_cli(["add", "night", DAY, "64.2"], MP3)
        self.assertEqual(r.returncode, 0, r.stderr)
        vid = int(r.stdout.decode().strip())
        self.assertEqual(len(os.listdir(os.path.join(self.tmp.name, "voice"))), 1)
        r = self.run_cli(["rm", str(vid)], b"")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(os.listdir(os.path.join(self.tmp.name, "voice")), [])

    def test_errors_code_2(self):
        self.assertEqual(self.run_cli(["add", "night", DAY, "64"], b"<html>").returncode, 2)
        self.assertEqual(self.run_cli(["add", "night", DAY, "abc"], MP3).returncode, 2)
        self.assertEqual(self.run_cli(["add", "night"], MP3).returncode, 2)
        self.assertEqual(self.run_cli(["rm", "x"], b"").returncode, 2)

    def test_add_food(self):
        r = self.run_cli(["add", "food", DAY, "60"], MP3)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(len(os.listdir(os.path.join(self.tmp.name, "voice"))), 1)


@unittest.skipIf(TestClient is None, "fastapi не установлен")
class EndpointTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.der = os.path.join(self.tmp.name, "derived.db")
        os.environ.update(OURA_RAW_DB=os.path.join(self.tmp.name, "oura.db"), OURA_DERIVED_DB=self.der,
                          OURA_PHONE_TOKEN=TOKEN)
        import oura_web
        self.c = TestClient(importlib.reload(oura_web).app)
        con = sqlite3.connect(self.der)
        import time
        self.vid = voice.add(con, voice.voice_dir(self.der), "night",
                             voice.today_msk(int(time.time())), 60, MP3, int(time.time()))
        con.close()

    def tearDown(self):
        self.tmp.cleanup()

    def test_get(self):
        r = self.c.get(f"/ingest/voice/{self.vid}", headers=H)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.headers["content-type"], "audio/mpeg")
        self.assertEqual(r.content, MP3)

    def test_token_and_404(self):
        self.assertEqual(self.c.get(f"/ingest/voice/{self.vid}", headers={"X-Oura-Token": "x"}).status_code, 401)
        self.assertEqual(self.c.get("/ingest/voice/999", headers=H).status_code, 404)
        self.assertEqual(self.c.get("/ingest/voice/abc", headers=H).status_code, 422)
        con = sqlite3.connect(self.der)
        os.remove(voice.path_of(con, voice.voice_dir(self.der), self.vid))
        con.close()
        self.assertEqual(self.c.get(f"/ingest/voice/{self.vid}", headers=H).status_code, 404)

    def test_today_has_voice(self):
        j = self.c.get("/ingest/today", headers=H).json()
        self.assertEqual([v["id"] for v in j["voice"]], [self.vid])


if __name__ == "__main__":
    unittest.main()
