"""Pas : estimés à partir du MET minute par minute, calibrés sur l'export Oura
(190 jours, pas du jour d'Oura contre MET minute) ; l'en-tête « state » n'est pas
un compteur de pas (bug du 08.12 : 4 300 « pas » un jour presque sans marche).

    cd serveur && python3 -m unittest discover -s tests -v
"""
import os
import sqlite3
import sys
import tempfile
import unittest
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

import oura_core as oc  # noqa: E402
import synth  # noqa: E402
from ruenv import setUpModule, tearDownModule  # noqa: F401,E402

T0 = datetime(2026, 9, 1, 12, 0).timestamp()


def _minutes(events):
    """events : [(fin unix, state, met[])] → activity_minutes sur 3 h."""
    tmp = tempfile.TemporaryDirectory()
    path = os.path.join(tmp.name, "oura.db")
    ring = synth.Ring(path, T0)
    ring.time_syncs(T0 + 60, T0 + 6 * 3600, noise=0)
    for end, state, met in events:
        ring.ev(80, "activity_information", ring.rt(end), {"state": state, "met": met})
    ring.close()
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        return oc.activity_minutes(con, oc.TimeAxis(con), T0, T0 + 3 * 3600)
    finally:
        con.close()
        tmp.cleanup()


class StepsPerMinuteTest(unittest.TestCase):
    def test_bands(self):
        self.assertEqual(oc.steps_per_minute(None), 0.0)
        self.assertEqual(oc.steps_per_minute(1.0), 0.0)
        self.assertEqual(oc.steps_per_minute(1.99), 0.0)
        self.assertEqual(oc.steps_per_minute(2.0), oc.STEPS_PER_MIN_LIGHT)
        self.assertEqual(oc.steps_per_minute(3.9), oc.STEPS_PER_MIN_LIGHT)
        self.assertEqual(oc.steps_per_minute(4.0), oc.STEPS_PER_MIN_BRISK)
        self.assertEqual(oc.steps_per_minute(9.0), oc.STEPS_PER_MIN_BRISK)
        self.assertEqual((oc.STEPS_PER_MIN_LIGHT, oc.STEPS_PER_MIN_BRISK), (35.0, 72.0))


class StepsFromMetTest(unittest.TestCase):
    def test_steps_follow_met_not_state(self):
        e = T0 + 3600 + 30
        a = _minutes([(e, 200, [1.5, 2.0, 3.0, 4.0, 6.0])])
        b = _minutes([(e, 0, [1.5, 2.0, 3.0, 4.0, 6.0])])
        self.assertAlmostEqual(sum(d["steps"] for d in a.values()), 35 + 35 + 72 + 72, places=6)
        self.assertEqual(sorted(d["steps"] for d in a.values()), sorted(d["steps"] for d in b.values()))

    def test_short_light_events_give_no_steps(self):
        # bug 08.12 : beaucoup d'événements de 2 min, state ≈ 60, MET < 2 → 0 pas, pas 60 × n
        ev = [(T0 + 3600 + i * 120 + 30, 60, [1.8, 1.7]) for i in range(30)]
        out = _minutes(ev)
        self.assertGreater(len(out), 50)
        self.assertEqual(sum(d["steps"] for d in out.values()), 0.0)

    def test_same_minute_counted_once(self):
        e1 = T0 + 3600 + 30                     # fin du 1er événement (milieu de minute)
        e2 = e1 + 120                           # son 1er bin retombe dans le dernier bin du 1er
        out = _minutes([(e1, 90, [2.0, 2.0, 2.0]), (e2, 60, [3.0, 3.0, 3.0])])
        self.assertEqual(len(out), 5)           # 6 bins, 1 minute commune
        self.assertAlmostEqual(sum(d["steps"] for d in out.values()), 5 * 35.0, places=6)
        self.assertEqual(sum(1 for d in out.values() if d["met"] == 3.0), 3)  # MET du dernier bin
        self.assertEqual(sum(1 for d in out.values() if d["met"] == 2.0), 2)


class WalkingOnlyTest(unittest.TestCase):
    """Фильтр серий (дизайн 08.12): одиночная минута — 0; серия 2–4 минуты —
    движение по дому, HOUSE_STEPS_PER_MIN в минуту; серия ≥ WALK_LONG_MIN — ходьба как есть."""

    def series(self, n, v=35.0, start=0):
        return {start + i * 60: v for i in range(n)}

    def test_single_minute_spike_is_zero(self):
        self.assertEqual(oc.walking_only({0: 35.0}), {0: 0.0})

    def test_short_run_counts_house_cadence(self):
        self.assertEqual(oc.HOUSE_STEPS_PER_MIN, 12.0)
        self.assertEqual(oc.WALK_LONG_MIN, 5)
        self.assertEqual(oc.walking_only({0: 35.0, 60: 72.0}), {0: 12.0, 60: 12.0})
        self.assertEqual(oc.walking_only(self.series(4, 72.0)), self.series(4, 12.0))

    def test_long_run_kept(self):
        self.assertEqual(oc.walking_only(self.series(5)), self.series(5))

    def test_gap_breaks_run(self):
        self.assertEqual(oc.walking_only({0: 35.0, 120: 35.0}), {0: 0.0, 120: 0.0})

    def test_zero_minute_breaks_run(self):
        self.assertEqual(oc.walking_only({0: 35.0, 60: 0.0, 120: 35.0}), {0: 0.0, 60: 0.0, 120: 0.0})

    def test_mixed(self):
        raw = {0: 35.0, 60: 0.0, 120: 35.0, 180: 35.0, 240: 72.0, 300: 0.0, 360: 72.0}
        raw.update(self.series(6, 72.0, start=420))
        got = oc.walking_only(raw)
        want = {0: 0.0, 60: 0.0, 120: 12.0, 180: 12.0, 240: 12.0, 300: 0.0}
        want.update(self.series(7, 72.0, start=360))                 # 360 примыкает к серии 420–720
        self.assertEqual(got, want)

    def test_walk_kinds(self):
        raw = {0: 35.0, 120: 35.0, 180: 35.0}
        raw.update(self.series(5, start=600))
        k = oc.walk_kinds(raw)
        self.assertEqual((k[0], k[120], k[180]), (None, "house", "house"))
        self.assertTrue(all(k[600 + i * 60] == "walk" for i in range(5)))


class GridStepsFilteredTest(unittest.TestCase):
    def test_grid_keeps_raw_and_filters_steps(self):
        tmp = tempfile.TemporaryDirectory()
        path = os.path.join(tmp.name, "oura.db")
        ring = synth.Ring(path, T0)
        ring.time_syncs(T0 + 60, T0 + 6 * 3600, noise=0)
        e = T0 + 3600 + 30
        ring.ev(80, "activity_information", ring.rt(e), {"state": 0, "met": [1.5, 3.0, 1.5, 3.0, 3.0]})
        ring.close()
        con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        try:
            g = oc.activity_grid(con, oc.TimeAxis(con), T0, T0 + 3 * 3600)
        finally:
            con.close()
            tmp.cleanup()
        self.assertAlmostEqual(sum(x["steps_raw"] for x in g.values()), 3 * 35.0)
        self.assertAlmostEqual(sum(x["steps"] for x in g.values()), 2 * oc.HOUSE_STEPS_PER_MIN)
        self.assertFalse(any(x["walk"] for x in g.values()))     # 2 минуты — не прогулка


class MergePhoneStepsTest(unittest.TestCase):
    """Б: шаги телефона заменяют оценку кольца в своих минутах."""

    def grid(self, raw):
        return {m: {"steps": 0.0, "steps_raw": float(v)} for m, v in raw.items()}

    def test_even_split_when_ring_saw_nothing(self):
        g = self.grid({m * 60: 0 for m in range(10)})
        self.assertEqual(oc.merge_phone_steps(g, [(0, 600, 100)]), 100)
        for m in range(10):
            self.assertAlmostEqual(g[m * 60]["steps"], 10.0)

    def test_proportional_to_ring_raw(self):
        g = self.grid({0: 35, 60: 72, 120: 0})
        oc.merge_phone_steps(g, [(0, 180, 214)])
        self.assertAlmostEqual(g[0]["steps"], 214 * 35 / 107)
        self.assertAlmostEqual(g[60]["steps"], 214 * 72 / 107)
        self.assertAlmostEqual(g[120]["steps"], 0.0)

    def test_small_interval_keeps_ring(self):
        g = self.grid({0: 35, 60: 35})
        g[0]["steps"] = g[60]["steps"] = 35.0
        self.assertEqual(oc.merge_phone_steps(g, [(0, 120, 19)]), 0)
        self.assertEqual(g[0]["steps"], 35.0)

    def test_interval_half_outside_grid(self):
        g = self.grid({m * 60: 0 for m in range(5)})          # минуты 0..240
        n = oc.merge_phone_steps(g, [(-300, 300, 200)])        # 10 мин, 5 из них в сетке
        self.assertEqual(n, 100)
        self.assertAlmostEqual(sum(x["steps"] for x in g.values()), 100.0)

    def test_phone_zero_overrides_ring(self):
        g = self.grid({0: 35, 60: 35})
        g[0]["steps"] = g[60]["steps"] = 35.0
        # телефон в кармане насчитал мало, но ≥ порога — верим телефону
        oc.merge_phone_steps(g, [(0, 120, 20)])
        self.assertAlmostEqual(sum(x["steps"] for x in g.values()), 20.0)

class DerivePhoneStepsTest(unittest.TestCase):
    """Б: phone_steps в derived.db → activity_daily.steps_phone и шаги дня."""

    def test_steps_phone_column(self):
        import derive_night as dn
        from ru.schema import ensure_ru_schema
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        raw, der = os.path.join(tmp.name, "oura.db"), os.path.join(tmp.name, "derived.db")
        synth.build(raw, nights=2)
        day = "2026-09-02"
        t0, _ = oc.activity_day_bounds(day)
        d = sqlite3.connect(der)
        dn.ensure_schema(d)
        ensure_ru_schema(d)
        d.execute("INSERT INTO phone_steps VALUES (?, ?, ?)", (t0 + 8 * 3600, t0 + 8 * 3600 + 600, 900))
        d.commit()
        d.close()
        dn.run(raw, der, recompute_all=True, log=lambda *_: None)
        d = sqlite3.connect(der)
        try:
            base = d.execute("SELECT steps, steps_phone FROM activity_daily WHERE day=?", (day,)).fetchone()
            other = d.execute("SELECT steps_phone FROM activity_daily WHERE day='2026-09-01'").fetchone()
        finally:
            d.close()
        self.assertEqual(base[1], 900)
        self.assertGreaterEqual(base[0], 900)
        self.assertIn(other[0], (0, None))

    def _day(self, day, phone, calib_prev=(0.0, 0.0)):
        """compute_activity_day на синтетической сетке: прогулка кольца 600–628 мин
        (50/мин = 1450) под телефоном и 700–709 (50/мин = 500) без телефона."""
        import derive_night as dn
        from unittest import mock
        t0, _ = oc.activity_day_bounds(day)

        def grid(*_a, **_k):
            g = {}
            for i in range(1440):
                s = 50.0 if 600 <= i < 629 or 700 <= i < 710 else 0.0
                g[t0 + i * 60] = {"state": "éveil", "met": 1.2, "steps": s, "steps_raw": s, "motion": 0,
                                  "walk": s > 0}
            for i in (800, 801, 802):                             # дома 3 минуты: k не умножает
                g[t0 + i * 60].update(steps=12.0, steps_raw=35.0)
            return g
        with mock.patch.object(oc, "activity_grid", grid), \
                mock.patch.object(oc, "day_hr_minutes", lambda *_a: {}):
            return dn.compute_activity_day(None, lambda x: x, day, [], [], [], 70.0, now=t0 + 2 * 86400,
                                           phone=phone, calib_prev=calib_prev)

    def test_derive_steps_k(self):
        day = "2026-12-08"
        t0, _ = oc.activity_day_bounds(day)
        a = self._day(day, [(t0 + 600 * 60, t0 + 629 * 60, 2564)])
        k = 2564 / 1450
        self.assertAlmostEqual(a["steps_k"], round(k, 3))
        self.assertEqual((a["calib_phone"], a["calib_ring"]), (2564, 1450))
        self.assertEqual(a["steps"], round(2564 + 500 * k + 36))
        # следующий день без телефона берёт k из прошлых дней
        b = self._day("2026-12-09", [], calib_prev=(2564.0, 1450.0))
        self.assertAlmostEqual(b["steps_k"], round(k, 3))
        self.assertEqual((b["calib_phone"], b["calib_ring"]), (0, 0))
        self.assertEqual(b["steps"], round(1950 * k + 36))
        # без истории и без телефона — k = 1, шаги кольца как есть
        c = self._day("2026-12-09", [])
        self.assertEqual((c["steps_k"], c["steps"]), (1.0, 1986))

    def test_calib_window(self):
        import derive_night as dn
        hist = {"2026-12-01": (5000, 1000), "2026-12-02": (2000, 1000), "2026-12-05": (None, None),
                "2026-12-07": (1000, 500), "2026-12-08": (9000, 100)}
        # окно 6 прошлых дней 02.12–07.12; 01.12 и сам день не входят, NULL → 0
        self.assertEqual(dn.calib_window(hist, "2026-12-08"), (3000.0, 1500.0))
        self.assertEqual(dn.calib_window({}, "2026-12-08"), (0.0, 0.0))


class CalibTest(unittest.TestCase):
    """Автокалибровка: пары телефон/кольцо, множитель k, применение вне телефона."""

    def grid(self, n, ring_per_min):
        return {m * 60: {"steps": float(ring_per_min), "steps_raw": float(ring_per_min), "walk": True}
                for m in range(n)}

    def test_pairs_basic(self):
        g = self.grid(10, 20)                                     # кольцо 200 за 10 мин
        self.assertEqual(oc.calib_pairs(g, [(0, 600, 300)]), (300.0, 200.0))

    def test_pairs_filters(self):
        self.assertEqual(oc.calib_pairs(self.grid(10, 20), [(0, 600, 299)]), (0.0, 0.0))
        self.assertEqual(oc.calib_pairs(self.grid(10, 9.9), [(0, 600, 300)]), (0.0, 0.0))
        self.assertEqual(oc.calib_pairs(self.grid(10, 20), [(0, 600, 621)]), (0.0, 0.0))   # 3,1
        self.assertEqual(oc.calib_pairs(self.grid(10, 70), [(0, 600, 343)]), (0.0, 0.0))   # 0,49
        g = self.grid(12 * 60 + 2, 1)
        self.assertEqual(oc.calib_pairs(g, [(0, 12 * 3600 + 1, 1000)]), (0.0, 0.0))
        self.assertEqual(oc.calib_pairs(self.grid(10, 20), [(600, 600, 300)]), (0.0, 0.0))

    def test_pairs_partial_interval(self):
        g = self.grid(10, 30)                                     # минуты 0..540
        ph, ring = oc.calib_pairs(g, [(-600, 600, 800)])          # 20 мин, 10 внутри
        self.assertAlmostEqual(ph, 400.0)
        self.assertAlmostEqual(ring, 300.0)

    def test_pairs_sum(self):
        g = self.grid(30, 20)
        self.assertEqual(oc.calib_pairs(g, [(0, 600, 300), (600, 1200, 320), (1200, 1800, 10)]),
                         (620.0, 400.0))

    def test_k(self):
        self.assertAlmostEqual(oc.steps_k(1000, 625), 1.6)
        self.assertEqual(oc.steps_k(999, 100), 1.0)
        self.assertEqual(oc.steps_k(700, 1000), 1.0)               # Σ телефон < 1000
        self.assertEqual(oc.steps_k(1000, 2000), 0.7)
        self.assertEqual(oc.steps_k(1000, 0), 1.0)

    def test_apply_k_skips_phone_minutes(self):
        g = self.grid(4, 10)
        oc.merge_phone_steps(g, [(0, 120, 50), (120, 180, 5)])    # 5 шагов < порога — минута кольца
        self.assertTrue(g[0].get("phone") and g[60].get("phone"))
        self.assertFalse(g[120].get("phone"))
        oc.apply_steps_k(g, 1.5)
        self.assertAlmostEqual(g[0]["steps"] + g[60]["steps"], 50.0)
        self.assertAlmostEqual(g[120]["steps"], 15.0)
        self.assertAlmostEqual(g[180]["steps"], 15.0)

    def test_apply_k_skips_house_minutes(self):
        g = self.grid(3, 12)
        g[60]["walk"] = False                                     # движение по дому
        oc.apply_steps_k(g, 1.5)
        self.assertEqual([g[m]["steps"] for m in (0, 60, 120)], [18.0, 12.0, 18.0])

    def test_ring_k_label(self):
        self.assertEqual(oc.ring_k_label(1.6), " (кольцо ×1,6)")
        self.assertEqual(oc.ring_k_label(1.04), "")
        self.assertEqual(oc.ring_k_label(0.96), "")
        self.assertEqual(oc.ring_k_label(None), "")
        self.assertEqual(oc.ring_k_label(0.7), " (кольцо ×0,7)")


class PhoneKTest(unittest.TestCase):
    """Множитель телефона по эталонной прогулке."""

    def test_phone_in(self):
        ph = [(0, 600, 300), (600, 1200, 100), (1800, 2400, 50)]
        self.assertAlmostEqual(oc.phone_in(ph, 0, 1200), 400.0)
        self.assertAlmostEqual(oc.phone_in(ph, 300, 900), 200.0)
        self.assertAlmostEqual(oc.phone_in(ph, 1200, 1800), 0.0)
        self.assertAlmostEqual(oc.phone_in([(0, 0, 50)], 0, 10), 0.0)

    def test_phone_k_from_walk(self):
        walk = [(100, 1640, 2400)]
        self.assertAlmostEqual(oc.phone_k_from_walk(walk, 100, 1640, 2800), 2800 / 2400)
        self.assertIsNone(oc.phone_k_from_walk([(0, 600, 250)], 0, 600, 300))
        self.assertIsNone(oc.phone_k_from_walk([(0, 600, 1000)], 0, 600, 2000))
        self.assertIsNone(oc.phone_k_from_walk([(0, 600, 1000)], 0, 600, 700))

    def test_scale_phone(self):
        self.assertEqual(oc.scale_phone([(0, 60, 100), (60, 120, 10)], 1.5), [(0, 60, 150.0), (60, 120, 15.0)])
        self.assertEqual(oc.scale_phone([(0, 60, 100)], 1.0), [(0, 60, 100)])

    def test_k_upper_clamp(self):
        self.assertEqual(oc.steps_k(3000, 1000), 2.5)
        self.assertAlmostEqual(oc.steps_k(2000, 1000), 2.0)

    def _db(self):
        from ru.schema import ensure_ru_schema
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = os.path.join(tmp.name, "derived.db")
        d = sqlite3.connect(path)
        ensure_ru_schema(d)
        d.execute("INSERT INTO phone_steps VALUES (?, ?, ?)", (1799575200, 1799576740, 2400))
        d.commit()
        d.close()
        return path

    def test_steps_from_distance(self):
        # шаг ≈ 0,415 роста (верны метры и рост, шаги карт — нет)
        self.assertEqual(oc.steps_from_distance(2000, 180), 2677)
        self.assertEqual(oc.steps_from_distance(830, 200), 1000)

    def test_steps_calib_cli(self):
        from ru import steps_calib as sc
        path = self._db()
        t0, t1 = "2027-01-10T10:00:00+00:00", "2027-01-10T10:25:40+00:00"
        self.assertEqual(sc.main(["--db", path, "set", t0, t1, "--meters", "2000", "--height", "180"]), 0)
        d = sqlite3.connect(path)
        row = d.execute("SELECT phone_k, ref_steps, phone_steps, meters, height_cm"
                        " FROM steps_calib WHERE id=1").fetchone()
        d.close()
        self.assertAlmostEqual(row[0], 2677 / 2400, places=3)
        self.assertEqual(row[1:], (2677, 2400, 2000, 180))
        self.assertEqual(sc.main(["--db", path, "show"]), 0)
        self.assertEqual(sc.main(["--db", path, "set", t0, t1, "--steps", "2800"]), 0)
        d = sqlite3.connect(path)
        self.assertEqual(d.execute("SELECT ref_steps, meters FROM steps_calib").fetchone(), (2800, None))
        d.close()
        self.assertEqual(sc.main(["--db", path, "set", t0, t1, "--steps", "9000"]), 2)   # вне 0,8…1,5
        self.assertEqual(sc.main(["--db", path, "set", t0, t1, "--meters", "2000"]), 2)  # нет роста
        self.assertEqual(sc.main(["--db", path, "set", "2027-01-10T10:00:00", t1, "--steps", "2800"]), 2)

    def test_read_phone_k(self):
        import derive_night as dn
        d = sqlite3.connect(":memory:")
        self.assertEqual(dn.read_phone_k(d), 1.0)
        d.execute("CREATE TABLE steps_calib (id INTEGER PRIMARY KEY, phone_k REAL)")
        self.assertEqual(dn.read_phone_k(d), 1.0)
        d.execute("INSERT INTO steps_calib VALUES (1, 1.16)")
        self.assertAlmostEqual(dn.read_phone_k(d), 1.16)


if __name__ == "__main__":
    unittest.main()
