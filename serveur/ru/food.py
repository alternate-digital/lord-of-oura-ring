"""Питание, этап 1 (дизайн 10.12): вес и линия к цели, зоны, запас удовольствий,
отметки «из запаса» / «гости» / «+1», свои правила «если…, то…».

Раздел выключен, пока нет food_plan (сборка открытая). Дни — по МСК, неделя запаса — пн–вс
по полю day отметки (отметка за воскресенье, отправленная в понедельник, — в прошлую неделю).
CLI: python -m ru.food plan | weight | mark | rule-add | late-meal-show | show (см. main).
"""
import argparse
import json
import os
import re
import sqlite3
import statistics
import sys
import time
from datetime import date, datetime, timedelta

from fastapi import APIRouter, HTTPException, Request
from fastapi.concurrency import run_in_threadpool

from ru.diary import MAX_AGE_DAYS as PHONE_DAYS
from ru.i18n import dm, plural, t, tz
from ru.ingest_phone import check_token, derived_path
from ru.schema import ensure_ru_schema

router = APIRouter()

BODY_BOUNDS = {"weight": (30.0, 250.0), "waist": (50.0, 200.0),
               "fat_pct": (3.0, 70.0), "lean_kg": (20.0, 150.0)}
HC_DAYS = 30                  # глубина истории Health Connect одним заходом
SOURCES = ("app", "hc", "voice", "tg")
GOAL_MIN, GOAL_MAX = 50.0, 200.0
TREATS_MAX = 14
RULES_MAX = 20
IF_MAX, THEN_MAX = 100, 200
WHAT_MAX = 40                 # метка «из запаса»: сладкое, хлеб/мучное, алкоголь…
PLAN_TEXT_MAX = 100           # «2 кружки»
LIMIT_MAX = 50
AVG_DAYS, AVG_MIN_N = 7, 3
ZONE_GREEN, ZONE_YELLOW = 0.5, 1.0
MARK_KINDS = ("treat", "guests", "plus")   # extra ставит сервер
PLAN_FIELDS = ("goal_kg", "goal_day", "treats_week")

TEXT_EXTRA = "сверх запаса; следующий приём пищи — по плану"
TEXT_LIMIT = "{n} из {l} — дальше безалкогольное или вода"
TEXT_COUNT = "{n} из {l}"

_HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


# ---------------------------------------------------------------- даты

def _date(s: str) -> date:
    try:
        return date.fromisoformat(s)
    except (TypeError, ValueError):
        raise ValueError(f"bad day: {s!r}")


def today_of(now: float) -> str:
    return datetime.fromtimestamp(now, tz()).date().isoformat()


def week_start(day: str) -> str:
    d = _date(day)
    return (d - timedelta(days=d.weekday())).isoformat()


def _day_start(day: str) -> int:
    d = _date(day)
    return int(datetime(d.year, d.month, d.day, tzinfo=tz()).timestamp())


def end_of(day: str) -> int:
    """Конец дня МСК — «сейчас» для разбора уже прошедшего дня."""
    return _day_start((_date(day) + timedelta(days=1)).isoformat()) - 1


def morning_of(day: str) -> int:
    """08:00 МСК — «сейчас» для утренней строки: стресс этого дня ещё не накоплен."""
    return _day_start(day) + 8 * 3600


# ---------------------------------------------------------------- план

def plan(der) -> dict | None:
    row = der.execute("SELECT start_day, start_kg, goal_kg, goal_day, treats_week FROM food_plan"
                      " WHERE id = 1").fetchone()
    if not row:
        return None
    return {"start_day": row[0], "start_kg": row[1], "goal_kg": row[2], "goal_day": row[3],
            "treats_week": row[4]}


def _num(v, lo, hi, name) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not lo <= v <= hi:
        raise ValueError(f"{name} must be in {lo}…{hi}")
    return float(v)


def _plan_row(start_day, start_kg, goal_kg, goal_day, treats_week, now) -> tuple:
    _date(start_day)
    if _date(goal_day) <= _date(today_of(now)) or _date(goal_day) <= _date(start_day):
        raise ValueError("goal_day must be later than today")
    lo, hi = BODY_BOUNDS["weight"]
    start_kg = _num(start_kg, lo, hi, "start_kg")
    goal_kg = _num(goal_kg, GOAL_MIN, GOAL_MAX, "goal_kg")
    if isinstance(treats_week, bool) or not isinstance(treats_week, int) or not 0 <= treats_week <= TREATS_MAX:
        raise ValueError(f"treats_week must be an integer in 0…{TREATS_MAX}")
    return (start_day, start_kg, goal_kg, goal_day, treats_week, int(now))


def _write_plan(der, row: tuple) -> None:
    der.execute("INSERT OR REPLACE INTO food_plan VALUES (1, ?, ?, ?, ?, ?, ?)", row)


def set_plan(der, start_day, start_kg, goal_kg, goal_day, treats_week=3, now=None) -> dict:
    now = time.time() if now is None else now
    _write_plan(der, _plan_row(start_day, start_kg, goal_kg, goal_day, treats_week, now))
    der.commit()
    return plan(der)


def line_at(p: dict, day: str) -> float:
    """Прямая (start_day, start_kg) → (goal_day, goal_kg); после goal_day — goal_kg."""
    d, s, g = _date(day), _date(p["start_day"]), _date(p["goal_day"])
    if d >= g:
        return float(p["goal_kg"])
    if d <= s:
        return float(p["start_kg"])
    return p["start_kg"] + (p["goal_kg"] - p["start_kg"]) * (d - s).days / (g - s).days


def zone_of(d: float) -> str:
    if d <= ZONE_GREEN:
        return "green"
    return "yellow" if d <= ZONE_YELLOW else "red"


ZONE_TEXT = {"green": "зелёная", "yellow": "жёлтая", "red": "красная"}


# ---------------------------------------------------------------- вес

def put_body(der, day, kind, value, source, now) -> bool:
    """Пишет замер дня; False — HC не перезаписывает ручной ввод того же дня."""
    _date(day)
    if kind not in BODY_BOUNDS:
        raise ValueError(f"kind must be one of {sorted(BODY_BOUNDS)}")
    if source not in SOURCES:
        raise ValueError(f"source must be one of {SOURCES}")
    value = _num(value, *BODY_BOUNDS[kind], kind)
    if source == "hc":
        row = der.execute("SELECT source FROM body WHERE day = ? AND kind = ?", (day, kind)).fetchone()
        if row and row[0] != "hc":
            return False
    der.execute("INSERT OR REPLACE INTO body VALUES (?, ?, ?, ?, ?)",
                (day, kind, round(value, 2), source, int(now)))
    der.commit()
    return True


def weight_state(der, day: str) -> dict:
    """Средняя за 7 дней (≥ 3 значения, иначе последнее и sparse), линия, d и зона."""
    _date(day)
    st = {"avg": None, "last": None, "last_day": None, "sparse": None, "line": None, "zone": None,
          "d": None}
    p = plan(der)
    if p:
        st["line"] = round(line_at(p, day), 2)
    last = der.execute("SELECT day, value FROM body WHERE kind = 'weight' AND day <= ?"
                       " ORDER BY day DESC LIMIT 1", (day,)).fetchone()
    if not last:
        return st
    st["last_day"], st["last"] = last
    lo = (_date(day) - timedelta(days=AVG_DAYS - 1)).isoformat()
    vals = [r[0] for r in der.execute("SELECT value FROM body WHERE kind = 'weight'"
                                      " AND day BETWEEN ? AND ?", (lo, day))]
    st["sparse"] = len(vals) < AVG_MIN_N
    st["avg"] = st["last"] if st["sparse"] else round(sum(vals) / len(vals), 2)
    if p:
        st["d"] = round(st["avg"] - st["line"], 2)
        st["zone"] = zone_of(st["d"])
    return st


# ---------------------------------------------------------------- состав тела

COMP_DAYS = 7                  # окно недели: [day−6, day] и [day−13, day−7]
COMP_MIN_N = 3


def _comp_window(der, kind: str, lo: str, hi: str) -> list[float]:
    return [r[0] for r in der.execute("SELECT value FROM body WHERE kind = ? AND day BETWEEN ? AND ?",
                                      (kind, lo, hi))]


def _fat_kg_window(der, lo: str, hi: str) -> list[float]:
    """Жир в кг по дням, где есть и вес, и процент жира."""
    return [w * f / 100 for w, f in der.execute(
        "SELECT w.value, f.value FROM body w JOIN body f"
        " ON f.day = w.day AND f.kind = 'fat_pct'"
        " WHERE w.kind = 'weight' AND w.day BETWEEN ? AND ?", (lo, hi))]


def _comp(cur: list[float], prev: list[float]) -> dict:
    avg = round(sum(cur) / len(cur), 1) if cur else None
    prev_avg = round(sum(prev) / len(prev), 1) if prev else None
    delta = round(avg - prev_avg, 1) if len(cur) >= COMP_MIN_N and len(prev) >= COMP_MIN_N else None
    return {"avg": avg, "n": len(cur), "prev_avg": prev_avg, "prev_n": len(prev), "delta": delta}


def composition_state(der, day: str) -> dict | None:
    """Среднее за неделю против прошлой по жиру, сухой массе и жиру в кг; None — замеров нет."""
    d = _date(day)
    cur_lo, prev_hi = (d - timedelta(days=COMP_DAYS - 1)).isoformat(), (d - timedelta(days=COMP_DAYS)).isoformat()
    prev_lo = (d - timedelta(days=2 * COMP_DAYS - 1)).isoformat()
    st = {"fat_pct": _comp(_comp_window(der, "fat_pct", cur_lo, day),
                           _comp_window(der, "fat_pct", prev_lo, prev_hi)),
          "lean_kg": _comp(_comp_window(der, "lean_kg", cur_lo, day),
                           _comp_window(der, "lean_kg", prev_lo, prev_hi)),
          "fat_kg": _comp(_fat_kg_window(der, cur_lo, day), _fat_kg_window(der, prev_lo, prev_hi))}
    if not (st["fat_pct"]["n"] or st["fat_pct"]["prev_n"]
            or st["lean_kg"]["n"] or st["lean_kg"]["prev_n"]):
        return None
    st["sparse"] = st["fat_pct"]["n"] < COMP_MIN_N and st["lean_kg"]["n"] < COMP_MIN_N
    dl, df = st["lean_kg"]["delta"], st["fat_kg"]["delta"]
    st["muscle_warning"] = dl is not None and df is not None and dl <= -0.3 and -dl > -df
    st["warning_text"] = t("food.muscle_warning") if st["muscle_warning"] else None
    return st


# ---------------------------------------------------------------- отметки

def treats(der, day: str) -> dict:
    p = plan(der)
    week = p["treats_week"] if p else 0
    ws = week_start(day)
    we = (_date(ws) + timedelta(days=6)).isoformat()
    used = der.execute("SELECT COUNT(*) FROM food_marks WHERE kind = 'treat' AND day BETWEEN ? AND ?",
                       (ws, we)).fetchone()[0]
    return {"week": week, "used": used, "left": max(0, week - used)}


def _guests_what(what) -> dict:
    if not isinstance(what, dict):
        raise ValueError("guests what must be an object {at, plan, limit}")
    at, pl, lim = what.get("at"), what.get("plan"), what.get("limit")
    if at is not None and (not isinstance(at, str) or not _HHMM.match(at)):
        raise ValueError("at must be HH:MM or null")
    if pl is not None and (not isinstance(pl, str) or len(pl) > PLAN_TEXT_MAX):
        raise ValueError(f"plan must be a string ≤ {PLAN_TEXT_MAX} or null")
    if lim is not None and (isinstance(lim, bool) or not isinstance(lim, int) or not 1 <= lim <= LIMIT_MAX):
        raise ValueError(f"limit must be an integer in 1…{LIMIT_MAX} or null")
    return {"at": at, "plan": pl or None, "limit": lim}


def _label(what) -> str:
    what = "" if what is None else what
    if not isinstance(what, str) or len(what) > WHAT_MAX:
        raise ValueError(f"what must be a string ≤ {WHAT_MAX}")
    return what.strip()


def guests(der, day: str) -> dict | None:
    """Последняя отметка «гости» дня и число «+1» после неё."""
    row = der.execute("SELECT id, what FROM food_marks WHERE day = ? AND kind = 'guests'"
                      " ORDER BY id DESC LIMIT 1", (day,)).fetchone()
    if not row:
        return None
    count = der.execute("SELECT COUNT(*) FROM food_marks WHERE day = ? AND kind = 'plus' AND id > ?",
                        (day, row[0])).fetchone()[0]
    return {**json.loads(row[1]), "count": count}


def _plus_text(der, day: str) -> str:
    g = guests(der, day)
    if g is None:
        n = der.execute("SELECT COUNT(*) FROM food_marks WHERE day = ? AND kind = 'plus'",
                        (day,)).fetchone()[0]
        return str(n)
    n, lim = g["count"], g["limit"]
    if not lim:
        return str(n)
    return (TEXT_LIMIT if n >= lim else TEXT_COUNT).format(n=n, l=lim)


def add_mark(der, day, kind, what, source, now) -> dict:
    _date(day)
    if kind not in MARK_KINDS:
        raise ValueError(f"kind must be one of {MARK_KINDS}")
    if source not in SOURCES:
        raise ValueError(f"source must be one of {SOURCES}")
    if kind == "guests":
        stored = json.dumps(_guests_what(what), ensure_ascii=False)
    elif kind == "treat":
        stored = _label(what)
        if treats(der, day)["left"] == 0:
            kind = "extra"
    else:
        stored = ""
    cur = der.execute("INSERT INTO food_marks (day, at_unix, kind, what, source) VALUES (?, ?, ?, ?, ?)",
                      (day, int(now), kind, stored, source))
    der.commit()
    text = None
    if kind == "extra":
        text = TEXT_EXTRA
    elif kind == "plus":
        text = _plus_text(der, day)
    return {"id": cur.lastrowid, "kind": kind, "text": text, "treats": treats(der, day)}


def set_mark_what(der, mark_id: int, what) -> bool:
    """Метка к уже записанной отметке «из запаса» (сладкое, хлеб/мучное…)."""
    cur = der.execute("UPDATE food_marks SET what = ? WHERE id = ? AND kind IN ('treat', 'extra')",
                      (_label(what), mark_id))
    der.commit()
    return cur.rowcount > 0


def del_mark(der, mark_id: int, today: str) -> bool:
    """Отмена ошибочного касания — только отметки сегодняшнего дня."""
    cur = der.execute("DELETE FROM food_marks WHERE id = ? AND day = ?", (mark_id, today))
    der.commit()
    return cur.rowcount > 0


def marks(der, day: str) -> list[dict]:
    out = []
    for i, kind, what, at in der.execute("SELECT id, kind, what, at_unix FROM food_marks WHERE day = ?"
                                         " ORDER BY id", (day,)):
        out.append({"id": i, "kind": kind, "what": json.loads(what) if kind == "guests" else what,
                    "at": at})
    return out


# ---------------------------------------------------------------- серия

FREEZES_PER_MONTH = 2


def streak_done(der, day: str) -> None:
    """День засчитан серией (дневник сохранён); коммитит вызывающий."""
    _date(day)
    der.execute("INSERT OR IGNORE INTO streak (day, kind) VALUES (?, 'done')", (day,))


def streak_calc(done: set, today: str, per_month: int = FREEZES_PER_MONTH) -> dict:
    """Серия по дням с дневником; пропуск закрывает заморозка, если в его месяце они ещё есть.

    Идём от первого дня done до вчера: пропуск при текущей серии тратит заморозку месяца
    (календарного, МСК) и день всё равно считается, а без заморозки обнуляет серию.
    Сегодняшний пропуск — ещё не пропуск.
    """
    _date(today)
    days = [d for d in done if d <= today]
    if not days:
        return {"current": 0, "best": 0, "freezes_left": per_month, "today_done": False,
                "frozen": []}
    used: dict[str, int] = {}
    frozen: list[str] = []
    current = best = 0
    d, stop = _date(min(days)), _date(today) - timedelta(days=1)
    while d <= stop:
        month = d.isoformat()[:7]
        if d.isoformat() in done:
            current += 1
        elif current and used.get(month, 0) < per_month:
            used[month] = used.get(month, 0) + 1
            frozen.append(d.isoformat())
            current += 1
        else:
            current = 0
        best = max(best, current)
        d += timedelta(days=1)
    today_done = today in done
    if today_done:
        current += 1
        best = max(best, current)
    return {"current": current, "best": best, "freezes_left": per_month - used.get(today[:7], 0),
            "today_done": today_done, "frozen": frozen}


def streak(der, today: str) -> dict:
    done = {r[0] for r in der.execute("SELECT day FROM streak WHERE kind = 'done' AND day <= ?",
                                      (today,))}
    return streak_calc(done, today)


# ---------------------------------------------------------------- правила

def rules(der, active_only=True) -> list[dict]:
    q = "SELECT id, if_text, then_text, active FROM food_rules"
    if active_only:
        q += " WHERE active = 1"
    return [{"id": i, "if": a, "then": b, "active": bool(act)}
            # nosemgrep: python.sqlalchemy.security.sqlalchemy-execute-raw-query.sqlalchemy-execute-raw-query
            for i, a, b, act in der.execute(q + " ORDER BY sort, id")]  # constant query text


def _rule(if_text, then_text) -> tuple[str, str]:
    if_text = "" if if_text is None else if_text
    if not isinstance(if_text, str) or len(if_text.strip()) > IF_MAX:
        raise ValueError(f"if must be a string ≤ {IF_MAX}")
    if not isinstance(then_text, str) or not 1 <= len(then_text.strip()) <= THEN_MAX:
        raise ValueError(f"then must be a string of 1…{THEN_MAX}")
    return if_text.strip(), then_text.strip()


def add_rule(der, if_text, then_text, now=None) -> dict:
    a, b = _rule(if_text, then_text)
    n, top = der.execute("SELECT COUNT(*), COALESCE(MAX(sort), 0) FROM food_rules").fetchone()
    if n >= RULES_MAX:
        raise ValueError(f"no more than {RULES_MAX} rules")
    cur = der.execute("INSERT INTO food_rules (if_text, then_text, sort, active, updated_unix)"
                      " VALUES (?, ?, ?, 1, ?)", (a, b, top + 1, int(now or time.time())))
    der.commit()
    return {"id": cur.lastrowid, "if": a, "then": b, "active": True}


def _rule_rows(items, now) -> list[tuple]:
    if not isinstance(items, list) or len(items) > RULES_MAX:
        raise ValueError(f"rules must be a list of ≤ {RULES_MAX}")
    rows = []
    for i, it in enumerate(items):
        if not isinstance(it, dict):
            raise ValueError("rule must be an object {if, then, active}")
        a, b = _rule(it.get("if"), it.get("then"))
        rows.append((a, b, i + 1, 0 if it.get("active") is False else 1, int(now or time.time())))
    return rows


def _write_rules(der, rows: list[tuple]) -> None:
    der.execute("DELETE FROM food_rules")
    der.executemany("INSERT INTO food_rules (if_text, then_text, sort, active, updated_unix)"
                    " VALUES (?, ?, ?, ?, ?)", rows)


def replace_rules(der, items, now=None) -> list[dict]:
    """Весь список из приложения: [{if, then, active?}]; вне границ — ValueError, база не тронута."""
    rows = _rule_rows(items, now)
    _write_rules(der, rows)
    der.commit()
    return rules(der, active_only=False)


# ---------------------------------------------------------------- риск дня

RISK_SLEEP_MIN = 360          # сон короче 6 ч — уже недосып
RISK_SLEEP_DIFF_MIN = 60      # …или на час меньше личной нормы
RISK_BED_DIFF_MIN = 60
RISK_GUESTS = 2
TEXT_SLEEP = "недосып: аппетит обычно выше на 250–400 ккал"
REASON_STRESS = "стресс днём"
REASON_GUESTS = "сегодня гости"
REASON_LATE_BED = "поздний отбой"
LEVELS = ("low", "mid", "high")


def risk_score(sleep_min, norm_min, stressed, guests, bed_late_min) -> dict:
    """Риск трудного дня: 0 — low, 1 — mid, ≥ 2 — high; причины по-русски, в порядке важности."""
    reasons, score = [], 0
    if sleep_min is not None and (
            sleep_min < RISK_SLEEP_MIN
            or (norm_min is not None and norm_min - sleep_min >= RISK_SLEEP_DIFF_MIN)):
        reasons.append(TEXT_SLEEP)
        score += 1
    if stressed:
        reasons.append(REASON_STRESS)
        score += 1
    if guests:
        reasons.append(REASON_GUESTS)
        score += RISK_GUESTS
    if bed_late_min is not None and bed_late_min >= RISK_BED_DIFF_MIN:
        reasons.append(REASON_LATE_BED)
        score += 1
    return {"level": LEVELS[min(score, 2)], "reasons": reasons}


def _minute_of(hhmm: str) -> int:
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def _bed_late(bedtime, usual) -> int | None:
    """Насколько отбой позже обычного, минуты (по кругу суток; раньше — отрицательно)."""
    if not bedtime or not usual:
        return None
    d = (_minute_of(bedtime) - _minute_of(usual)) % 1440
    return d - 1440 if d > 720 else d


def risk(der, raw, day, now) -> dict:
    """Собирает входы риска: сон прошлой ночи (кольцо или выгрузка Oura), стресс дня, гости, отбой."""
    from ru import report, stress

    d = _date(day)
    night = {h["night"]: h for h in report.history_nights(der)}.get(day) or {}
    norm = report.norms(der, day)
    stressed = False
    t0 = int(datetime(d.year, d.month, d.day, 8, tzinfo=tz()).timestamp())
    if now > t0:
        stressed = bool(stress.stress_episodes(raw, der, t0, int(now)).get("episodes"))
    return risk_score(night.get("total_min"), norm.get("total_min"), stressed,
                      guests(der, day) is not None, _bed_late(night.get("bedtime"), norm.get("bedtime")))


# ---------------------------------------------------------------- поздний ужин

LATE_MEAL_DIFF_H = 1.5
LATE_MEAL_N = 7


def _recovery(der, night) -> float | None:
    row = der.execute("SELECT recovery_index FROM sleep_scores WHERE night = ?", (night,)).fetchone()
    return None if not row or row[0] is None else float(row[0])


def late_meal_sig(der, night) -> bool | None:
    """recovery_index ночи меньше медианы прошлых 60 ночей на 1,5 ч и более.

    None — у ночи нет индекса или меньше 7 ночей для медианы.
    """
    cur = _recovery(der, night)
    if cur is None:
        return None
    vals = [v for (v,) in der.execute(
        "SELECT recovery_index FROM sleep_scores WHERE night < ? AND recovery_index IS NOT NULL"
        " ORDER BY night DESC LIMIT 60", (night,))]
    if len(vals) < LATE_MEAL_N:
        return None
    return round(statistics.median(vals) - cur, 2) >= LATE_MEAL_DIFF_H


def late_meal_show(der) -> bool:
    row = der.execute("SELECT value FROM food_settings WHERE key = 'late_meal_show'").fetchone()
    return bool(row) and row[0] == "1"


def set_late_meal_show(der, on) -> bool:
    """Флаг показа строки «похоже, вчера был поздний ужин» — включается вручную после проверки."""
    der.execute("INSERT OR REPLACE INTO food_settings VALUES ('late_meal_show', ?)",
                ("1" if on else "0",))
    der.commit()
    return bool(on)


# ---------------------------------------------------------------- подсказки

FOOD_HINTS = ("food_guests", "food_risk", "food_party", "food_weight")
FOOD_APP_ONLY = FOOD_HINTS + ("streak_wait", "streak_milestone")
FOOD_KINDS = FOOD_APP_ONLY + ("food_review",)
FOOD_PER_DAY = 2
FOOD_WINDOW = (8 * 60, 22 * 60 + 30)    # 08:00–22:30 МСК
GUESTS_LEAD_MIN = 30
GUESTS_AT = (18, 30)
RISK_AT = (18, 30)
PARTY_AFTER_MIN = 90
WEIGHT_AT = (9, 0)
WAIT_AT = (22, 45)
REVIEW_AT = (22, 30)
MILESTONES = (7, 30, 100, 365)


def _midnight(day: str) -> int:
    d = _date(day)
    return int(datetime(d.year, d.month, d.day, tzinfo=tz()).timestamp())


def _seen(der, kind, key) -> bool:
    """Событие уже отмечено в Telegram или записано в ленту приложения."""
    try:
        if der.execute("SELECT 1 FROM notify_log WHERE kind = ? AND key = ?", (kind, key)).fetchone():
            return True
        return der.execute("SELECT 1 FROM app_alerts WHERE kind = ? AND key = ?",
                           (kind, key)).fetchone() is not None
    except sqlite3.Error:
        return False


def _food_used(der, day: str) -> int:
    """Сколько подсказок про еду уже в ленте за день МСК (лимит общий для всех четырёх)."""
    ph = ",".join("?" * len(FOOD_HINTS))
    start, end = _midnight(day), _midnight((_date(day) + timedelta(days=1)).isoformat())
    try:
        return der.execute(f"SELECT COUNT(*) FROM app_alerts WHERE kind IN ({ph})"  # nosec B608 # only "?" placeholders from code constants, values are bound
                           " AND created_unix >= ? AND created_unix < ?",
                           (*FOOD_HINTS, start, end)).fetchone()[0]
    except sqlite3.Error:
        return 0


def _guests_mark(der, day: str) -> dict | None:
    """Последняя отметка «гости» с временем касания (для застолья через 90 мин)."""
    row = der.execute("SELECT id, at_unix, what FROM food_marks WHERE day = ? AND kind = 'guests'"
                      " ORDER BY id DESC LIMIT 1", (day,)).fetchone()
    if not row:
        return None
    return {"id": row[0], "at_unix": row[1], **json.loads(row[2])}


def _rule_then(rs, needle) -> str | None:
    for r in rs:
        if needle in (r["if"] or "").lower():
            return r["then"]
    return None


def _no_weight_2d(der, day: str) -> bool:
    d = _date(day)
    days = ((d - timedelta(days=1)).isoformat(), (d - timedelta(days=2)).isoformat())
    return der.execute("SELECT 1 FROM body WHERE kind = 'weight' AND day IN (?, ?) LIMIT 1",
                       days).fetchone() is None


def _guests_due(day: str, g: dict) -> int:
    if g["at"]:
        return _midnight(day) + _minute_of(g["at"]) * 60
    return int(g["at_unix"])


def alerts(der, raw, now) -> list:
    """События питания: подсказки в ленту приложения и вечерний разбор для Telegram.

    Подсказок про еду — не больше FOOD_PER_DAY строк app_alerts за день МСК, только
    08:00–22:30; кандидат вне окна не создаётся и не досылается. Серия и разбор — вне лимита.
    """
    p = plan(der)
    if not p:
        return []
    day = today_of(now)
    now_dt = datetime.fromtimestamp(now, tz())
    minute = now_dt.hour * 60 + now_dt.minute
    rs = rules(der)
    items = []

    if FOOD_WINDOW[0] <= minute <= FOOD_WINDOW[1]:
        used = _food_used(der, day)
        g = _guests_mark(der, day)

        def hint(kind, text):
            nonlocal used
            if used >= FOOD_PER_DAY or _seen(der, kind, day):
                return
            items.append({"kind": kind, "key": day, "text": text})
            used += 1

        guests_from = (_midnight(day) + _minute_of(g["at"]) * 60 - GUESTS_LEAD_MIN * 60 if g and g["at"]
                       else _midnight(day) + (GUESTS_AT[0] * 60 + GUESTS_AT[1]) * 60)
        if g and now >= guests_from:
            then = _rule_then(rs, "гост") or (rs[0]["then"] if rs else None)
            hint("food_guests", t("ev.food_guests", rule=then) if then
                 else t("ev.food_guests_plain"))
        if not g and minute >= RISK_AT[0] * 60 + RISK_AT[1]:
            r = risk(der, raw, day, now)
            reasons = ", ".join(r["reasons"])
            if r["level"] == "high":
                then = _rule_then(rs, "устал")
                hint("food_risk", t("ev.food_risk", reasons=reasons, rule=then) if then
                     else t("ev.food_risk_plain", reasons=reasons))
        if g and g["limit"] and now >= _guests_due(day, g) + PARTY_AFTER_MIN * 60:
            hint("food_party", t("ev.food_party", l=g["limit"]))
        if minute >= WEIGHT_AT[0] * 60 + WEIGHT_AT[1] and _no_weight_2d(der, day):
            hint("food_weight", t("ev.food_weight"))

    st = streak(der, day)
    n = st["current"]
    if st["today_done"] and n in MILESTONES:
        key = f"{n}:{day}"
        if not _seen(der, "streak_milestone", key):
            items.append({"kind": "streak_milestone", "key": key,
                          "text": t("ev.streak_milestone", n=n, days=plural("days", n))})
    if minute >= WAIT_AT[0] * 60 + WAIT_AT[1] and not st["today_done"] and n > 0:
        if not _seen(der, "streak_wait", day):
            items.append({"kind": "streak_wait", "key": day,
                          "text": t("ev.streak_wait", n=n, days=plural("days", n))})
    if st["today_done"] or minute >= REVIEW_AT[0] * 60 + REVIEW_AT[1]:
        if not _seen(der, "food_review", day):
            items.append({"kind": "food_review", "key": day,
                          "text": t("ev.food", d=dm(_date(day)))})
    return items


# ---------------------------------------------------------------- приложение

class Conflict(Exception):
    """409: раздел выключен (нет плана) или для плана нет веса."""


def _phone_day(day, now, days=PHONE_DAYS) -> str:
    """День из приложения — сегодня или до days назад (у дневника — MAX_AGE_DAYS)."""
    if not isinstance(day, str):
        raise ValueError("day must be YYYY-MM-DD")
    t = _date(today_of(now))
    if not t - timedelta(days=days) <= _date(day) <= t:
        raise ValueError(f"day must be within {days} days before today")
    return day


def today(der, raw, now) -> dict | None:
    """Блок food для /ingest/today; None — раздел выключен."""
    p = plan(der)
    if not p:
        return None
    day = today_of(now)
    g = guests(der, day)
    show = late_meal_show(der)
    return {"weight": weight_state(der, day),
            "body": composition_state(der, day),
            "plan": {"goal_kg": p["goal_kg"], "goal_day": p["goal_day"]},
            "treats": treats(der, day), "marks_today": marks(der, day),
            "guests_today": (g["at"] or True) if g else None, "guests": g,
            "rules": rules(der),
            "risk": risk(der, raw, day, now),
            "late_meal": {"show": show, "sig": late_meal_sig(der, day) if show else None},
            "streak": streak(der, day)}


def post_body(der, body: dict, now) -> dict:
    source = body.get("source", "app")
    day = _phone_day(body.get("day"), now, HC_DAYS if source == "hc" else PHONE_DAYS)
    stored = put_body(der, day, body.get("kind"), body.get("value"), source, now)
    return {"stored": stored, "weight": weight_state(der, today_of(now))}


def post_mark(der, body: dict, now) -> dict:
    if not plan(der):
        raise Conflict("food plan is not set")
    day = _phone_day(body.get("day"), now)
    return add_mark(der, day, body.get("kind"), body.get("what"), body.get("source", "app"), now)


def settings_of(der) -> dict:
    p = plan(der) or {k: None for k in ("start_day", "start_kg", "goal_kg", "goal_day", "treats_week")}
    return {**p, "rules": rules(der, active_only=False)}


def save_settings(der, body: dict, now) -> dict:
    """Частичная правка: поля плана и/или весь список правил; всё проверяется до записи."""
    rows = _rule_rows(body["rules"], now) if "rules" in body else None
    prow = None
    if any(k in body for k in PLAN_FIELDS):
        p = plan(der)
        if p is None:
            if "goal_kg" not in body or "goal_day" not in body:
                raise ValueError("goal_kg and goal_day are required to start the plan")
            last = weight_state(der, today_of(now))["last"]
            if last is None:
                raise Conflict("no weight yet: enter today's weight first")
            p = {"start_day": today_of(now), "start_kg": last, "treats_week": 3}
        p = {**p, **{k: body[k] for k in PLAN_FIELDS if k in body}}
        prow = _plan_row(p["start_day"], p["start_kg"], p["goal_kg"], p["goal_day"], p["treats_week"],
                         now)
    with der:
        if prow:
            _write_plan(der, prow)
        if rows is not None:
            _write_rules(der, rows)
    return settings_of(der)


def _der():
    der = sqlite3.connect(derived_path(), timeout=15)
    ensure_ru_schema(der)
    return der


def _call(fn, *args):
    der = _der()
    try:
        return fn(der, *args)
    finally:
        der.close()


async def _run(fn, *args):
    try:
        return await run_in_threadpool(_call, fn, *args)
    except ValueError as e:
        raise HTTPException(422, str(e))
    except Conflict as e:
        raise HTTPException(409, str(e))


async def _json_body(request: Request) -> dict:
    try:
        body = await request.json()
    except ValueError:
        raise HTTPException(422, "JSON expected")
    if not isinstance(body, dict):
        raise HTTPException(422, "JSON object expected")
    return body


@router.post("/ingest/body")
async def http_body(request: Request):
    check_token(request)
    return await _run(post_body, await _json_body(request), time.time())


@router.post("/ingest/food/mark")
async def http_mark(request: Request):
    check_token(request)
    return await _run(post_mark, await _json_body(request), time.time())


def _mark_what(der, mark_id, what):
    if not set_mark_what(der, mark_id, what):
        raise LookupError
    return {"ok": True}


def _mark_del(der, mark_id, now):
    if not del_mark(der, mark_id, today_of(now)):
        raise LookupError
    return {"ok": True}


@router.post("/ingest/food/mark/{mark_id}")
async def http_mark_what(mark_id: int, request: Request):
    check_token(request)
    body = await _json_body(request)
    try:
        return await _run(_mark_what, mark_id, body.get("what"))
    except LookupError:
        raise HTTPException(404, "mark not found")


@router.delete("/ingest/food/mark/{mark_id}")
async def http_mark_del(mark_id: int, request: Request):
    check_token(request)
    try:
        return await _run(_mark_del, mark_id, time.time())
    except LookupError:
        raise HTTPException(404, "mark not found from today")


@router.get("/ingest/food/settings")
async def http_settings(request: Request):
    check_token(request)
    return await _run(settings_of)


@router.post("/ingest/food/settings")
async def http_settings_save(request: Request):
    check_token(request)
    return await _run(save_settings, await _json_body(request), time.time())


# ---------------------------------------------------------------- CLI

def _kg(s: str) -> float:
    try:
        return float(s.replace(",", "."))
    except ValueError:
        raise ValueError(f"bad number: {s!r}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="ru.food")
    ap.add_argument("--db", default=os.environ.get("OURA_DERIVED_DB", "/data/derived.db"))
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("plan")
    for a in ("start_day", "start_kg", "goal_kg", "goal_day"):
        p.add_argument(a)
    p.add_argument("treats", nargs="?", type=int, default=3)
    w = sub.add_parser("weight")
    w.add_argument("day")
    w.add_argument("kg")
    w.add_argument("source", nargs="?", default="tg")
    m = sub.add_parser("mark")
    m.add_argument("day")
    m.add_argument("kind", choices=("treat", "guests"))
    m.add_argument("what", nargs="?", default="")
    r = sub.add_parser("rule-add")
    r.add_argument("if_text")
    r.add_argument("then_text")
    lm = sub.add_parser("late-meal-show")
    lm.add_argument("value", choices=("0", "1"))
    s = sub.add_parser("show")
    s.add_argument("day", nargs="?")
    args = ap.parse_args(argv)
    con = sqlite3.connect(args.db, timeout=15)
    ensure_ru_schema(con)
    now = time.time()
    try:
        if args.cmd == "plan":
            out = set_plan(con, args.start_day, _kg(args.start_kg), _kg(args.goal_kg), args.goal_day,
                           args.treats, now)
        elif args.cmd == "weight":
            put_body(con, args.day, "weight", _kg(args.kg), args.source, now)
            out = weight_state(con, args.day)
        elif args.cmd == "mark":
            what = args.what
            if args.kind == "guests":
                what = json.loads(what) if what else {"at": None, "plan": None, "limit": None}
            out = add_mark(con, args.day, args.kind, what, "tg", now)
        elif args.cmd == "rule-add":
            out = add_rule(con, args.if_text, args.then_text, now)
        elif args.cmd == "late-meal-show":
            out = {"late_meal_show": set_late_meal_show(con, args.value == "1")}
        else:
            day = args.day or today_of(now)
            out = {"day": day, "plan": plan(con), "weight": weight_state(con, day),
                   "treats": treats(con, day), "guests": guests(con, day), "marks": marks(con, day),
                   "rules": rules(con)}
        print(json.dumps(out, ensure_ascii=False))
    except ValueError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    finally:
        con.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
