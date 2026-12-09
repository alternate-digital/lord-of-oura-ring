"""ru.infographic: JSON блоков для дневной и недельной картинки."""
import os
import sqlite3
import sys
import tempfile
import json
from datetime import date, timedelta
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from ru import infographic as ig  # noqa: E402
from ruenv import EnvMixin, setUpModule, tearDownModule  # noqa: F401,E402


def night(**kw):
    n = {"total_sleep_min": 450, "bedtime": "23:40", "wake_time": "07:10",
         "sleep_score": {"score": 82, "rating": "хорошо", "calibration": None},
         "readiness": {"score": 88, "rating": "оптимально", "provisional": False, "calibration": None},
         "hr_min": 55.0, "hrv_rmssd": 42.0,
         "norm": {"n": 30, "hr_min": 58.0, "hrv": 37.0, "total_min": 430.0, "bedtime": "23:30"},
         "illness": {"alert": False, "text": None}}
    n.update(kw)
    return n


ACT = {"steps": 8450, "low_min": 150, "medium_min": 40, "high_min": 5}
def date_after(night):
    """Ближайшая суббота после ночи night (неделя S−7…S−1 её содержит)."""
    d = date.fromisoformat(night) + timedelta(days=1)
    while d.weekday() != 5:
        d += timedelta(days=1)
    return d.isoformat()


OK0 = {"status": "ok", "episodes": []}


def day(n=None, act=None, st=None):
    return ig.build_day({"day": "2026-12-08", "night": n, "activity": act, "stress": st or OK0})


def titles(card):
    return [b.get("title") or b.get("options", {}).get("data", {}).get("title") or b["type"] for b in card["blocks"]]


class DayCardTest(unittest.TestCase):
    def test_full_order(self):
        c = day(night(), ACT)
        self.assertEqual(c["kind"], "day")
        self.assertEqual([b["type"] for b in c["blocks"]], ["stats", "antv", "stats", "stats", "antv", "text"])
        sleep = c["blocks"][0]
        self.assertEqual(sleep["title"], "Сон")
        self.assertEqual([(i["label"], i["value"]) for i in sleep["items"]],
                         [("Спал", "7 ч 30 мин"), ("Отбой", "23:40"), ("Подъём", "07:10")])
        self.assertEqual(sleep["items"][0]["sub"], "норма 7 ч 10 мин")
        rings = c["blocks"][1]
        self.assertEqual(rings["options"]["design"]["items"][0]["type"], "circular-progress")
        self.assertEqual(rings["options"]["design"]["items"][0]["size"], 170)
        self.assertEqual(rings["format"], "int")
        labels = [i["label"] for i in rings["options"]["data"]["items"]]
        self.assertEqual(labels, ["Оценка сна — хорошо", "Готовность — оптимально"])
        self.assertEqual([i["value"] for i in rings["options"]["data"]["items"]], [82, 88])

    def test_hr_hrv_vs_norm(self):
        hr = day(night())["blocks"][2]
        self.assertEqual(hr["title"], "Пульс и HRV")
        self.assertEqual([(i["label"], i["value"], i["sub"]) for i in hr["items"]],
                         [("Пульс покоя", "55 уд/мин", "↓ 3 к норме 58"), ("HRV", "42 мс", "↑ 5 к норме 37")])

    def test_no_norm_no_arrow(self):
        hr = day(night(norm={"n": 0, "hr_min": None, "hrv": None, "total_min": None, "bedtime": None}))["blocks"]
        self.assertEqual(hr[0]["items"][0]["sub"], "")
        self.assertEqual([i["sub"] for i in hr[2]["items"]], ["", ""])

    def test_equal_norm(self):
        hr = day(night(hr_min=58.2))["blocks"][2]
        self.assertEqual(hr["items"][0]["sub"], "= норме 58")

    def test_steps_and_activity(self):
        c = day(None, ACT)
        self.assertEqual([b["type"] for b in c["blocks"]], ["stats", "antv", "text"])
        st = c["blocks"][0]
        self.assertEqual(st["title"], "Шаги за 07.12")
        self.assertEqual(st["items"][0]["value"], "8 450")
        self.assertEqual(st["items"][1]["value"], "195 мин")
        bar = c["blocks"][1]
        self.assertEqual(bar["options"]["design"]["structure"]["type"], "chart-bar")
        self.assertEqual([(i["label"], i["value"]) for i in bar["options"]["data"]["items"]],
                         [("лёгкая", 150), ("средняя", 40), ("высокая", 5)])

    def test_stress(self):
        self.assertEqual(day(night())["blocks"][-1], {"type": "text", "title": "Стресс", "lines": ["не было"]})
        ep = {"status": "ok", "episodes": [{"start_unix": 1765188000, "end_unix": 1765189800,
                                           "hr_mean": 91.6, "hr_base": 64.0}]}
        self.assertEqual(day(night(), st=ep)["blocks"][-1]["lines"], ["13:00–13:30, пульс 92 при норме 64"])
        for s in ("no_day_data", "no_baseline"):
            self.assertNotIn("Стресс", titles(day(night(), ACT, {"status": s, "episodes": []})))

    def test_illness_banner_first(self):
        n = night(illness={"alert": True, "text": "похоже на начало простуды"},
                  sleep_score={"score": None, "rating": None, "calibration": "калибровка: нужно ещё 2 ночи"},
                  readiness={"score": None, "rating": None, "provisional": False,
                             "calibration": "калибровка: нужно ещё 2 ночи"})
        c = day(n)
        self.assertEqual(c["blocks"][0], {"type": "banner", "text": "похоже на начало простуды"})
        self.assertEqual(c["blocks"][2], {"type": "text", "title": "Оценки",
                                          "lines": ["калибровка: нужно ещё 2 ночи"]})

    def test_provisional_and_one_score(self):
        n = night(sleep_score={"score": None, "rating": None, "calibration": "калибровка: нужно ещё 1 ночь"},
                  readiness={"score": 66, "rating": "обратить внимание", "provisional": True, "calibration": None})
        rings = day(n)["blocks"][1]
        self.assertEqual([i["label"] for i in rings["options"]["data"]["items"]],
                         ["Готовность — обратить внимание, предв."])

    def test_empty(self):
        c = day(None, None, {"status": "no_day_data", "episodes": []})
        self.assertEqual(c["blocks"], [])
        c = day(None, {"steps": None, "low_min": None, "medium_min": None, "high_min": None})
        self.assertEqual([b["type"] for b in c["blocks"]], ["text"])

    def test_height(self):
        c = day(night(illness={"alert": True, "text": "x"}), ACT)
        h = 80
        for b in c["blocks"]:
            h += b["height"] if b["type"] == "antv" else \
                ig.BLOCK_H[b["type"]] + (30 * len(b["lines"]) if b["type"] == "text" else 0)
        self.assertEqual(c["height"], h)
        self.assertEqual(ig.BLOCK_H, {"banner": 70, "stats": 150, "text": 50})


class GatherTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import derive_night as dn
        import synth
        cls.tmp = tempfile.TemporaryDirectory()
        cls.raw = os.path.join(cls.tmp.name, "oura.db")
        cls.der = os.path.join(cls.tmp.name, "derived.db")
        synth.build(cls.raw, nights=3)
        dn.run(cls.raw, cls.der, recompute_all=True, log=lambda *_: None)
        con = sqlite3.connect(cls.der)
        cls.nights = [r[0] for r in con.execute("SELECT night FROM sleep_scores ORDER BY night")]
        con.close()

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def conns(self):
        der, raw = sqlite3.connect(self.der), sqlite3.connect(self.raw)
        self.addCleanup(der.close)
        self.addCleanup(raw.close)
        return der, raw

    def test_day_card_from_db(self):
        der, raw = self.conns()
        c = ig.day_card(der, raw, self.nights[-1])
        self.assertEqual(c["blocks"][0]["title"], "Сон")
        self.assertIn("Пульс и HRV", titles(c))

    def test_day_card_unknown_day(self):
        der, raw = self.conns()
        self.assertNotIn("Сон", titles(ig.day_card(der, raw, "2030-01-01")))
        empty = sqlite3.connect(":memory:")
        self.addCleanup(empty.close)
        self.assertEqual(ig.day_card(empty, empty, "2030-01-01")["blocks"], [])


def wk(sleep, scores=None, steps=None, beds=None, norm_min=438.0):
    days = []
    for i in range(7):
        d = f"2026-12-{5 + i:02d}"
        days.append({"day": d, "sleep_min": sleep[i] if i < len(sleep) else None,
                     "score": (scores or [None] * 7)[i], "bedtime": (beds or ["23:30"] * 7)[i],
                     "steps": (steps or [None] * 7)[i]})
    return ig.build_week({"saturday": "2026-12-12", "days": days,
                          "norm": {"n": 30 if norm_min else 0, "total_min": norm_min}})


class WeekCardTest(unittest.TestCase):
    SLEEP = [400, 420, 390, 450, 380, 430, 400]
    STEPS = [7000, 8000, 6000, 9000, 7500, 6300, 7999]

    def test_full_week(self):
        c = wk(self.SLEEP, [80, 85, 70, 90, 65, 82, 78], self.STEPS)
        self.assertEqual(c["kind"], "week")
        self.assertEqual(c["title"], "Неделя 05.12–11.12")
        types = [(b["type"], b.get("options", {}).get("design", {}).get("structure", {}).get("type"))
                 for b in c["blocks"]]
        self.assertEqual(types, [("antv", "chart-column")] * 3 + [("stats", None), ("text", None)])
        sleep = c["blocks"][0]
        self.assertEqual(sleep["format"], "num1")
        self.assertEqual(sleep["options"]["data"]["title"], "Сон, ч · норма 7,3 ч")
        self.assertEqual(sleep["options"]["data"]["items"][0], {"label": "сб 05.12", "value": 6.7})
        self.assertEqual(len(sleep["options"]["data"]["items"]), 7)
        self.assertEqual(c["blocks"][1]["options"]["data"]["title"], "Оценка сна")
        self.assertEqual(c["blocks"][2]["options"]["data"]["title"], "Шаги")
        st = c["blocks"][3]
        self.assertEqual([(i["label"], i["value"], i["sub"]) for i in st["items"]],
                         [("Лучшая ночь", "вт 08.12", "оценка 90"), ("Худшая ночь", "ср 09.12", "оценка 65"),
                          ("Обычный отбой", "23:30", "")])
        self.assertEqual(c["blocks"][4], {"type": "text", "title": "Вывод", "lines": [
            "сон в среднем 6 ч 50 мин — на 28 мин меньше нормы; шаги в среднем 7 400"]})

    def test_more_than_norm_and_no_norm(self):
        c = wk([500] * 7, norm_min=440.0)
        self.assertEqual(c["blocks"][-1]["lines"], ["сон в среднем 8 ч 20 мин — на 1 ч больше нормы"])
        c = wk([440] * 7, norm_min=438.0)
        self.assertEqual(c["blocks"][-1]["lines"], ["сон в среднем 7 ч 20 мин — как обычно"])
        c = wk([440] * 7, norm_min=None)
        self.assertEqual(c["blocks"][0]["options"]["data"]["title"], "Сон, ч")
        self.assertEqual(c["blocks"][-1]["lines"], ["сон в среднем 7 ч 20 мин"])

    def test_two_nights_without_scores(self):
        c = wk([None, None, None, None, None, 420, 380])
        self.assertEqual([b["options"]["data"]["title"] for b in c["blocks"] if b["type"] == "antv"],
                         ["Сон, ч · норма 7,3 ч"])
        self.assertEqual([i["label"] for i in c["blocks"][0]["options"]["data"]["items"]], ["чт 10.12", "пт 11.12"])
        st = c["blocks"][1]
        self.assertEqual([(i["value"], i["sub"]) for i in st["items"][:2]],
                         [("чт 10.12", "7 ч"), ("пт 11.12", "6 ч 20 мин")])

    def test_one_night_no_best_worst(self):
        c = wk([None] * 6 + [420])
        self.assertEqual([i["label"] for i in c["blocks"][1]["items"]], ["Обычный отбой"])

    def test_only_steps_and_empty(self):
        c = wk([], steps=self.STEPS)
        self.assertEqual([b["type"] for b in c["blocks"]], ["antv", "text"])
        self.assertEqual(c["blocks"][-1]["lines"], ["шаги в среднем 7 400"])
        self.assertEqual(wk([])["blocks"], [])


class CliTest(GatherTest):
    def test_week_from_db_and_cli(self):
        import io
        from contextlib import redirect_stdout
        der, raw = self.conns()
        last = self.nights[-1]
        sat = date_after(last)
        c = ig.week_card(der, raw, sat)
        self.assertEqual(c["kind"], "week")
        self.assertIn("Сон, ч", c["blocks"][0]["options"]["data"]["title"])
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = ig.main(["--raw", self.raw, "--derived", self.der, "week", sat])
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(buf.getvalue())["kind"], "week")
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = ig.main(["--raw", self.raw, "--derived", os.path.join(self.tmp.name, "none.db"), "day", last])
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(buf.getvalue())["blocks"], [])

    def test_week_requires_saturday(self):
        with self.assertRaises(ValueError):
            ig.week_card(*self.conns(), "2026-12-11")


if __name__ == "__main__":
    unittest.main()


# ---------- график стресса ----------

T0S = 1796612400                     # 07.12.2026 06:00 МСК
T1S = T0S + 11 * 3600                # 17:00 МСК


def tl(zones, start=T0S, state="ok"):
    """Таймлайн из списка зон (None — окно без пульса, 'm' — движение) с шагом 5 мин от start."""
    ws = []
    s_of = {0: -80.0, 1: -20.0, 2: 30.0, 3: 70.0}
    for i, z in enumerate(zones):
        t = start + i * 300
        if z is None:
            ws.append({"t": t, "state": "none", "s": None, "zone": None, "hrv": False})
        elif z == "m":
            ws.append({"t": t, "state": "move", "s": None, "zone": None, "hrv": False})
        else:
            ws.append({"t": t, "state": state, "s": s_of[z], "zone": z, "hrv": i % 2 == 0})
    return {"status": "ok", "windows": ws, "minutes": {}, "hrv_share": 0.5}


class StressCardTest(unittest.TestCase):
    def build(self, timeline, t0=T0S):
        return ig.build_stress({"day": "2026-12-07", "t0": t0, "t1": T1S, "timeline": timeline})

    def test_blocks_and_title(self):
        zs = [None] * 48 + [3] * 6 + [2] * 10 + [1] * 4 + [0] * 2 + ["m"] * 3 + [2] * (132 - 73)
        c = self.build(tl(zs))
        self.assertEqual([b["type"] for b in c["blocks"]], ["text", "zones"])
        self.assertEqual(c["kind"], "stress")
        self.assertEqual(c["title"], "Стресс · 07.12, 10:00–17:00")     # пустое утро обрезано до часа
        z = c["blocks"][1]
        self.assertEqual((z["t0"], z["t1"], z["height"]), (T0S + 4 * 3600, T1S, 360))
        self.assertEqual(len(z["windows"]), 84)
        self.assertEqual(z["windows"][0], {"t": T0S + 4 * 3600, "s": 70.0, "zone": 3, "state": "ok"})
        self.assertEqual([k["label"] for k in z["ticks"]], [f"{h:02d}" for h in range(10, 18)])
        self.assertEqual(z["ticks"][0]["t"], T0S + 4 * 3600)
        lines = c["blocks"][0]["lines"]
        self.assertEqual(lines[0], "в стрессе 30 мин, в восстановлении 10 мин")
        self.assertEqual(lines[1], "без данных 0 мин, в движении 15 мин")
        self.assertEqual(lines[2], "HRV в 50 % окон, серым — нет пульса или движение")
        self.assertEqual(c["height"], ig.CARD_PAD_H + 50 + 30 * 3 + 360)

    def test_morning_not_trimmed_when_data_from_start(self):
        c = self.build(tl([2] * 132))
        self.assertEqual(c["title"], "Стресс · 07.12, 06:00–17:00")
        self.assertEqual(c["blocks"][0]["lines"][1], "без данных 0 мин, в движении 0 мин")

    def test_none_inside_counted(self):
        zs = [2] * 60 + [None] * 14 + [2] * 58
        c = self.build(tl(zs))
        self.assertEqual(c["blocks"][0]["lines"][1], "без данных 1 ч 10 мин, в движении 0 мин")

    def test_no_day_data(self):
        c = self.build({"status": "no_day_data", "windows": [], "minutes": {}, "hrv_share": 0.0})
        self.assertEqual(c["blocks"], [])

    def test_gather_uses_day_start_and_17(self):
        from unittest import mock
        seen = {}

        def fake(raw, der, t0, t1):
            seen["t"] = (t0, t1)
            return tl([2] * 10, start=t0)
        with mock.patch.object(ig.stress, "stress_timeline", fake):
            d = ig.gather_stress(sqlite3.connect(":memory:"), sqlite3.connect(":memory:"), "2026-12-07")
        self.assertEqual(seen["t"], (T0S, T1S))
        self.assertEqual((d["t0"], d["t1"], d["day"]), (T0S, T1S, "2026-12-07"))

    def test_cli_stress_empty_db(self):
        import io
        from contextlib import redirect_stdout
        buf = io.StringIO()
        with tempfile.TemporaryDirectory() as td, redirect_stdout(buf):
            rc = ig.main(["--raw", os.path.join(td, "r.db"), "--derived", os.path.join(td, "d.db"),
                          "stress", "2026-12-07"])
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(buf.getvalue())["blocks"], [])


class EnglishTest(EnvMixin, unittest.TestCase):
    """OURA_LANG=en: карточки без кириллицы, даты Dec 08, точка в дробях."""

    def test_day_week_stress_english(self):
        with self.env(OURA_LANG="en"):
            n = night(sleep_score={"score": 82, "rating": "good", "calibration": None},
                      readiness={"score": 88, "rating": "optimal", "provisional": True, "calibration": None})
            c = day(n, ACT, {"status": "ok", "episodes": [
                {"start_unix": T0S, "end_unix": T0S + 1800, "hr_mean": 80.0, "hr_base": 60.0}]})
            w = wk(WeekCardTest.SLEEP, [80, 85, 70, 90, 65, 82, 78], WeekCardTest.STEPS)
            zs = [None] * 48 + [3] * 6 + [2] * 10 + [1] * 4 + [0] * 2 + ["m"] * 3 + [2] * (132 - 73)
            s = ig.build_stress({"day": "2026-12-07", "t0": T0S, "t1": T1S, "timeline": tl(zs)})
            with self.assertRaisesRegex(ValueError, "not a Saturday"):
                ig.gather_week(sqlite3.connect(":memory:"), sqlite3.connect(":memory:"), "2026-12-11")
        for card in (c, w, s):
            self.assertNotRegex(json.dumps(card, ensure_ascii=False), "[а-яА-ЯёЁ]")
        self.assertEqual(c["title"], "Ring · Dec 08, Tue")
        sleep = c["blocks"][0]
        self.assertEqual(sleep["title"], "Sleep")
        self.assertEqual([(i["label"], i["value"]) for i in sleep["items"]],
                         [("Slept", "7 h 30 min"), ("Bedtime", "23:40"), ("Wake-up", "07:10")])
        self.assertEqual(sleep["items"][0]["sub"], "norm 7 h 10 min")
        labels = [i["label"] for i in c["blocks"][1]["options"]["data"]["items"]]
        self.assertEqual(labels, ["Sleep score — good", "Readiness — optimal, prelim."])
        self.assertEqual(c["blocks"][2]["items"][0]["value"], "55 bpm")
        self.assertEqual(c["blocks"][-1]["lines"][0], "06:00–06:30, HR 80 at norm 60")
        self.assertEqual(w["title"], "Week Dec 05–Dec 11")
        self.assertEqual(w["blocks"][0]["options"]["data"]["title"], "Sleep, h · norm 7.3 h")
        self.assertEqual(w["blocks"][0]["options"]["data"]["items"][0]["label"], "Sat Dec 05")
        self.assertEqual(w["blocks"][4]["lines"],
                         ["average sleep 6 h 50 min — 28 min less than norm; average steps 7,400"])
        self.assertEqual(s["title"], "Stress · Dec 07, 10:00–17:00")
        self.assertEqual(s["blocks"][0]["lines"][0], "stress 30 min, recovery 10 min")
