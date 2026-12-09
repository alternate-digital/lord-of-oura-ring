"""Тесты ru.import_oura: выгрузка Oura (data.zip) → таблицы hist_* в derived.db."""
import csv
import io
import json
import os
import sqlite3
import sys
import tempfile
import unittest
import zipfile
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from ru import import_oura  # noqa: E402
from ruenv import setUpModule, tearDownModule  # noqa: F401,E402

SLEEP_COLS = ["id", "average_breath", "average_heart_rate", "average_hrv", "awake_time", "bedtime_end",
              "bedtime_start", "day", "deep_sleep_duration", "efficiency", "heart_rate", "latency",
              "light_sleep_duration", "lowest_heart_rate", "rem_sleep_duration", "sleep_phase_5_min",
              "total_sleep_duration", "type"]


def _csv(cols, rows):
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")
    w.writerow(cols)
    for r in rows:
        w.writerow([r.get(c, "") for c in cols])
    return buf.getvalue()


def night(day="2026-03-15", start="2026-03-14T23:30:00.000+03:00", end="2026-03-15T07:00:00.000+03:00",
          phases=None, total=25200, typ="long_sleep", **kw):
    r = {"id": f"n-{day}-{total}", "average_breath": "14.5", "average_heart_rate": "64.2", "average_hrv": "27",
         "awake_time": "1800", "bedtime_end": end, "bedtime_start": start, "day": day,
         "deep_sleep_duration": "3600", "efficiency": "88", "latency": "600",
         "heart_rate": json.dumps({"interval": 300, "items": [70, None, 62]}),
         "light_sleep_duration": "14400", "lowest_heart_rate": "58", "rem_sleep_duration": "7200",
         "sleep_phase_5_min": phases if phases is not None else "2" * 18 + "44" + "2" * 20,
         "total_sleep_duration": str(total), "type": typ}
    r.update(kw)
    return r


def make_zip(path, files):
    with zipfile.ZipFile(path, "w") as z:
        for name, text in files.items():
            z.writestr(name if "/" in name else f"App Data/{name}", text)


def base_files(nights=None):
    return {
        "sleepmodel.csv": _csv(SLEEP_COLS, nights or [night()]),
        "dailysleep.csv": _csv(["id", "contributors", "day", "score", "timestamp"],
                               [{"id": "s1", "contributors": "{}", "day": "2026-03-15", "score": "81"}]),
        "dailyreadiness.csv": _csv(["id", "contributors", "day", "score", "temperature_deviation"],
                                   [{"id": "r1", "contributors": "{}", "day": "2026-03-15", "score": "77",
                                     "temperature_deviation": "-0.2"}]),
        "dailyactivity.csv": _csv(["id", "day", "score", "steps"],
                                  [{"id": "a1", "day": "2026-03-14", "score": "90", "steps": "8123"},
                                   {"id": "a0", "day": "2025-12-30", "score": "50", "steps": "100"}]),
        "dailystress.csv": _csv(["id", "day", "day_summary", "recovery_high", "stress_high"],
                                [{"id": "d1", "day": "2026-03-14", "day_summary": "stressful",
                                  "recovery_high": "1800", "stress_high": "5400"}]),
        "tag.csv": _csv(["id", "day", "migrated_note_id", "tags", "text", "timestamp"],
                        [{"id": "t1", "day": "2026-03-14", "tags": '["tag_generic_meditation"]', "text": "",
                          "timestamp": "2026-03-14T21:00:00.000+03:00"}]),
        "workout.csv": _csv(["id", "activity", "calories", "day", "distance", "end_datetime", "intensity",
                             "label", "source", "start_datetime"],
                            [{"id": "w1", "activity": "walking", "calories": "120.5", "day": "2026-03-14",
                              "end_datetime": "2026-03-14T19:30:00.000+03:00", "intensity": "easy",
                              "source": "autodetected", "start_datetime": "2026-03-14T19:00:00.000+03:00"}]),
        "heartrate.csv": _csv(["timestamp", "bpm", "source"],
                              [{"timestamp": "2026-03-14T10:00:00.000Z", "bpm": "72", "source": "awake"},
                               {"timestamp": "2026-03-14T10:05:00.000Z", "bpm": "60", "source": "rest"},
                               {"timestamp": "2026-03-14T11:00:00.000Z", "bpm": "130", "source": "workout"},
                               {"timestamp": "2025-12-31T10:00:00.000Z", "bpm": "70", "source": "awake"}]),
        "daytimestress.csv": "timestamp;recovery_value;stress_value\n",
        "rawlocation.csv": "secret;data\n1;2\n",
    }


class ImportTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.zip = os.path.join(self.tmp.name, "data.zip")
        self.con = sqlite3.connect(":memory:")

    def tearDown(self):
        self.con.close()
        self.tmp.cleanup()

    def run_import(self, files=None):
        make_zip(self.zip, files if files is not None else base_files())
        return import_oura.import_zip(self.con, self.zip)

    def q(self, sql, args=()):
        return self.con.execute(sql, args).fetchall()

    def test_night_parsed(self):
        res = self.run_import()
        self.assertEqual(res["nights"], 1)
        self.assertEqual(res["range"], ["2026-03-14", "2026-03-15"])
        cur = self.con.cursor()
        cur.row_factory = sqlite3.Row
        r = dict(cur.execute("SELECT * FROM hist_night").fetchone())
        self.assertEqual(r["night"], "2026-03-15")
        self.assertEqual(r["total_min"], 420.0)
        self.assertEqual(r["hr_min"], 58)
        self.assertEqual(r["hrv_avg"], 27)
        self.assertEqual(r["sleep_score"], 81)
        self.assertEqual(r["readiness"], 77)
        self.assertEqual(r["temp_dev"], -0.2)
        self.assertEqual(json.loads(r["wakes"]), [{"start": "01:00", "end": "01:10", "min": 10.0}])
        self.assertEqual(json.loads(r["hr_5min"]), [70, None, 62])
        self.assertEqual(r["start_unix"], 1773520200)   # 2026-03-14 23:30 МСК

    def test_sleep_onset_not_a_wake(self):
        self.run_import(base_files([night(start="2026-03-15T01:00:00+03:00", phases="444" + "2" * 60)]))
        self.assertEqual(json.loads(self.q("SELECT wakes FROM hist_night")[0][0]), [])

    def test_before_since_skipped(self):
        self.run_import(base_files([night(), night(day="2025-12-31", start="2025-12-30T23:00:00+03:00",
                                                  end="2025-12-31T07:00:00+03:00")]))
        self.assertEqual(self.q("SELECT night FROM hist_night"), [("2026-03-15",)])
        self.assertEqual(self.q("SELECT day FROM hist_day WHERE day < '2026-01-01'"), [])
        self.assertEqual(self.q("SELECT COUNT(*) FROM hist_hr WHERE t < 1767225600"), [(0,)])

    def test_only_long_sleep_longest(self):
        self.run_import(base_files([night(total=20000), night(total=26000),
                                    night(day="2026-03-16", typ="late_nap")]))
        self.assertEqual(self.q("SELECT night, total_min FROM hist_night"), [("2026-03-15", 26000 / 60)])

    def test_day_tag_workout_hr(self):
        self.run_import()
        self.assertEqual(self.q("SELECT day, steps, activity_score, stress_high_min, recovery_high_min, day_summary "
                                "FROM hist_day WHERE day='2026-03-14'"),
                         [("2026-03-14", 8123, 90, 90.0, 30.0, "stressful")])
        self.assertEqual(self.q("SELECT day, tags FROM hist_tag"), [("2026-03-14", '["tag_generic_meditation"]')])
        self.assertEqual(self.q("SELECT day, activity, start_unix, end_unix FROM hist_workout"),
                         [("2026-03-14", "walking", 1773504000, 1773505800)])
        self.assertEqual(self.q("SELECT bpm, source FROM hist_hr ORDER BY t"), [(72, "awake"), (60, "rest")])

    def test_reimport_same_counts(self):
        a = self.run_import()
        b = self.run_import()
        self.assertEqual(a, b)
        for t in ("hist_night", "hist_day", "hist_tag", "hist_workout", "hist_hr"):
            self.assertEqual(self.q(f"SELECT COUNT(*) FROM {t}")[0][0], {"hist_night": 1, "hist_day": 1,
                             "hist_tag": 1, "hist_workout": 1, "hist_hr": 2}[t], t)

    def test_daytimestress_swapped(self):
        f = base_files()
        f["daytimestress.csv"] = _csv(["timestamp", "recovery_value", "stress_value"],
                                      [{"timestamp": "2026-03-15T10:00:00.000+03:00", "recovery_value": "70"},
                                       {"timestamp": "2026-03-15T10:05:00.000+03:00", "stress_value": "45"},
                                       {"timestamp": "2026-03-15T10:10:00.000+03:00"},
                                       {"timestamp": "2025-12-30T10:00:00.000+03:00", "recovery_value": "5"}])
        res = self.run_import(f)
        t10 = 1773558000
        self.assertEqual(res["stress"], 2)
        self.assertEqual(self.q("SELECT t, stress, recovery FROM hist_stress ORDER BY t"),
                         [(t10, 70.0, None), (t10 + 300, None, 45.0)])
        self.run_import(f)
        self.assertEqual(self.q("SELECT COUNT(*) FROM hist_stress")[0][0], 2)

    def test_missing_file_skipped(self):
        f = base_files()
        del f["tag.csv"], f["heartrate.csv"]
        res = self.run_import(f)
        self.assertEqual(sorted(res["missing_files"]), ["heartrate.csv", "tag.csv"])
        self.assertEqual(res["nights"], 1)
        self.assertEqual(res["tags"], 0)

    def test_only_whitelist_opened(self):
        f = base_files()
        f["../evil.csv"] = "a;b\n"
        f["Subscriptions/payment.csv"] = "a;b\n"
        opened = []
        real_open = zipfile.ZipFile.open

        def spy(self_, name, *a, **kw):
            opened.append(name if isinstance(name, str) else name.filename)
            return real_open(self_, name, *a, **kw)
        make_zip(self.zip, f)
        with mock.patch.object(zipfile.ZipFile, "open", spy):
            import_oura.import_zip(self.con, self.zip)
        self.assertTrue(opened)
        self.assertTrue(all(n.startswith("App Data/") and n.split("/", 1)[1] in import_oura.ALLOWED
                            for n in opened), opened)

    def test_empty_cells_null(self):
        self.run_import(base_files([night(lowest_heart_rate="", average_hrv="", heart_rate="",
                                          sleep_phase_5_min="")]))
        r = self.q("SELECT hr_min, hrv_avg, hr_5min, wakes FROM hist_night")[0]
        self.assertEqual(r[:3], (None, None, None))
        self.assertEqual(json.loads(r[3]), [])

    def test_size_limit(self):
        with mock.patch.object(import_oura, "MAX_FILE_BYTES", 100):
            with self.assertRaises(ValueError):
                self.run_import()
        import_oura.ensure_ru_schema(self.con)
        self.assertEqual(self.q("SELECT COUNT(*) FROM hist_night"), [(0,)])

    def test_cli(self):
        make_zip(self.zip, base_files())
        der = os.path.join(self.tmp.name, "derived.db")
        out = io.StringIO()
        with mock.patch("sys.stdout", out):
            code = import_oura.main([self.zip, "--derived", der])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out.getvalue())["nights"], 1)
        with mock.patch("sys.stderr", io.StringIO()):
            self.assertEqual(import_oura.main([os.path.join(self.tmp.name, "nope.zip"), "--derived", der]), 2)


if __name__ == "__main__":
    unittest.main()
