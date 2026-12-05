"""Résumé : durées en h/min dans la comparaison aux références, durées
impossibles refusées par le garde-fou, empreinte calculée sur les valeurs.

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


def legacy_comparison(night):
    """reference_comparison telle qu'en 73fe6ab (durée en heures décimales) :
    les empreintes déjà stockées en production ont été calculées sur cette forme."""
    metrics = (("fc_la_plus_basse_bpm", "hr_min", 1), ("fc_moyenne_sommeil_bpm", "hr_mean", 1),
               ("hrv_moyen_ms", "hrv_rmssd", 0), ("respiration_par_min_experimental", "resp_rate", 1),
               ("sommeil_total_h", "total", 2), ("efficacite_pct", "efficiency", 1))
    refs = json.loads(night.get("ref_json") or "{}")
    out = {}
    for name, key, nd in metrics:
        v, b = night.get(key), refs.get(key)
        if v is None or not b or b["n"] < 3:
            continue
        out[name] = {"nuit": round(v, nd), "reference": round(b["mean"], nd),
                     "ecart": round(v - b["mean"], nd), "nuits_de_reference": b["n"]}
    return out


class BriefingFingerprintTest(Base):
    """D6 (05/12/2026) : l'empreinte du résumé suit les VALEURS, pas leur présentation.
    Sans ça, le passage des durées en « h min » marquait 72 résumés passés sur 75
    « données modifiées depuis » alors qu'aucune valeur n'avait changé."""
    sick_last = False

    def night(self):
        return self.rows[-1]["night"]

    def test_reference_block_present(self):
        cmp_ = json.loads(dn.briefing_context(self.derived, self.night(), values=True))
        self.assertIn("sommeil_total_h", cmp_["comparaison_a_vos_references"])

    def test_fingerprint_equals_pre_format_change_hash(self):
        n = self.night()
        row = next(r for r in dn.nights_table(self.derived) if r["night"] == n)
        ctx = json.loads(dn.briefing_context(self.derived, n))
        ctx["comparaison_a_vos_references"] = legacy_comparison(row)
        self.assertEqual(dn.briefing_fingerprint(self.derived, n), dn.briefing_hash(json.dumps(ctx)))

    def test_fingerprint_ignores_presentation(self):
        n = self.night()
        h = dn.briefing_fingerprint(self.derived, n)
        shown = dn.briefing_context(self.derived, n)
        orig = dn._hmin_signed
        dn._hmin_signed = lambda x: "écart de " + orig(x)
        try:
            self.assertNotEqual(dn.briefing_context(self.derived, n), shown)
            self.assertEqual(dn.briefing_fingerprint(self.derived, n), h)
        finally:
            dn._hmin_signed = orig

    def test_fingerprint_follows_values(self):
        n = self.night()
        h = dn.briefing_fingerprint(self.derived, n)
        try:
            self.derived.execute("UPDATE sleep_scores SET total = total + 0.5 WHERE night=?", (n,))
            self.assertNotEqual(dn.briefing_fingerprint(self.derived, n), h)
        finally:
            self.derived.rollback()
        self.assertEqual(dn.briefing_fingerprint(self.derived, n), h)


if __name__ == "__main__":
    unittest.main()
