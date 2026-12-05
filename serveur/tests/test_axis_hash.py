"""input_hash voit l'axe horaire : de nouvelles ancres time_sync, même hors de la
plage lue par la nuit (±1 h), déclenchent son recalcul, et le résultat est celui
d'un recalcul complet.

    cd serveur && python3 -m unittest discover -s tests -v
"""
import json
import os
import sqlite3
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

import derive_night as dn  # noqa: E402
import synth  # noqa: E402

DROP = ("ts", "brief_hash")


def table(path, sql, drop=DROP):
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    out = [{k: r[k] for k in r.keys() if k not in drop} for r in con.execute(sql)]
    con.close()
    return out


class AxisHashTest(unittest.TestCase):
    def test_new_anchors_outside_window_recompute_night(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        raw = os.path.join(tmp.name, "oura.db")
        inc = os.path.join(tmp.name, "inc.db")
        full = os.path.join(tmp.name, "full.db")
        ring = synth.build(raw, nights=5)
        quiet = lambda *_: None  # noqa: E731
        dn.run(raw, inc, recompute_all=True, log=quiet)
        before = table(inc, "SELECT * FROM sleep_scores ORDER BY night")

        last_end = before[-1]["stop_unix"]
        con = sqlite3.connect(raw)
        nxt = con.execute("SELECT MAX(id) FROM events").fetchone()[0]
        for k in range(8):                      # 8 ancres entre fin + 2 h et fin + 20 h
            t = last_end + 2 * 3600 + k * (18 * 3600 / 7)
            nxt += 1
            con.execute("INSERT INTO events (serial, tag, name, ring_timestamp, body, decoded_json,"
                        " captured_unix) VALUES (?,?,?,?,?,?,?)",
                        (synth.SERIAL, 66, "time_sync", ring.rt(t), nxt.to_bytes(4, "little"),
                         json.dumps({"unix_time": int(t + 300)}), int(t + 60)))
        con.commit()
        con.close()

        logs = []
        dn.run(raw, inc, log=logs.append)
        self.assertTrue(any("— score" in x for x in logs), logs)
        dn.run(raw, full, recompute_all=True, log=quiet)

        for sql in ("SELECT * FROM sleep_scores ORDER BY night",
                    "SELECT * FROM night_staging ORDER BY night, epoch",
                    "SELECT * FROM night_series ORDER BY night, t",
                    "SELECT * FROM activity_daily ORDER BY day"):
            self.assertEqual(table(inc, sql), table(full, sql), sql)
        after = table(inc, "SELECT * FROM sleep_scores ORDER BY night")
        self.assertNotEqual(after[-1]["stop_unix"], before[-1]["stop_unix"])

    def test_unchanged_inputs_are_skipped(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        raw = os.path.join(tmp.name, "oura.db")
        der = os.path.join(tmp.name, "derived.db")
        synth.build(raw, nights=3)
        dn.run(raw, der, recompute_all=True, log=lambda *_: None)
        logs = []
        dn.run(raw, der, log=logs.append)
        self.assertFalse(any("— score" in x for x in logs), logs)


if __name__ == "__main__":
    unittest.main()
