"""ru.factors: дневник вечера (кофеин, медитация, нагрузка мыслей…)."""
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest

from ru.factors import add_factors, get_factors
from ruenv import setUpModule, tearDownModule  # noqa: F401,E402

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class TestFactors(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = os.path.join(self.tmp.name, "derived.db")
        self.con = sqlite3.connect(self.db)

    def tearDown(self):
        self.con.close()
        self.tmp.cleanup()

    def test_add_and_overwrite(self):
        add_factors(self.con, "2026-12-08", {"caffeine_last": "15:30", "mind_load": "4"})
        add_factors(self.con, "2026-12-08", {"mind_load": "2", "walk": "1"})
        add_factors(self.con, "2026-12-09", {"meditation": "1"})
        self.assertEqual(get_factors(self.con, "2026-12-08"),
                         {"caffeine_last": "15:30", "mind_load": "2", "walk": "1"})
        self.assertEqual(get_factors(self.con, "2026-12-09"), {"meditation": "1"})
        self.assertEqual(get_factors(self.con, "2026-12-10"), {})
        src = self.con.execute("select source from factors where key='walk'").fetchone()[0]
        self.assertEqual(src, "tg")

    def test_valid_values(self):
        add_factors(self.con, "2026-12-08", {
            "caffeine_last": "09:05", "meditation": "0", "mind_load": "5", "alcohol": "1",
            "late_meal": "0", "workout": "19:00", "walk": "0", "note": "поздний созвон"})
        add_factors(self.con, "2026-12-09", {"workout": "1"})
        self.assertEqual(get_factors(self.con, "2026-12-08")["workout"], "19:00")
        self.assertEqual(get_factors(self.con, "2026-12-09")["workout"], "1")

    def test_no_caffeine_is_zero(self):
        # «Нет» в дневнике приложения: кофеина не было — caffeine_last=0 (замечание 10.12.2026)
        add_factors(self.con, "2026-12-08", {"caffeine_last": "0"})
        self.assertEqual(get_factors(self.con, "2026-12-08")["caffeine_last"], "0")
        from ru.report import FACTOR_TESTS
        r = {"evening": {"factors": {"caffeine_last": "0"}}}
        self.assertIs(FACTOR_TESTS["caffeine_late"](r), False)
        with self.assertRaises(ValueError):
            add_factors(self.con, "2026-12-08", {"caffeine_last": "1"})

    def test_invalid_value_rejected(self):
        for pairs in ({"mind_load": "7"}, {"caffeine_last": "25:00"},
                      {"unknown": "1"}, {"walk": "2"}, {"workout": "да"},
                      {"meditation": "1", "mind_load": "0"}):
            with self.assertRaises(ValueError, msg=pairs):
                add_factors(self.con, "2026-12-08", pairs)
        with self.assertRaises(ValueError):
            add_factors(self.con, "08.12.2026", {"walk": "1"})
        self.assertEqual(get_factors(self.con, "2026-12-08"), {})
        r = self.cli("add", "2026-12-08", "mind_load=7", "walk=1")
        self.assertEqual(r.returncode, 2, r.stderr)
        r = self.cli("add", "2026-12-08", "walk")
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertEqual(get_factors(self.con, "2026-12-08"), {})

    def cli(self, *args):
        return subprocess.run([sys.executable, "-m", "ru.factors", "--db", self.db, *args],
                              cwd=HERE, capture_output=True, text=True, timeout=30)

    def test_cli_roundtrip(self):
        r = self.cli("add", "2026-12-08", "caffeine_last=15:30", "mind_load=4", "note=много мыслей о работе")
        self.assertEqual(r.returncode, 0, r.stderr)
        r = self.cli("show", "2026-12-08")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("caffeine_last=15:30", r.stdout)
        self.assertIn("mind_load=4", r.stdout)
        self.assertIn("note=много мыслей о работе", r.stdout)
        self.assertEqual(get_factors(self.con, "2026-12-08")["mind_load"], "4")


if __name__ == "__main__":
    unittest.main()
