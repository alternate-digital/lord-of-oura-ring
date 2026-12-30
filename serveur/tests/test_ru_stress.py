"""Тесты ru.stress: дневной «стресс» по пульсу выше нормы покоя без движения."""
import json
import os
import sqlite3
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

import oura_core  # noqa: E402
from ru import stress  # noqa: E402
from ruenv import setUpModule, tearDownModule  # noqa: F401,E402

T0 = 1_788_400_800          # кратно 300 с
T1 = T0 + 3 * 3600


def derived(hr_min=55.0, hrv=40.0):
    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE baselines (metric TEXT PRIMARY KEY, mean REAL, sd REAL, median REAL,"
                " n INTEGER, updated_unix INTEGER)")
    if hr_min is not None:
        con.execute("INSERT INTO baselines VALUES ('hr_min', ?, 2, ?, 5, 0)", (hr_min, hr_min))
    if hrv is not None:
        con.execute("INSERT INTO baselines VALUES ('hrv_rmssd', ?, 5, ?, 5, 0)", (hrv, hrv))
    return con


def hr_minutes(high_from=None, high_min=0, base=60.0, high=90.0):
    hr = {}
    for m in range(T0, T1, 60):
        hr[m] = base
    if high_from is not None:
        for m in range(high_from, high_from + high_min * 60, 60):
            hr[m] = high
    return hr


def run(hr, act=None, con_d=None):
    with mock.patch.object(oura_core, "TimeAxis", lambda con: object()), \
         mock.patch.object(oura_core, "day_hr_minutes", lambda *a, **k: hr), \
         mock.patch.object(oura_core, "activity_minutes", lambda *a, **k: act or {}):
        return stress.stress_episodes(sqlite3.connect(":memory:"), con_d or derived(), T0, T1)


class StressTest(unittest.TestCase):
    def test_episode_found(self):
        start = T0 + 3600
        r = run(hr_minutes(start, 20))
        self.assertEqual(r["status"], "ok")
        self.assertEqual(len(r["episodes"]), 1)
        e = r["episodes"][0]
        self.assertEqual((e["start_unix"], e["end_unix"]), (start, start + 1200))
        self.assertEqual(e["hr_mean"], 90.0)
        self.assertEqual(e["hr_base"], 65.0)          # ночная норма hr_min 55 + 10
        self.assertIsNone(e["hrv"])
        self.assertEqual(e["hrv_base"], 40.0)

    def test_movement_excluded(self):
        start = T0 + 3600
        act = {m: {"met": 1.2, "steps": 30.0} for m in range(start, start + 1200, 60)}
        self.assertEqual(run(hr_minutes(start, 20), act)["episodes"], [])
        act = {m: {"met": 2.5, "steps": 0.0} for m in range(start, start + 1200, 60)}
        self.assertEqual(run(hr_minutes(start, 20), act)["episodes"], [])

    def test_short_ignored(self):
        r = run(hr_minutes(T0 + 3600, 10))
        self.assertEqual(r["status"], "ok")
        self.assertEqual(r["episodes"], [])

    def test_no_day_data(self):
        self.assertEqual(run({}), {"status": "no_day_data", "episodes": []})
        # пустая сырая база без таблиц — тоже «нет данных», без исключения
        r = stress.stress_episodes(sqlite3.connect(":memory:"), derived(), T0, T1)
        self.assertEqual(r["status"], "no_day_data")

    def test_no_baseline(self):
        r = run(hr_minutes(T0 + 3600, 20), con_d=derived(hr_min=None))
        self.assertEqual(r, {"status": "no_baseline", "episodes": []})

    def test_baseline_from_history(self):
        from ru.schema import ensure_ru_schema
        con = sqlite3.connect(":memory:")
        ensure_ru_schema(con)
        for i, v in enumerate((50.0, 52.0, 54.0)):
            con.execute("INSERT INTO hist_night (night, hr_min, hrv_avg) VALUES (?, ?, ?)", (f"2026-03-0{i + 1}", v, 30.0))
        r = run(hr_minutes(T0 + 3600, 20), con_d=con)
        self.assertEqual(r["status"], "ok")
        self.assertEqual(r["episodes"][0]["hr_base"], 62.0)
        self.assertEqual(r["episodes"][0]["hrv_base"], 30.0)

    def test_sparse_window_breaks_episode(self):
        # окно с < 3 минутами пульса не считается и разрывает эпизод
        start = T0 + 3600
        hr = hr_minutes(start, 25)   # окна 0,1 | дыра 2 | 3,4 → оба куска < 15 мин
        for m in range(start + 600, start + 900, 60):
            del hr[m]
        self.assertEqual(run(hr)["episodes"], [])


if __name__ == "__main__":
    unittest.main()


# --- stress_timeline: график стресса за день (Task 3) ---------------------------------------------

from ru import stress_calib  # noqa: E402
from ru.schema import ensure_ru_schema  # noqa: E402


def der_plain():
    con = sqlite3.connect(":memory:")
    ensure_ru_schema(con)
    return con


def flat_hr(base=70.0, jitter=True):
    """Ровный пульс с лёгким разбросом по окнам (±2), чтобы разброс dHR был не нулевой."""
    hr = {}
    for m in range(T0, T1, 60):
        w = (m - T0) // 300
        hr[m] = base + ((w % 5) - 2) * (1.0 if jitter else 0.0)
    return hr


def timeline(hr, act=None, rm=None, con_d=None):
    with mock.patch.object(oura_core, "TimeAxis", lambda con: object()), \
         mock.patch.object(oura_core, "day_hr_minutes", lambda *a, **k: hr), \
         mock.patch.object(oura_core, "activity_minutes", lambda *a, **k: act or {}), \
         mock.patch.object(stress, "ibi_windows", lambda *a, **k: rm or {}):
        return stress.stress_timeline(sqlite3.connect(":memory:"), con_d or der_plain(), T0, T1)


class TimelineTest(unittest.TestCase):
    def test_flat_day(self):
        r = timeline(flat_hr())
        self.assertEqual(r["status"], "ok")
        self.assertEqual(len(r["windows"]), 36)
        self.assertTrue(all(w["state"] == "ok" for w in r["windows"]))
        self.assertTrue(all(w["zone"] in (1, 2) for w in r["windows"]))
        self.assertEqual(r["minutes"]["stress"], 0)
        self.assertEqual(r["hrv_share"], 0)

    def test_stress_block(self):
        hr = flat_hr()
        hi = T0 + 3600
        for m in range(hi, hi + 1800, 60):
            hr[m] = 90.0
        r = timeline(hr)
        hot = [w for w in r["windows"] if hi <= w["t"] < hi + 1800]
        self.assertTrue(all(w["zone"] == 3 for w in hot))
        self.assertEqual(r["minutes"]["stress"], 30)

    def test_move_and_none(self):
        hr = flat_hr()
        for m in range(T0, T0 + 300, 60):
            del hr[m]
        act = {T0 + 600: {"steps": 120, "met": 1.5}}
        r = timeline(hr, act)
        w0, w1, w2 = r["windows"][:3]
        self.assertEqual((w0["state"], w0["s"]), ("none", None))
        self.assertEqual(w1["state"], "ok")
        self.assertEqual((w2["state"], w2["s"], w2["zone"]), ("move", None, None))
        self.assertEqual(r["minutes"]["none"], 5)

    def test_walk_without_hr_is_move(self):
        # 10.12 17:00–18:10: быстрая ходьба, кольцо пульс не мерило — это движение, а не «нет данных»
        hr = flat_hr()
        for m in range(T0, T0 + 600, 60):
            del hr[m]
        act = {T0: {"steps": 60, "met": 4.5}, T0 + 300: {"steps": 0, "met": 1.2}}
        r = timeline(hr, act)
        self.assertEqual([w["state"] for w in r["windows"][:2]], ["move", "none"])
        self.assertEqual((r["minutes"]["move"], r["minutes"]["none"]), (5, 5))

    def test_sparse_hr_and_light_activity_ok(self):
        # днём кольцо меряет пульс 1–3 мин из 5, шаги дробные и размазаны по минутам (07.12)
        hr = flat_hr()
        for m in range(T0 + 60, T0 + 300, 60):
            del hr[m]                                  # окно 0: одна минута пульса
        act = {T0 + 300: {"steps": 10.5, "met": 1.9}, T0 + 360: {"steps": 30, "met": 1.4},   # окно 1: 40 шагов
               T0 + 600: {"steps": 0, "met": 3.0},                                          # окно 2: MET 3
               T0 + 900: {"steps": 30, "met": 1.2}, T0 + 960: {"steps": 30, "met": 1.2}}    # окно 3: 60 шагов
        r = timeline(hr, act)
        st = [w["state"] for w in r["windows"][:4]]
        self.assertEqual(st, ["ok", "ok", "move", "move"])

    def test_hrv_raises_score(self):
        hr = flat_hr(jitter=True)
        rm = {T0 + i * 300: 40.0 + (i % 3) for i in range(36)}
        low_t = T0 + 20 * 300
        rm[low_t] = 20.0                              # RMSSD вдвое ниже медианы
        base = {w["t"]: w["s"] for w in timeline(hr)["windows"]}
        r = timeline(hr, rm=rm)
        w = next(w for w in r["windows"] if w["t"] == low_t)
        self.assertTrue(w["hrv"])
        self.assertGreater(w["s"], base[low_t])
        self.assertGreater(r["hrv_share"], 0.9)

    def test_no_day_data(self):
        hr = {m: 70.0 for m in range(T0, T0 + 5 * 300, 60)}
        self.assertEqual(timeline(hr)["status"], "no_day_data")
        self.assertEqual(timeline({})["status"], "no_day_data")

    def test_uses_calibration(self):
        con = der_plain()
        con.executemany("INSERT INTO stress_calib VALUES (?,?,?)", [(0, -1, -100), (1, 1, 100)])
        hr = flat_hr()
        hi = T0 + 3600
        for m in range(hi, hi + 300, 60):
            hr[m] = 75.0
        r = timeline(hr, con_d=con)
        w = next(w for w in r["windows"] if w["t"] == hi)
        self.assertEqual(w["s"], 100)


class DayStartTest(unittest.TestCase):
    def test_default_six(self):
        con = der_plain()
        self.assertEqual(stress.day_start(con, "2026-12-07"), 1796612400)   # 06:00 МСК

    def test_from_night(self):
        con = der_plain()
        con.execute("CREATE TABLE sleep_scores (night TEXT PRIMARY KEY, end_unix INTEGER, stop_unix INTEGER)")
        con.execute("INSERT INTO sleep_scores VALUES ('2026-12-06', 1796619000, 1796619000)")
        self.assertEqual(stress.day_start(con, "2026-12-07"), 1796619000)


class DayEndTest(unittest.TestCase):
    """Конец дня стресса — начало следующей ночи (вечер после полуночи — тоже этот день)."""
    def der(self, rows):
        con = sqlite3.connect(":memory:")
        con.execute("CREATE TABLE sleep_scores (night TEXT PRIMARY KEY, start_unix INTEGER,"
                    " end_unix INTEGER, stop_unix INTEGER)")
        con.executemany("INSERT INTO sleep_scores VALUES (?,?,?,?)", rows)
        return con

    def test_next_night_after_midnight(self):
        wake = stress._msk_unix("2026-12-11", 9) + 50 * 60
        bed = stress._msk_unix("2026-12-12", 0) + 51 * 60          # отбой 00:51 МСК 12.12
        con = self.der([("2026-12-11", wake - 8 * 3600, wake, wake),
                        ("2026-12-12", bed, bed + 9 * 3600, bed + 9 * 3600)])
        self.assertEqual(stress.day_start(con, "2026-12-11"), wake)
        self.assertEqual(stress.day_end(con, "2026-12-11", wake, bed + 86400), bed)
        self.assertEqual(stress.day_end(con, "2026-12-11", wake, bed - 60), bed - 60)   # сейчас раньше отбоя

    def test_no_next_night(self):
        t0 = stress._msk_unix("2026-12-11", 9)
        con = self.der([("2026-12-11", t0 - 8 * 3600, t0, t0)])
        six = stress._msk_unix("2026-12-12", stress.DAY_START_H)
        self.assertEqual(stress.day_end(con, "2026-12-11", t0, six + 86400), six)
        self.assertEqual(stress.day_end(con, "2026-12-11", t0, t0 + 3600), t0 + 3600)

    def test_no_table(self):
        con = sqlite3.connect(":memory:")
        t0 = stress._msk_unix("2026-12-11", 6)
        six = stress._msk_unix("2026-12-12", 6)
        self.assertEqual(stress.day_end(con, "2026-12-11", t0, six + 10), six)


class IbiWindowsTest(unittest.TestCase):
    def raw(self, events):
        con = sqlite3.connect(":memory:")
        con.execute("CREATE TABLE events (ring_timestamp INTEGER, captured_unix INTEGER, tag INTEGER,"
                    " decoded_json TEXT)")
        for i, j in enumerate(events):
            con.execute("INSERT INTO events VALUES (?,?,?,?)", (i * 50, T0 + i * 5, 128, json.dumps(j)))
        return con

    def axis(self):
        class A:
            def to_ds(self, t):
                return (t - T0) * 10

            def __call__(self, rt, cap=None):
                return T0 + rt // 10
        return A()

    def test_rmssd_window(self):
        ev = [{"ibi_ms": [800, 820, 800, 820, 800, 820, 800], "quality": [1] * 7}] * 4   # 24 разности
        r = stress.ibi_windows(self.raw(ev), self.axis(), T0, T0 + 600)
        self.assertEqual(list(r), [T0])
        self.assertAlmostEqual(r[T0], 20.0)

    def test_quality_and_too_few(self):
        ev = [{"ibi_ms": [800, 820, 800, 820, 800, 820, 800], "quality": [1, 1, 1, 0, 1, 1, 1]}] * 4
        self.assertEqual(stress.ibi_windows(self.raw(ev), self.axis(), T0, T0 + 600), {})   # 16 разностей
