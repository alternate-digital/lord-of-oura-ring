"""GET/PUT /upload: загрузка архива (выгрузка Oura) в каталог imports рядом с oura.db (ru.upload)."""
import os
import tempfile
import unittest
from ruenv import EnvMixin, setUpModule, tearDownModule  # noqa: F401,E402

try:
    from fastapi.testclient import TestClient
except ImportError:  # pragma: no cover
    TestClient = None


@unittest.skipIf(TestClient is None, "fastapi не установлен")
class TestRuUpload(EnvMixin, unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ.update(OURA_RAW_DB=os.path.join(self.tmp.name, "oura.db"),
                          OURA_DERIVED_DB=os.path.join(self.tmp.name, "derived.db"),
                          OURA_PHONE_TOKEN="t")
        import importlib
        import oura_web
        import ru.upload
        importlib.reload(ru.upload)
        self.c = TestClient(importlib.reload(oura_web).app)
        self.dir = os.path.join(self.tmp.name, "imports")

    def tearDown(self):
        self.tmp.cleanup()

    def files(self):
        return sorted(os.listdir(self.dir)) if os.path.isdir(self.dir) else []

    def test_page_has_form(self):
        r = self.c.get("/upload")
        self.assertEqual(r.status_code, 200)
        self.assertIn('type="file"', r.text)

    def test_page_english(self):
        with self.env(OURA_LANG="en"):
            r = self.c.get("/upload")
        self.assertIn('lang="en"', r.text)
        self.assertIn("Upload", r.text)
        self.assertNotRegex(r.text, "[А-Яа-яЁё]")

    def test_saves_file_with_safe_name(self):
        r = self.c.put("/upload?name=../../data%20x.zip", content=b"PK\x03\x04abc")
        self.assertEqual(r.status_code, 200, r.text)
        names = self.files()
        self.assertEqual(len(names), 1)
        self.assertTrue(names[0].endswith("-data_x.zip"), names)
        self.assertNotIn("/", names[0])
        with open(os.path.join(self.dir, names[0]), "rb") as fh:
            self.assertEqual(fh.read(), b"PK\x03\x04abc")
        self.assertEqual(r.json()["bytes"], 7)

    def test_rejects_empty(self):
        r = self.c.put("/upload?name=a.zip", content=b"")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self.files(), [])

    def test_rejects_too_big_and_leaves_nothing(self):
        import ru.upload
        ru.upload.MAX_BYTES = 10
        r = self.c.put("/upload?name=a.zip", content=b"x" * 11)
        self.assertEqual(r.status_code, 413)
        self.assertEqual(self.files(), [])


if __name__ == "__main__":
    unittest.main()
