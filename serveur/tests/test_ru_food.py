"""ru.food: вес, линия к цели, зоны, запас, отметки, правила (дизайн 10.12)."""
import os
import sqlite3
import sys
import unittest
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)
from ruenv import setUpModule, tearDownModule  # noqa: E402,F401

from ru import food  # noqa: E402
from ru.i18n import tz  # noqa: E402
from ru.schema import ensure_ru_schema  # noqa: E402


def msk(s):
    return int(datetime.strptime(s, "%Y-%m-%d %H:%M").replace(tzinfo=tz()).timestamp())


def der_db(with_plan=True):
    der = sqlite3.connect(":memory:")
    ensure_ru_schema(der)
    if with_plan:
        food.set_plan(der, "2026-12-10", 78.5, 69, "2027-04-30", 3, now=msk("2026-12-10 09:00"))
    return der


class PlanLineTest(unittest.TestCase):
    def test_line_and_zone(self):
        p = food.plan(der_db())
        self.assertEqual(p["start_kg"], 78.5)
        self.assertEqual(food.line_at(p, "2026-12-10"), 78.5)
        self.assertEqual(food.line_at(p, "2027-04-30"), 69)
        self.assertEqual(food.line_at(p, "2027-05-10"), 69)
        # 141 день; середина линейна
        mid = food.line_at(p, "2027-02-19")   # 71-й день
        self.assertAlmostEqual(mid, 78.5 - 9.5 * 71 / 141, places=2)
        self.assertEqual(food.zone_of(0.5), "green")
        self.assertEqual(food.zone_of(-2), "green")
        self.assertEqual(food.zone_of(0.51), "yellow")
        self.assertEqual(food.zone_of(1.0), "yellow")
        self.assertEqual(food.zone_of(1.01), "red")

    def test_no_plan(self):
        der = der_db(with_plan=False)
        self.assertIsNone(food.plan(der))
        food.put_body(der, "2026-12-10", "weight", 78.5, "app", msk("2026-12-10 08:00"))
        st = food.weight_state(der, "2026-12-10")
        self.assertEqual(st["last"], 78.5)
        self.assertIsNone(st["line"])
        self.assertIsNone(st["zone"])

    def test_plan_bounds(self):
        der = der_db(with_plan=False)
        now = msk("2026-12-10 09:00")
        with self.assertRaises(ValueError):
            food.set_plan(der, "2026-12-10", 78.5, 49, "2027-04-30", 3, now=now)
        with self.assertRaises(ValueError):
            food.set_plan(der, "2026-12-10", 78.5, 69, "2026-12-10", 3, now=now)
        with self.assertRaises(ValueError):
            food.set_plan(der, "2026-12-10", 78.5, 69, "2027-04-30", 15, now=now)


class WeightTest(unittest.TestCase):
    def test_avg_sparse(self):
        der = der_db()
        now = msk("2026-12-17 08:00")
        food.put_body(der, "2026-12-09", "weight", 70.0, "app", now)   # 8 дней назад — мимо
        food.put_body(der, "2026-12-15", "weight", 78.0, "app", now)
        food.put_body(der, "2026-12-16", "weight", 78.6, "app", now)
        st = food.weight_state(der, "2026-12-17")
        self.assertTrue(st["sparse"])
        self.assertEqual(st["avg"], 78.6)
        self.assertEqual(st["last"], 78.6)
        self.assertEqual(st["last_day"], "2026-12-16")
        food.put_body(der, "2026-12-17", "weight", 78.2, "app", now)
        st = food.weight_state(der, "2026-12-17")
        self.assertFalse(st["sparse"])
        self.assertEqual(st["avg"], 78.27)
        self.assertEqual(st["line"], round(food.line_at(food.plan(der), "2026-12-17"), 2))
        self.assertEqual(st["d"], round(78.27 - st["line"], 2))
        self.assertEqual(st["zone"], food.zone_of(st["d"]))

    def test_no_weight(self):
        st = food.weight_state(der_db(), "2026-12-17")
        self.assertIsNone(st["avg"])
        self.assertIsNone(st["zone"])

    def test_body_bounds(self):
        der = der_db()
        now = msk("2026-12-10 08:00")
        for kind, v in (("weight", 29.9), ("weight", 250.1), ("waist", 49), ("fat", 20)):
            with self.assertRaises(ValueError):
                food.put_body(der, "2026-12-10", kind, v, "app", now)
        with self.assertRaises(ValueError):
            food.put_body(der, "2026-12-10", "weight", 78, "fax", now)

    def test_hc_does_not_overwrite_manual(self):
        der = der_db()
        self.assertTrue(food.put_body(der, "2026-12-10", "weight", 78.1, "app", msk("2026-12-10 10:00")))
        self.assertFalse(food.put_body(der, "2026-12-10", "weight", 78.6, "hc", msk("2026-12-10 11:00")))
        self.assertEqual(food.weight_state(der, "2026-12-10")["last"], 78.1)
        self.assertTrue(food.put_body(der, "2026-12-11", "weight", 78.6, "hc", msk("2026-12-11 07:00")))
        self.assertTrue(food.put_body(der, "2026-12-11", "weight", 78.4, "hc", msk("2026-12-11 08:00")))
        self.assertEqual(food.weight_state(der, "2026-12-11")["last"], 78.4)
        # ручной ввод поверх HC — перезапись
        self.assertTrue(food.put_body(der, "2026-12-11", "weight", 78.3, "app", msk("2026-12-11 09:00")))
        self.assertEqual(food.weight_state(der, "2026-12-11")["last"], 78.3)


class MarksTest(unittest.TestCase):
    def test_week_start(self):
        self.assertEqual(food.week_start("2026-12-13"), "2026-12-07")
        self.assertEqual(food.week_start("2026-12-14"), "2026-12-14")

    def test_treats_week(self):
        der = der_db()
        for d in ("2026-12-14", "2026-12-15", "2026-12-16"):
            r = food.add_mark(der, d, "treat", "сладкое", "app", msk(d + " 15:00"))
        self.assertEqual(r["treats"], {"week": 3, "used": 3, "left": 0})
        self.assertEqual(r["kind"], "treat")
        r = food.add_mark(der, "2026-12-17", "treat", "хлеб/мучное", "app", msk("2026-12-17 20:00"))
        self.assertEqual(r["kind"], "extra")
        self.assertEqual(r["text"], "сверх запаса; следующий приём пищи — по плану")
        self.assertEqual(r["treats"], {"week": 3, "used": 3, "left": 0})
        self.assertEqual(food.treats(der, "2026-12-21")["used"], 0)

    def test_sunday_mark_counts_previous_week(self):
        der = der_db()
        food.add_mark(der, "2026-12-13", "treat", "", "app", msk("2026-12-14 01:00"))
        self.assertEqual(food.treats(der, "2026-12-13")["used"], 1)
        self.assertEqual(food.treats(der, "2026-12-14")["used"], 0)

    def test_guests_plus(self):
        der = der_db()
        self.assertIsNone(food.guests(der, "2026-12-12"))
        food.add_mark(der, "2026-12-12", "guests", {"at": "19:00", "plan": "2 кружки", "limit": 2},
                      "app", msk("2026-12-12 12:00"))
        r1 = food.add_mark(der, "2026-12-12", "plus", "", "app", msk("2026-12-12 19:30"))
        self.assertEqual(r1["text"], "1 из 2")
        r2 = food.add_mark(der, "2026-12-12", "plus", "", "app", msk("2026-12-12 20:10"))
        self.assertEqual(r2["text"], "2 из 2 — дальше безалкогольное или вода")
        g = food.guests(der, "2026-12-12")
        self.assertEqual(g, {"at": "19:00", "plan": "2 кружки", "limit": 2, "count": 2})
        self.assertEqual([m["kind"] for m in food.marks(der, "2026-12-12")], ["guests", "plus", "plus"])
        self.assertEqual(food.marks(der, "2026-12-12")[0]["what"]["limit"], 2)

    def test_plus_without_limit(self):
        der = der_db()
        food.add_mark(der, "2026-12-12", "guests", {"at": None, "plan": None, "limit": None},
                      "app", msk("2026-12-12 12:00"))
        self.assertEqual(food.add_mark(der, "2026-12-12", "plus", "", "app", msk("2026-12-12 19:30"))["text"], "1")

    def test_bad_kind(self):
        der = der_db()
        for kind in ("extra", "xyz"):
            with self.assertRaises(ValueError):
                food.add_mark(der, "2026-12-12", kind, "", "app", msk("2026-12-12 12:00"))

    def test_set_mark_what_and_del(self):
        der = der_db()
        r = food.add_mark(der, "2026-12-16", "treat", "", "app", msk("2026-12-16 15:00"))
        food.set_mark_what(der, r["id"], "сладкое")
        self.assertEqual(food.marks(der, "2026-12-16")[0]["what"], "сладкое")
        self.assertTrue(food.del_mark(der, r["id"], "2026-12-16"))
        self.assertEqual(food.marks(der, "2026-12-16"), [])

    def test_del_mark_only_today(self):
        der = der_db()
        r = food.add_mark(der, "2026-12-15", "treat", "", "app", msk("2026-12-15 15:00"))
        self.assertFalse(food.del_mark(der, r["id"], "2026-12-16"))
        self.assertEqual(len(food.marks(der, "2026-12-15")), 1)


class RulesTest(unittest.TestCase):
    def test_rules(self):
        der = der_db()
        food.add_rule(der, "", "три приёма пищи")
        food.add_rule(der, "гости", "число напитков заранее")
        rs = food.rules(der)
        self.assertEqual(rs[0]["if"], "")
        self.assertEqual(rs[0]["then"], "три приёма пищи")
        self.assertEqual(rs[1]["if"], "гости")
        with self.assertRaises(ValueError):
            food.replace_rules(der, [{"if": "", "then": f"п{i}"} for i in range(21)])
        with self.assertRaises(ValueError):
            food.add_rule(der, "", "")
        with self.assertRaises(ValueError):
            food.add_rule(der, "x" * 101, "y")
        food.replace_rules(der, [{"if": "", "then": "одна тарелка", "active": False},
                                 {"if": "", "then": "вода"}])
        self.assertEqual([r["then"] for r in food.rules(der)], ["вода"])
        self.assertEqual([r["then"] for r in food.rules(der, active_only=False)], ["одна тарелка", "вода"])


class CliTest(unittest.TestCase):
    def test_cli_plan_and_weight_comma(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            db = os.path.join(d, "derived.db")
            self.assertEqual(food.main(["--db", db, "plan", "2026-12-10", "78,5", "69", "2099-04-30", "3"]), 0)
            self.assertEqual(food.main(["--db", db, "weight", "2026-12-10", "78,5"]), 0)
            self.assertEqual(food.main(["--db", db, "rule-add", "", "три приёма пищи"]), 0)
            self.assertEqual(food.main(["--db", db, "weight", "2026-12-10", "300"]), 2)
            con = sqlite3.connect(db)
            self.assertEqual(food.plan(con)["start_kg"], 78.5)
            self.assertEqual(food.weight_state(con, "2026-12-10")["last"], 78.5)
            self.assertEqual(len(food.rules(con)), 1)
            con.close()


if __name__ == "__main__":
    unittest.main()
