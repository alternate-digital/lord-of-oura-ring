"""Clôture de nuit : les signes d'éveil ne comptent que hors du mode sommeil.

    cd serveur && python3 -m unittest discover -s tests -v
"""
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

import derive_night as dn  # noqa: E402
import oura_core as oc  # noqa: E402
import synth  # noqa: E402

BED = datetime(2026, 9, 1, 23, 30).timestamp()
WAKE = BED + 7.5 * 3600


def build(path, stale_end=None, hr_from=None, n_hr=15):
    """Une nuit BED→WAKE ; `stale_end` : fenêtre bedtime_period périmée qui finit
    plus tôt ; `hr_from` : n_hr mesures de FC de jour (tag 128), une par minute."""
    ring = synth.Ring(path, BED - 6 * 3600)
    ring.time_syncs(BED - 6 * 3600 + 60, WAKE + 6 * 3600)
    ring.night(BED, WAKE)
    if stale_end is not None:
        ring.con.execute("UPDATE events SET decoded_json=? WHERE tag=118",
                         (json.dumps({"bedtime_start_ds": ring.rt(BED),
                                      "bedtime_end_ds": ring.rt(stale_end)}),))
    if hr_from is not None:
        for k in range(n_hr):
            ring.ev(128, "green_ibi_quality_event", ring.rt(hr_from + 60 * k), {"hr_bpm": [60]})
    ring.close()
    return ring


class ClosureTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.raw = os.path.join(self.tmp.name, "oura.db")

    def tearDown(self):
        self.tmp.cleanup()

    def closed(self, now):
        con = sqlite3.connect(f"file:{self.raw}?mode=ro", uri=True)
        axis = oc.TimeAxis(con)
        night = oc.load_nights(con, axis)[-1]
        res = dn.night_closed(con, axis, night, now)
        con.close()
        return night, res

    def test_day_hr_during_sleep_mode_is_not_waking(self):
        stale = WAKE - 2 * 3600
        build(self.raw, stale_end=stale, hr_from=stale + 600)
        night, (ok, why) = self.closed(stale + 50 * 60)
        self.assertAlmostEqual(night["end_unix"], stale, delta=120)
        self.assertFalse(ok, why)

    def test_day_hr_after_sleep_mode_closes(self):
        build(self.raw, hr_from=WAKE + 600)
        night, (ok, why) = self.closed(WAKE + 40 * 60)
        self.assertTrue(ok)
        self.assertEqual(why, "FC de jour reprise")


if __name__ == "__main__":
    unittest.main()
