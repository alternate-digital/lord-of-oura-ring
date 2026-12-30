"""Отчёт для разбора в Telegram: ночь, неделя, корреляции «вечер → пробуждения».

Analysis time zone comes from TZ (ru.i18n.tz), not the process locale.
Ключ ночи — дата пробуждения; вечер перед ней — день night − 1 (факторы, шаги, экран).

CLI: python -m ru.report [--raw PATH] [--derived PATH] night [ДАТА] | week [ДАТА] | correlate | food [ДАТА]
"""
import argparse
import json
import os
import sqlite3
import statistics
import sys
from datetime import date, datetime, timedelta

from ru import activity
from ru import illness
from ru.i18n import t, tz
from ru.factors import get_factors
from ru.scores import day_plan, night_scores
from ru.schema import ensure_ru_schema

EPOCH_S = 30
EARLY_N = 14          # меньше 14 ночей — «рано делать выводы» (дизайн, п. 129)
LATE_MEAL_NIGHTS = 14  # проверка позднего ужина: ≥ 14 ночей кольца
LATE_MEAL_MARKED = 4   # …и ≥ 4 ночи с late_meal=1 в дневнике
STEPS_WINDOW_S = 3 * 3600
SCREEN_WINDOW_S = 3600
SCREEN_DAY_S = (24 * 3600, 12 * 3600)   # экран «известен», если телефон прислал хоть что-то за сутки до/12 ч после
NORM_N = 60          # нормы — медианы по последним 60 ночам (кольцо + выгрузка Oura)
STEPS_DAY_LOW = 5000

# Факторы для корреляций: имя → функция(night_report) → True / False / None (нет данных).
def _f(key, test):
    def get(r):
        v = r["evening"]["factors"].get(key)
        return None if v is None else test(v)
    return get


FACTOR_TESTS = {
    "caffeine_late": _f("caffeine_last", lambda v: v >= "14:00"),
    "no_meditation": _f("meditation", lambda v: v == "0"),
    "mind_load_high": _f("mind_load", lambda v: int(v) >= 4),
    "alcohol": _f("alcohol", lambda v: v == "1"),
    "late_meal": _f("late_meal", lambda v: v == "1"),
    "workout": _f("workout", lambda v: v != "0"),
    "walk": _f("walk", lambda v: v == "1"),
    "steps_3h_low": lambda r: None if r["evening"]["steps_3h"] is None else r["evening"]["steps_3h"] < 1000,
    "screen_1h_high": lambda r: None if r["evening"]["screen_min_1h"] is None else r["evening"]["screen_min_1h"] >= 15,
}


def _h(test):
    """Фактор из выгрузки Oura: None, если за вечер нет hist_day (meditation_tag тогда None)."""
    return lambda r: None if r["evening"].get("meditation_tag") is None else test(r["evening"])


FACTOR_TESTS.update({
    "late_bedtime": lambda r: None if r.get("bedtime") is None else r["bedtime"] < "12:00",
    "workout_evening": _h(lambda e: e["workout_end"] is not None and e["workout_end"] >= "18:00"),
    "meditation_tag": _h(lambda e: e["meditation_tag"]),
    "stressful_day": _h(lambda e: None if e["day_summary"] is None else e["day_summary"] == "stressful"),
    "steps_day_low": _h(lambda e: None if e["steps_day"] is None else e["steps_day"] < STEPS_DAY_LOW),
})


def _hhmm(ts) -> str:
    return datetime.fromtimestamp(ts, tz()).strftime("%H:%M")


def _tod_min(s: str) -> int:
    h, m = s.split(":")
    return int(h) * 60 + int(m)


HIST_WAKE_MIN_EPOCHS = 20       # история и корреляции: пробуждение ≥ 10 мин (как в выгрузке Oura)


def wakes(stages, start_unix, win=("00:30", "03:30"), min_epochs=10):
    """Отрезки 'awake' внутри окна МСК длиной ≥ min_epochs эпох (30 с).

    Окно — по времени суток МСК: часть бодрствования до 0:30 или после 3:30 отбрасывается,
    оставшаяся часть должна быть не короче min_epochs.
    Бодрствование до первой эпохи сна — засыпание (латентность), не пробуждение.
    """
    lo, hi = _tod_min(win[0]), _tod_min(win[1])
    out, run = [], []

    def flush():
        if len(run) >= min_epochs:
            t0, t1 = run[0], run[-1] + EPOCH_S
            out.append({"start": _hhmm(t0), "end": _hhmm(t1), "min": len(run) * EPOCH_S / 60})
        run.clear()

    onset = next((i for i, st in enumerate(stages) if st != "awake"), len(stages))
    for i, st in enumerate(stages):
        if i < onset:
            continue
        ts = start_unix + i * EPOCH_S
        d = datetime.fromtimestamp(ts, tz())
        tod = d.hour * 60 + d.minute + d.second / 60
        if st == "awake" and lo <= tod < hi:
            run.append(ts)
        else:
            flush()
    flush()
    return out


def _rows(con, sql, args=()):
    cur = con.cursor()
    cur.row_factory = sqlite3.Row
    return [dict(r) for r in cur.execute(sql, args).fetchall()]


def _table_exists(con, name) -> bool:
    return con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone() is not None


def _steps(con_raw, t0, t1):
    try:
        import oura_core
        mins = oura_core.activity_minutes(con_raw, oura_core.TimeAxis(con_raw), t0, t1)
    except sqlite3.Error:
        return None
    if not mins:
        return None
    return int(round(sum(m.get("steps") or 0 for m in mins.values())))


def _screen_minutes(con, t0, t1):
    known = con.execute("SELECT 1 FROM screen_intervals WHERE end_unix > ? AND start_unix < ? LIMIT 1",
                        (t1 - SCREEN_DAY_S[0], t1 + SCREEN_DAY_S[1])).fetchone()
    if not known:
        return None
    s = con.execute("SELECT COALESCE(SUM(MIN(end_unix, ?) - MAX(start_unix, ?)), 0) FROM screen_intervals "
                    "WHERE end_unix > ? AND start_unix < ?", (t1, t0, t0, t1)).fetchone()[0]
    return round(s / 60, 1)


def _stress(con_raw, con_derived, evening: str):
    try:
        from ru import stress
    except ImportError:
        return {"status": "pending", "episodes": []}
    d = date.fromisoformat(evening)
    t0 = int(datetime(d.year, d.month, d.day, 8, 0, tzinfo=tz()).timestamp())
    t1 = int(datetime(d.year, d.month, d.day, 22, 0, tzinfo=tz()).timestamp())
    return stress.stress_episodes(con_raw, con_derived, t0, t1)


def _hist_evening(con, evening: str) -> dict:
    """Вечер из выгрузки Oura: тренировка, метка медитации, итог дня, шаги. Нет hist_day — всё None."""
    none = {"workout_end": None, "meditation_tag": None, "day_summary": None, "steps_day": None}
    if not _table_exists(con, "hist_day"):
        return none
    d = con.execute("SELECT steps, day_summary FROM hist_day WHERE day=?", (evening,)).fetchone()
    if not d:
        return none
    w = con.execute("SELECT MAX(end_unix) FROM hist_workout WHERE day=?", (evening,)).fetchone()[0]
    tags = [t for (t,) in con.execute("SELECT tags FROM hist_tag WHERE day=?", (evening,))]
    return {"workout_end": _hhmm(w) if w is not None else None,
            "meditation_tag": any("meditation" in (t or "") for t in tags),
            "day_summary": d[1], "steps_day": d[0]}


def history_nights(con_derived) -> list:
    """Ночи кольца (source ring) + ночи выгрузки Oura на даты без ночи кольца (oura_export)."""
    out = {}
    if _table_exists(con_derived, "hist_night"):
        for h in _rows(con_derived, "SELECT night, start_unix, end_unix, total_min, hr_min, hrv_avg, wakes, "
                                    "sleep_score, readiness FROM hist_night"):
            out[h["night"]] = {
                "night": h["night"],
                "bedtime": _hhmm(h["start_unix"]) if h["start_unix"] is not None else None,
                "wake_time": _hhmm(h["end_unix"]) if h["end_unix"] is not None else None,
                "total_min": h["total_min"], "hr_min": h["hr_min"], "hrv": h["hrv_avg"],
                "wakes": json.loads(h["wakes"] or "[]"), "sleep_score": _int(h["sleep_score"]),
                "readiness": _int(h["readiness"]), "source": "oura_export"}
    if _table_exists(con_derived, "sleep_scores"):
        staged = _table_exists(con_derived, "night_staging")
        ready = dict(con_derived.execute("SELECT day, score FROM readiness")) \
            if _table_exists(con_derived, "readiness") else {}
        for s in _rows(con_derived, "SELECT * FROM sleep_scores"):
            stages = [r[0] for r in con_derived.execute(
                "SELECT stage FROM night_staging WHERE night=? ORDER BY epoch", (s["night"],))] if staged else []
            total = s.get("total")
            out[s["night"]] = {
                "night": s["night"], "bedtime": _hhmm(s["start_unix"]),
                "wake_time": _hhmm(s.get("stop_unix") or s["start_unix"]),
                "total_min": round(total * 60) if total is not None else None,
                "hr_min": s.get("hr_min"), "hrv": s.get("hrv_rmssd"),
                "wakes": wakes(stages, s["start_unix"], min_epochs=HIST_WAKE_MIN_EPOCHS) if stages else [],
                "sleep_score": _int(s.get("score")), "readiness": _int(ready.get(s["night"])), "source": "ring"}
    return [out[k] for k in sorted(out)]


def _int(x):
    return None if x is None else int(round(x))


def _median(vals):
    vals = [v for v in vals if v is not None]
    return round(float(statistics.median(vals)), 1) if vals else None


def norms(con_derived, before_night: str, n: int = NORM_N) -> dict:
    """Медианы по последним n ночам до before_night; отбой — по кругу (сдвиг +12 ч, чтобы 23:50 и 00:10 были рядом)."""
    hs = [h for h in history_nights(con_derived) if h["night"] < before_night][-n:]
    return {"n": len(hs), "hr_min": _median(h["hr_min"] for h in hs), "hrv": _median(h["hrv"] for h in hs),
            "total_min": _median(h["total_min"] for h in hs), "bedtime": tod_median(h["bedtime"] for h in hs)}


def tod_median(times, shift: int = 720):
    """Медиана времени суток 'HH:MM' по кругу: сдвиг shift минут, чтобы 23:50 и 00:10 были рядом."""
    vals = [(_tod_min(t) + shift) % 1440 for t in times if t]
    if not vals:
        return None
    m = int(round(statistics.median(vals)) - shift) % 1440
    return f"{m // 60:02d}:{m % 60:02d}"


def _sub(a, b):
    return None if a is None or b is None else round(a - b, 1)


def _diff(con_derived, night: str, rep: dict, start_unix):
    """Наше − Oura на ту же ночь, если она есть в выгрузке; иначе None."""
    if not _table_exists(con_derived, "hist_night"):
        return None
    h = con_derived.execute("SELECT total_min, hr_min, hrv_avg, start_unix FROM hist_night WHERE night=?",
                            (night,)).fetchone()
    if not h:
        return None
    return {"total_min": _sub(rep["total_sleep_min"], h[0]), "hr_min": _sub(rep["hr_min"], h[1]),
            "hrv": _sub(rep["hrv_rmssd"], h[2]),
            "bedtime_min": None if h[3] is None else round((start_unix - h[3]) / 60)}


def _activity(der, raw, day: str) -> dict:
    """Активность вечера: баллы дня, неделя на конец дня (04:00–03:59), цель, статус."""
    import oura_core
    age = activity.settings(der)["age"]
    points = activity.day_points(der, raw, day, age)["points"]
    wk = activity.week(der, raw, oura_core.activity_day_bounds(day)[1] - 1)
    return {"day": day, "points": points, "week_points": wk["points"], "goal": wk["goal"],
            "status": wk["status"]}


def night_report(con_derived, con_raw, night: str) -> dict:
    ensure_ru_schema(con_derived)
    rows = _rows(con_derived, "SELECT * FROM sleep_scores WHERE night=?", (night,))
    if not rows:
        raise KeyError(f"no night {night} in sleep_scores")
    s = rows[0]
    missing = []
    evening = (date.fromisoformat(night) - timedelta(days=1)).isoformat()

    stages = [r[0] for r in con_derived.execute(
        "SELECT stage FROM night_staging WHERE night=? ORDER BY epoch", (night,))]
    if stages:
        night_wakes = wakes(stages, s["start_unix"])
    else:
        night_wakes = []
        missing.append(t("miss.stages"))

    sc = night_scores(con_derived, night)

    b = con_derived.execute("SELECT pct FROM ring_battery ORDER BY t DESC LIMIT 1").fetchone()
    battery = b[0] if b else None
    if battery is None:
        missing.append(t("miss.battery"))

    onset = s.get("onset_unix") or s["start_unix"]
    steps = _steps(con_raw, onset - STEPS_WINDOW_S, onset)
    if steps is None:
        missing.append(t("miss.steps"))
    screen = _screen_minutes(con_derived, onset - SCREEN_WINDOW_S, onset)
    if screen is None:
        missing.append(t("miss.screen"))
    factors = get_factors(con_derived, evening)
    if not factors:
        missing.append(t("miss.diary", day=evening))

    total = s.get("total")
    rep = {
        "night": night,
        "bedtime": _hhmm(s["start_unix"]),
        "wake_time": _hhmm(s.get("stop_unix") or s["start_unix"]),
        "total_sleep_min": round(total * 60) if total is not None else None,
        "efficiency": s.get("efficiency"),
        "wakes": night_wakes,
        "awakenings_total": s.get("awakenings"),
        "hr_min": s.get("hr_min"),
        "hrv_rmssd": s.get("hrv_rmssd"),
        "temp_dev": s.get("temp_dev"),
        "sleep_score": sc["sleep_score"],
        "readiness": sc["readiness"],
        "battery_pct": battery,
        "evening": {"steps_3h": steps, "screen_min_1h": screen, "factors": factors,
                    **_hist_evening(con_derived, evening)},
        "stress": _stress(con_raw, con_derived, evening),
        "missing": missing,
    }
    rep["norm"] = norms(con_derived, night)
    rep["illness"] = illness.check(con_derived, night)
    rep["plan"] = illness.adjust_plan(day_plan(con_derived, night), rep["illness"])
    rep["diff"] = _diff(con_derived, night, rep, s["start_unix"])
    rep["activity"] = _activity(con_derived, con_raw, evening)
    rep["food"] = _food_line(con_derived, con_raw, night)
    return rep


def _light_report(con_derived, h: dict) -> dict:
    """Ночь из выгрузки Oura в форме night_report — для корреляций (шагов и экрана нет)."""
    evening = (date.fromisoformat(h["night"]) - timedelta(days=1)).isoformat()
    return {"night": h["night"], "bedtime": h["bedtime"], "wakes": h["wakes"],
            "evening": {"steps_3h": None, "screen_min_1h": None, "factors": get_factors(con_derived, evening),
                        **_hist_evening(con_derived, evening)}}


def _nights(con_derived):
    return [r[0] for r in con_derived.execute("SELECT night FROM sleep_scores ORDER BY night")]


def _avg(vals):
    vals = [v for v in vals if v is not None]
    return round(sum(vals) / len(vals), 1) if vals else None


def week_report(con_derived, con_raw, end_night: str) -> dict:
    end = date.fromisoformat(end_night)
    first = (end - timedelta(days=6)).isoformat()
    reps = [night_report(con_derived, con_raw, n) for n in _nights(con_derived) if first <= n <= end_night]
    return {
        "from": first, "to": end_night, "nights": len(reps),
        "avg_total_sleep_min": _avg([r["total_sleep_min"] for r in reps]),
        "avg_efficiency": _avg([r["efficiency"] for r in reps]),
        "avg_hr_min": _avg([r["hr_min"] for r in reps]),
        "avg_hrv_rmssd": _avg([r["hrv_rmssd"] for r in reps]),
        "nights_with_wakes": [{"night": r["night"], "wakes": r["wakes"]} for r in reps if r["wakes"]],
    }


def late_meal_check(con_derived) -> dict:
    """Проверка «поздний ужин»: recovery_index ночей после отметки late_meal=1 против остальных.

    ready — когда набралось ≥ 14 ночей кольца и ≥ 4 отметки; diff_h — насколько индекс
    после поздних ужинов меньше (медианы, часы), match — доля таких ночей ниже медианы
    ночей без отметки. Нет групп — None.
    """
    out = {"ready": False, "nights": 0, "marked": 0, "diff_h": None, "match": None}
    try:
        rows = con_derived.execute("SELECT night, recovery_index FROM sleep_scores"
                                   " WHERE recovery_index IS NOT NULL").fetchall()
    except sqlite3.Error:
        return out
    marked, plain = [], []
    for night, value in rows:
        eve = (date.fromisoformat(night) - timedelta(days=1)).isoformat()
        lm = get_factors(con_derived, eve).get("late_meal")
        if lm == "1":
            marked.append(value)
        elif lm == "0":
            plain.append(value)
    out["nights"], out["marked"] = len(rows), len(marked)
    out["ready"] = len(rows) >= LATE_MEAL_NIGHTS and len(marked) >= LATE_MEAL_MARKED
    if marked and plain:
        base = _median(plain)
        out["diff_h"] = round(base - _median(marked), 1)
        out["match"] = round(sum(1 for v in marked if v < base) / len(marked), 2)
    return out


def _int_or_none(v):
    return None if v is None else int(v)


def food_report(con_derived, con_raw, day: str) -> dict | None:
    """Данные вечернего разбора питания: день по правилам или что подтолкнуло, запас, вес,
    что завтра. None — плана нет (раздел выключен)."""
    from ru import food

    ensure_ru_schema(con_derived)
    p = food.plan(con_derived)
    if not p:
        return None
    f = get_factors(con_derived, day)
    w = food.weight_state(con_derived, day)
    nxt = (date.fromisoformat(day) + timedelta(days=1)).isoformat()
    return {
        "day": day,
        "diary": bool(f),
        "rules": _int_or_none(f.get("rules")),
        "trigger": f.get("trigger"),
        "late_meal": _int_or_none(f.get("late_meal")),
        "marks": food.marks(con_derived, day),
        "treats": food.treats(con_derived, day),
        "weight": w,
        "body": food.composition_state(con_derived, day),
        "to_goal": None if w["avg"] is None else round(w["avg"] - p["goal_kg"], 1),
        "zone_text": food.ZONE_TEXT.get(w["zone"]),
        "streak": food.streak(con_derived, day),
        "tomorrow": {"guests": food.guests(con_derived, nxt) is not None},
        "risk": food.risk(con_derived, con_raw, day, food.end_of(day)),
        "red_week_plan": w["zone"] == "red",
    }


def _food_line(con_derived, con_raw, night: str):
    """Строка питания утром: средняя, зона, до цели, запас, риск дня; None без плана.

    Поздний ужин — только при food_settings.late_meal_show (включается вручную после проверки).
    """
    from ru import food

    p = food.plan(con_derived)
    if not p:
        return None
    w = food.weight_state(con_derived, night)
    out = {"avg": w["avg"], "zone": w["zone"],
           "to_goal": None if w["avg"] is None else round(w["avg"] - p["goal_kg"], 1),
           "body": food.composition_state(con_derived, night),
           "treats": food.treats(con_derived, night),
           "risk": food.risk(con_derived, con_raw, night, food.morning_of(night))}
    if food.late_meal_show(con_derived):
        out["late_meal"] = food.late_meal_sig(con_derived, night)
    return out


def correlate(con_derived, con_raw) -> dict:
    hs = history_nights(con_derived)
    reps = [{**night_report(con_derived, con_raw, h["night"]), "wakes": h["wakes"]}   # порог 10 мин, как у истории
            if h["source"] == "ring" else _light_report(con_derived, h) for h in hs]
    out = {}
    for name, test in FACTOR_TESTS.items():
        w, wo, unk = [], [], 0
        for r in reps:
            v = test(r)
            if v is None:
                unk += 1
            else:
                (w if v else wo).append(bool(r["wakes"]))
        out[name] = {
            "with": len(w), "without": len(wo), "unknown": unk,
            "wake_share_with": round(sum(w) / len(w), 2) if w else None,
            "wake_share_without": round(sum(wo) / len(wo), 2) if wo else None,
        }
    return {"n": len(reps), "early": len(reps) < EARLY_N,
            "nights_with_wakes": sum(1 for r in reps if r["wakes"]), "factors": out,
            "late_meal": late_meal_check(con_derived),
            "sources": {src: sum(1 for h in hs if h["source"] == src) for src in ("ring", "oura_export")}}


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="ru.report")
    p.add_argument("--raw", default=os.environ.get("OURA_RAW_DB", "/data/oura.db"))
    p.add_argument("--derived", default=os.environ.get("OURA_DERIVED_DB", "/data/derived.db"))
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("night", "week", "food"):
        sp = sub.add_parser(name)
        sp.add_argument("day", nargs="?")
    sub.add_parser("correlate")
    a = p.parse_args(argv)
    if not os.path.exists(a.derived):
        print(f"error: {a.derived} not found — no nights yet", file=sys.stderr)
        return 2
    der = sqlite3.connect(a.derived)
    raw = sqlite3.connect(f"file:{a.raw}?mode=ro", uri=True) if os.path.exists(a.raw) \
        else sqlite3.connect(":memory:")
    try:
        nights = _nights(der) if _table_exists(der, "sleep_scores") else []
        if a.cmd == "correlate":
            res = correlate(der, raw) if history_nights(der) else {
                "n": 0, "early": True, "nights_with_wakes": 0, "factors": {},
                "late_meal": late_meal_check(der),
                "sources": {"ring": 0, "oura_export": 0}}
        elif a.cmd == "food":
            res = food_report(der, raw, a.day or datetime.now(tz()).date().isoformat())
            if res is None:
                print("error: no food plan — раздел «Питание» выключен", file=sys.stderr)
                return 2
        else:
            day = a.day or (nights[-1] if nights else None)
            if day is None:
                print("error: no nights yet", file=sys.stderr)
                return 2
            res = night_report(der, raw, day) if a.cmd == "night" else week_report(der, raw, day)
    except (KeyError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    finally:
        der.close()
        raw.close()
    json.dump(res, sys.stdout, ensure_ascii=False, indent=1)
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
