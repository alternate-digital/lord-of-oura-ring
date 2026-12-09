"""Треки восстановления: ru.recovery (манифест data/recovery/tracks.json, GET /ingest/recovery/{id}, ключ recovery в today)."""
import hashlib
import importlib
import json
import os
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

from ru import recovery  # noqa: E402
from ruenv import setUpModule, tearDownModule  # noqa: F401,E402

TOKEN = "jeton-de-test"
H = {"X-Oura-Token": TOKEN}
A = b"ID3\x04" + b"a" * 200
B = b"ID3\x04" + b"b" * 300


def item(tid, data, file=None, **kw):
    d = {"id": tid, "title": "Трек " + tid, "subtitle": "подпись", "file": file or f"{tid}.mp3",
         "duration_s": 1097.5, "size": len(data), "sha256": hashlib.sha256(data).hexdigest()}
    d.update(kw)
    return d


class ListingTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.der = os.path.join(self.tmp.name, "derived.db")
        self.rdir = recovery.recovery_dir(self.der)
        os.makedirs(self.rdir)

    def tearDown(self):
        self.tmp.cleanup()

    def put(self, name, data):
        with open(os.path.join(self.rdir, name), "wb") as f:
            f.write(data)

    def manifest(self, obj):
        with open(os.path.join(self.rdir, "tracks.json"), "w", encoding="utf-8") as f:
            f.write(obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False))

    def test_dir(self):
        self.assertEqual(self.rdir, os.path.join(self.tmp.name, "recovery"))

    def test_normal(self):
        self.put("a.mp3", A)
        self.put("b.mp3", B)
        self.manifest([item("a", A), item("b-2", B, file="b.mp3")])
        got = recovery.listing(self.rdir)
        self.assertEqual([t["id"] for t in got], ["a", "b-2"])
        self.assertEqual(set(got[0]), {"id", "title", "subtitle", "duration_s", "size", "sha256"})
        self.assertEqual(got[1]["size"], len(B))
        self.assertEqual(got[0]["sha256"], hashlib.sha256(A).hexdigest())

    def test_broken(self):
        self.assertEqual(recovery.listing(os.path.join(self.tmp.name, "nope")), [])
        self.assertEqual(recovery.listing(self.rdir), [])          # нет tracks.json
        self.manifest("{not json")
        self.assertEqual(recovery.listing(self.rdir), [])
        self.manifest({"id": "a"})
        self.assertEqual(recovery.listing(self.rdir), [])

    def test_bad_items_skipped(self):
        self.put("a.mp3", A)
        self.put("b.mp3", B)
        self.manifest([
            item("missing", A),                       # файла нет
            item("a", A, size=len(A) + 1),            # размер не тот
            item("Bad_ID", B, file="b.mp3"),          # плохой id
            item("x" * 33, B, file="b.mp3"),          # длинный id
            item("up", A, file="../a.mp3"),           # путь наружу
            item("nosha", A, file="a.mp3", sha256="zz"),
            "строка", 5,
            item("ok", B, file="b.mp3"),
        ])
        self.assertEqual([t["id"] for t in recovery.listing(self.rdir)], ["ok"])

    def test_path_of(self):
        self.put("a.mp3", A)
        self.manifest([item("a", A)])
        self.assertEqual(recovery.path_of(self.rdir, "a"), os.path.join(self.rdir, "a.mp3"))
        self.assertIsNone(recovery.path_of(self.rdir, "b"))
        self.assertIsNone(recovery.path_of(self.rdir, "../a"))


@unittest.skipIf(TestClient is None, "fastapi не установлен")
class EndpointTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.der = os.path.join(self.tmp.name, "derived.db")
        os.environ["OURA_RAW_DB"] = os.path.join(self.tmp.name, "oura.db")
        os.environ["OURA_DERIVED_DB"] = self.der
        os.environ["OURA_PHONE_TOKEN"] = TOKEN
        rdir = recovery.recovery_dir(self.der)
        os.makedirs(rdir)
        with open(os.path.join(rdir, "a.mp3"), "wb") as f:
            f.write(A)
        with open(os.path.join(rdir, "tracks.json"), "w") as f:
            json.dump([item("a", A)], f)
        import oura_web
        self.c = TestClient(importlib.reload(oura_web).app)

    def tearDown(self):
        self.tmp.cleanup()

    def test_get(self):
        r = self.c.get("/ingest/recovery/a", headers=H)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.headers["content-type"], "audio/mpeg")
        self.assertEqual(r.content, A)

    def test_errors(self):
        self.assertEqual(self.c.get("/ingest/recovery/a", headers={"X-Oura-Token": "x"}).status_code, 401)
        self.assertEqual(self.c.get("/ingest/recovery/b", headers=H).status_code, 404)
        self.assertEqual(self.c.get("/ingest/recovery/..%2Fa", headers=H).status_code, 404)
        self.assertEqual(self.c.get("/ingest/recovery/A", headers=H).status_code, 404)

    def test_today_has_recovery(self):
        j = self.c.get("/ingest/today", headers=H).json()
        self.assertEqual([t["id"] for t in j["recovery"]], ["a"])
        self.assertNotIn("file", j["recovery"][0])


if __name__ == "__main__":
    unittest.main()
