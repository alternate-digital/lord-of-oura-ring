"""Pas : deux bins d'activity_information dans la même minute se cumulent.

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

T0 = datetime(2026, 9, 1, 12, 0).timestamp()


class StepsOverlapTest(unittest.TestCase):
    def test_same_minute_bins_are_summed(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = os.path.join(tmp.name, "oura.db")
        ring = synth.Ring(path, T0)
        ring.time_syncs(T0 + 60, T0 + 6 * 3600, noise=0)
        e1 = T0 + 3600 + 30                     # fin du 1er événement (milieu de minute)
        e2 = e1 + 120                           # son 1er bin retombe dans le dernier bin du 1er
        ring.ev(80, "activity_information", ring.rt(e1), {"state": 90, "met": [2.0, 2.0, 2.0]})
        ring.ev(80, "activity_information", ring.rt(e2), {"state": 60, "met": [3.0, 3.0, 3.0]})
        ring.close()
        con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        axis = oc.TimeAxis(con)
        out = oc.activity_minutes(con, axis, T0, T0 + 3 * 3600)
        self.assertEqual(len(out), 5)           # 6 bins, 1 minute commune
        self.assertAlmostEqual(sum(d["steps"] for d in out.values()), 150.0, places=6)
        common = [d for d in out.values() if abs(d["steps"] - (30.0 + 20.0)) < 1e-6]
        self.assertEqual(len(common), 1)
        self.assertEqual(common[0]["met"], 3.0)  # MET du dernier bin
        self.assertEqual(sum(1 for d in out.values() if d["met"] == 2.0), 2)
        con.close()


if __name__ == "__main__":
    unittest.main()
