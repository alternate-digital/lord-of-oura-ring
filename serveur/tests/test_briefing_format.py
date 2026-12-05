"""Résumé : durées en h/min dans la comparaison aux références, durées
impossibles refusées par le garde-fou.

    cd serveur && python3 -m unittest discover -s tests -v
"""
import json
import os
import re
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

import derive_night as dn  # noqa: E402
from test_derive import Base  # noqa: E402


def keys(o):
    if isinstance(o, dict):
        for k, v in o.items():
            yield k
            yield from keys(v)
    elif isinstance(o, list):
        for x in o:
            yield from keys(x)


class BriefingFormatTest(Base):
    sick_last = False

    def ctx(self):
        return dn.briefing_context(self.derived, self.rows[-1]["night"])

    def test_no_decimal_hours_key(self):
        c = json.loads(self.ctx())
        self.assertFalse([k for k in keys(c) if k.endswith("_h")])
        self.assertNotIn("sommeil_total_h", c["comparaison_a_vos_references"])

    def test_total_comparison_in_hours_minutes(self):
        t = json.loads(self.ctx())["comparaison_a_vos_references"]["sommeil_total"]
        self.assertRegex(t["nuit"], r"^\d+ h \d{2}$")
        self.assertRegex(t["reference"], r"^\d+ h \d{2}$")
        self.assertRegex(t["ecart"], r"^[+−]?\d+ h \d{2}$")

    def test_hmin_signed(self):
        self.assertEqual(dn._hmin_signed(-85 / 60), "−1 h 25")
        self.assertEqual(dn._hmin_signed(1.64), "+1 h 38")
        self.assertEqual(dn._hmin_signed(0), "0 h 00")

    def test_impossible_duration_flagged(self):
        ctx = self.ctx()
        self.assertTrue(dn.unverified_numbers("Vous avez dormi 6 h 71.", ctx))
        self.assertTrue(dn.unverified_numbers("Vous avez dormi 6h71.", ctx))

    def test_quoted_total_comparison_is_verified(self):
        ctx = self.ctx()
        t = json.loads(ctx)["comparaison_a_vos_references"]["sommeil_total"]
        txt = f"Nuit de {t['nuit']}, référence {t['reference']}, écart {t['ecart']}."
        self.assertEqual(dn.unverified_numbers(txt, ctx), [])

    def test_prompt_asks_decimal_comma(self):
        self.assertIn("virgule", dn.BRIEFING_SYSTEM)


if __name__ == "__main__":
    unittest.main()
