"""Пульс тренировки (EXERCISE_HR): события 0x73 ehr_trace → пульс по минутам,
дополняет дневной пульс (тег 128) там, где его нет."""
import json
import sqlite3
import unittest

import oura_core as oc

BASE = 1_796_899_980  # unix при ring_timestamp 0, кратно минуте


class Axis:
    def __call__(self, rt, cap):
        return BASE + rt / 10.0

    def to_ds(self, t):
        return int((t - BASE) * 10)


def db():
    con = sqlite3.connect(":memory:")
    con.execute("CREATE TABLE events (id INTEGER PRIMARY KEY, serial TEXT, tag INTEGER,"
                " name TEXT, ring_timestamp INTEGER, body BLOB, decoded_json TEXT,"
                " captured_unix INTEGER)")
    return con


def put(con, tag, rt, body=b"", dj=None):
    con.execute("INSERT INTO events (serial, tag, name, ring_timestamp, body, decoded_json,"
                " captured_unix) VALUES ('', ?, '', ?, ?, ?, ?)",
                (tag, rt, body, json.dumps(dj) if dj else None, BASE + rt // 10))


def trace(counter, kind, *triples):
    return bytes([counter, kind] + [b for t in triples for b in t])


class DecodeEhrTrace(unittest.TestCase):
    def test_open_oura_samples(self):
        v = oc.decode_ehr_trace(bytes.fromhex("0000585805464604343403646E02"))
        self.assertEqual(v["trace"], "acm")
        self.assertEqual(v["peaks"][0], (88, 88, 5))
        self.assertEqual(len(v["peaks"]), 4)
        v = oc.decode_ehr_trace(bytes.fromhex("02013C42054B5004787D03505C01"))
        self.assertEqual(v["trace"], "ppg")
        self.assertEqual(v["peaks"][3], (80, 92, 1))

    def test_bad_length(self):
        self.assertIsNone(oc.decode_ehr_trace(bytes([0, 0, 1, 2])))
        self.assertIsNone(oc.decode_ehr_trace(b""))


class EhrHrMinutes(unittest.TestCase):
    def test_top_ppg_peak_per_minute(self):
        con = db()
        # минута 0: три группы по 12 с, верхний пик PPG ~ 120/124 → 122
        for i, rt in enumerate((0, 120, 240)):
            put(con, oc.T_EHR_TRACE, rt, trace(i * 4, 0, (60, 60, 9), (40, 40, 2)))
            put(con, oc.T_EHR_TRACE, rt + 1, trace(i * 4 + 2, 1, (120, 124, 8), (60, 60, 3)))
        got = oc.ehr_hr_minutes(con, Axis(), BASE, BASE + 120)
        self.assertEqual(got, {BASE: 122})

    def test_skips_peak_at_motion_cadence(self):
        con = db()
        # верхний пик PPG совпал с шагом (ACM 150) → берём следующий, 131
        for i, rt in enumerate((0, 120)):
            put(con, oc.T_EHR_TRACE, rt, trace(i * 4, 0, (150, 150, 9)))
            put(con, oc.T_EHR_TRACE, rt + 1, trace(i * 4 + 2, 1, (151, 149, 9), (130, 132, 5)))
        self.assertEqual(oc.ehr_hr_minutes(con, Axis(), BASE, BASE + 60), {BASE: 131})

    def test_needs_two_estimates_and_sane_range(self):
        con = db()
        put(con, oc.T_EHR_TRACE, 0, trace(0, 1, (120, 120, 8)))          # одна оценка
        put(con, oc.T_EHR_TRACE, 700, trace(1, 1, (250, 250, 8)))        # вне 30–200
        put(con, oc.T_EHR_TRACE, 820, trace(2, 1, (250, 250, 8)))
        self.assertEqual(oc.ehr_hr_minutes(con, Axis(), BASE, BASE + 180), {})


class DayHrMinutesWithEhr(unittest.TestCase):
    def test_green_first_ehr_fills_gaps(self):
        con = db()
        put(con, oc.T_GREEN_IBI, 0, b"\x00", {"hr_bpm": [70, 71, 72, 70, 71]})
        for rt in (0, 120, 600, 720):   # EHR в минуте 0 и в минуте 1
            put(con, oc.T_EHR_TRACE, rt, trace(0, 1, (140, 140, 8)))
        got = oc.day_hr_minutes(con, Axis(), BASE, BASE + 120)
        self.assertEqual(got, {BASE: 71, BASE + 60: 140})


if __name__ == "__main__":
    unittest.main()
