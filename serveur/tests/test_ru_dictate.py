"""Диктовка комментария дневника: POST /ingest/dictate (PCM s16le 16 кГц → GigaAM → текст)."""
import importlib
import os
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

from ruenv import setUpModule, tearDownModule  # noqa: F401,E402

try:
    from fastapi.testclient import TestClient
except ImportError:  # pragma: no cover
    TestClient = None

TOKEN = "jeton-de-test"
H = {"X-Oura-Token": TOKEN, "Content-Type": "application/octet-stream"}


@unittest.skipIf(TestClient is None, "fastapi не установлен")
class DictateTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ.update(OURA_RAW_DB=os.path.join(self.tmp.name, "oura.db"),
                          OURA_DERIVED_DB=os.path.join(self.tmp.name, "derived.db"),
                          OURA_PHONE_TOKEN=TOKEN, OURA_STT_URL="http://stt.test:8000/")
        import oura_web
        self.c = TestClient(importlib.reload(oura_web).app)
        self.calls = []

    def tearDown(self):
        self.tmp.cleanup()

    def fake(self, text=" не пил кофе ", exc=None):
        def rec(url, pcm):
            self.calls.append((url, len(pcm)))
            if exc:
                raise exc
            return text.strip()
        return mock.patch("ru.dictate.recognize", rec)

    def test_recognizes_pcm(self):
        with self.fake():
            r = self.c.post("/ingest/dictate", content=b"\x01\x00" * 16000, headers=H)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json(), {"text": "не пил кофе"})
        self.assertEqual(self.calls, [("http://stt.test:8000", 32000)])

    def test_needs_token(self):
        with self.fake():
            r = self.c.post("/ingest/dictate", content=b"\x00\x00" * 100,
                            headers={"Content-Type": "application/octet-stream"})
        self.assertEqual(r.status_code, 401)
        self.assertEqual(self.calls, [])

    def test_rejects_empty_odd_and_too_long(self):
        from ru.dictate import MAX_BYTES
        self.assertEqual(MAX_BYTES, 16000 * 2 * 120)
        with self.fake():
            self.assertEqual(self.c.post("/ingest/dictate", content=b"", headers=H).status_code, 422)
            self.assertEqual(self.c.post("/ingest/dictate", content=b"\x00" * 3, headers=H).status_code, 422)
            self.assertEqual(self.c.post("/ingest/dictate", content=b"\x00" * (MAX_BYTES + 2),
                                         headers=H).status_code, 413)
        self.assertEqual(self.calls, [])

    def test_stt_down_is_502(self):
        with self.fake(exc=OSError("refused")):
            r = self.c.post("/ingest/dictate", content=b"\x00\x00" * 100, headers=H)
        self.assertEqual(r.status_code, 502)


if __name__ == "__main__":
    unittest.main()
