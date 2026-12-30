"""Активность в баллах: день, пульсовая добавка, отрезки нагрузки, неделя (дизайн 09.12).

Балл дня = medium_min + 2·high_min из activity_daily; пульсовая добавка — минуты MET 1,5–3
вне сна/отдыха с пульсом ≥ 64 % HRmax (+1) и ≥ 77 % (+2), HRmax = 220 − возраст.
Неделя — с понедельника 04:00 МСК, день активности 04:00–03:59 (oura_core.activity_day).
"""
import os
import sqlite3
import time
from datetime import date, datetime, timedelta

from fastapi import APIRouter, HTTPException, Request
from fastapi.concurrency import run_in_threadpool

import oura_core
from ru.factors import add_factors, remove_factor
from ru.i18n import tz
from ru.ingest_phone import check_token, derived_path
from ru.schema import ensure_ru_schema

router = APIRouter()

GOAL_DEFAULT = 600
GOAL_MIN, GOAL_MAX = 50, 3000
AGE_MIN, AGE_MAX = 10, 100

MET_MODERATE, MET_VIGOROUS = 3.0, 6.0   # классы интенсивности Oura
MET_BONUS_MIN = 1.5                     # ниже — сидячий стресс, не движение
HR_MODERATE, HR_VIGOROUS = .64, .77     # доли HRmax (ВОЗ/ACSM)
HR_MAX_BASE = 220

SEG_MET = 3.0            # отрезок нагрузки: MET ≥ 3
SEG_GAP_S = 600          # разрыв внутри отрезка ≤ 10 мин
SEG_MIN_S = 300          # отрезок короче 5 мин не отрезок (правило авторов)
SEG_MIN_N = 4            # и меньше 4 минут данных тоже
SEG_SHOW_MIN = 15        # в выдачу — только отрезки ≥ 15 мин (мелкие — шум)
LABEL_TOL_S = 600        # метка привязана к началу отрезка ± 10 мин

IDLE_PTS = 10            # «день без нагрузки»: меньше 10 баллов
WORN_FULL_MIN = 480      # …при ношении ≥ 8 ч (иначе кольцо просто не носили)
WEEK_S = 7 * 24 * 3600

KINDS = ("house", "walk", "workout", "other")   # что это было
WHO_TEXT = ("ВОЗ рекомендует взрослым не меньше 150 минут умеренной или 75 минут интенсивной"
            " нагрузки в неделю — это 150 баллов.")


def _one(con, sql, args=()):
    try:
        return con.execute(sql, args).fetchone()
    except sqlite3.Error:
        return None


def _rows(con, sql, args=()):
    try:
        return con.execute(sql, args).fetchall()
    except sqlite3.Error:
        return []


def settings(der) -> dict:
    """Цель недели, возраст, дублирование в Telegram (значения по умолчанию, если пусто)."""
    st = _one(der, "SELECT week_goal, tg_notify FROM activity_settings WHERE id=1")
    prof = _one(der, "SELECT age_years FROM user_profile WHERE id=1")
    return {"week_goal": (st[0] if st and st[0] else GOAL_DEFAULT),
            "age": (prof[0] if prof else None),
            "tg_notify": (bool(st[1]) if st and st[1] is not None else True)}


_axis_cache = {}   # ключ состояния events → TimeAxis (как axis_for в oura_web, без его импорта)


def _axis(raw):
    """TimeAxis читает все события кольца — строим один раз, пока events не менялись."""
    key = raw.execute("SELECT MAX(id), COUNT(*) FROM events").fetchone()
    if _axis_cache.get("key") != key:
        _axis_cache.update(key=key, ax=oura_core.TimeAxis(raw))
    return _axis_cache["ax"]


def _minutes(raw, day):
    """Сетка дня: ({минута: MET}, {минута: пульс}) — источники авторов oura_core."""
    t0, t1 = oura_core.activity_day_bounds(day)
    try:
        ax = _axis(raw)
        mets = {t: v["met"] for t, v in oura_core.activity_minutes(raw, ax, t0, t1).items()}
        return mets, oura_core.day_hr_minutes(raw, ax, t0, t1)
    except sqlite3.Error:      # пустая сырая база (до первой синхронизации)
        return {}, {}


def minutes(raw, day):
    """Поминутный MET дня и пульс — для подсказок (notify: «2 ч без движения»)."""
    return _minutes(raw, day)


def _quiet(der, day):
    """Интервалы сна и отдыха, пересекающие день: в них пульсовая добавка не считается."""
    t0, t1 = oura_core.activity_day_bounds(day)
    out = []
    for sql in ("SELECT start_unix, stop_unix FROM sleep_scores WHERE stop_unix > ? AND start_unix < ?",
                "SELECT start_unix, end_unix FROM rests WHERE end_unix > ? AND start_unix < ?"):
        out += [(a, b) for a, b in _rows(der, sql, (t0, t1)) if a is not None and b is not None]
    return out


def hr_bonus(mets, hr, age, quiet=()) -> int | None:
    """Баллы за пульс в минуты MET 1,5–3 вне сна/отдыха; без возраста — None."""
    if age is None:
        return None
    lo, hi = HR_MODERATE * (HR_MAX_BASE - age), HR_VIGOROUS * (HR_MAX_BASE - age)
    total = 0
    for t, met in mets.items():
        if met is None or not MET_BONUS_MIN <= met < MET_MODERATE:
            continue
        bpm = hr.get(t)
        if bpm is None or oura_core.in_intervals(t, quiet):
            continue
        if bpm >= hi:
            total += 2
        elif bpm >= lo:
            total += 1
    return total


def day_points(der, raw, day, age) -> dict:
    """Баллы дня активности: база из activity_daily + пульсовая добавка."""
    r = _one(der, "SELECT worn_min, medium_min, high_min FROM activity_daily WHERE day=?", (day,))
    worn = r[0] if r else None
    base = round((r[1] or 0) + 2 * (r[2] or 0)) if r else 0
    bonus = None
    if age is not None:
        mets, hr = _minutes(raw, day)
        bonus = hr_bonus(mets, hr, age, _quiet(der, day))
    return {"base": base, "hr_bonus": bonus, "points": base + (bonus or 0),
            "worn_min": int(worn) if worn is not None else None}


def find_segments(mets) -> list:
    """Отрезки нагрузки по правилу авторов (/api/activity в oura_web.py): MET ≥ 3,
    разрыв ≤ 10 мин, длина ≥ 5 мин и ≥ 4 минут данных."""
    segs, cur = [], None
    for t in sorted(mets):
        met = mets[t]
        if met is None or met < SEG_MET:
            continue
        pts = 2 if met >= MET_VIGOROUS else 1
        if cur is None or t - cur["_end"] > SEG_GAP_S:
            if cur:
                segs.append(cur)
            cur = {"start": t, "_end": t, "_met_sum": met, "_n": 1, "points": pts}
        else:
            cur["_end"] = t
            cur["_met_sum"] += met
            cur["_n"] += 1
            cur["points"] += pts
    if cur:
        segs.append(cur)
    out = []
    for s in segs:
        if s["_end"] - s["start"] < SEG_MIN_S or s["_n"] < SEG_MIN_N:
            continue
        out.append({"start": s["start"], "end": s["_end"],
                    "min": round((s["_end"] - s["start"]) / 60 + 1),
                    "met": round(s["_met_sum"] / s["_n"], 1), "points": s["points"]})
    return out


def _labels(der, day) -> list:
    return [(a, k) for a, k in _rows(der, "SELECT start_unix, kind FROM activity_labels WHERE day=?", (day,))]


def label_of(labels, start):
    """Метка отрезка: ближайшая к его началу в пределах ± 10 мин, иначе None."""
    near = [(abs(a - start), k) for a, k in labels if abs(a - start) <= LABEL_TOL_S]
    return min(near)[1] if near else None


def segments(der, raw, day) -> list:
    """Отрезки дня ≥ 15 мин с пульсом и меткой (что это было: дом / прогулка / тренировка)."""
    mets, hr = _minutes(raw, day)
    labels = _labels(der, day)
    out = []
    for s in find_segments(mets):
        if s["min"] < SEG_SHOW_MIN:
            continue
        inside = [bpm for t, bpm in hr.items() if s["start"] <= t <= s["end"] + 60]
        out.append({**s,
                    "hr": round(sum(inside) / len(inside)) if inside else None,
                    "hr_max": round(max(inside)) if inside else None,
                    "label": label_of(labels, s["start"])})
    return out


def week_status(points, goal, share, today_pts, yesterday_pts, last2) -> tuple:
    """(status, gap): idle2 > done > on_track > behind; gap = (f·цель − баллы)/цель в 0…1."""
    full = [(p, w) for p, w in last2[:2] if w is not None and w >= WORN_FULL_MIN]
    if len(last2) >= 2 and len(full) == 2 and all(p < IDLE_PTS for p, _ in full):
        return "idle2", _gap(points, goal, share)
    if points >= goal:
        return "done", _gap(points, goal, share)
    if points >= share * goal and (today_pts >= IDLE_PTS or yesterday_pts >= IDLE_PTS):
        return "on_track", _gap(points, goal, share)
    return "behind", _gap(points, goal, share)


def _gap(points, goal, share) -> float:
    return max(0.0, min(1.0, (share * goal - points) / goal))


def week_bounds(now_unix) -> tuple:
    """(понедельник недели, 7 дней, доля прошедшей недели) — день активности с 04:00."""
    day = date.fromisoformat(oura_core.activity_day(now_unix))
    monday = day - timedelta(days=day.weekday())
    days = [(monday + timedelta(days=i)).isoformat() for i in range(7)]
    t0 = oura_core.activity_day_bounds(days[0])[0]
    share = max(0.0, min(1.0, (now_unix - t0) / WEEK_S))
    return monday.isoformat(), days, share


def week(der, raw, now_unix) -> dict:
    """Баллы недели по дням активности; будущие дни — None."""
    st = settings(der)
    start, days, share = week_bounds(now_unix)
    today = oura_core.activity_day(now_unix)
    pts = [day_points(der, raw, d, st["age"])["points"] if d <= today else None for d in days]
    points = sum(p for p in pts if p is not None)
    last2 = []  # два последних полных дня: сегодня в них не входит
    for back in (1, 2):
        d = oura_core.activity_day(now_unix - back * 86400)
        p = day_points(der, raw, d, st["age"])
        last2.append((p["points"], p["worn_min"]))
    idx = days.index(today) if today in days else len(days)
    today_pts = pts[idx] if idx < len(days) and pts[idx] is not None else 0
    # в понедельник вчерашний день — уже прошлая неделя
    yesterday_pts = (pts[idx - 1] or 0) if idx >= 1 else last2[0][0]
    status, gap = week_status(points, st["week_goal"], share, today_pts, yesterday_pts, last2)
    return {"start": start, "goal": st["week_goal"], "points": points, "days": pts,
            "share": share, "status": status, "gap": gap}


# ---------------------------------------------------------------- API приложения

def _raw_path() -> str:
    return os.environ.get("OURA_RAW_DB", "/srv/oura/oura.db")


def _conns():
    """Соединения как у /ingest/today: сырая база только на чтение, отсутствующие — в памяти."""
    der_p, raw_p = derived_path(), _raw_path()
    der = sqlite3.connect(der_p, timeout=15) if os.path.exists(der_p) else sqlite3.connect(":memory:")
    raw = sqlite3.connect(f"file:{raw_p}?mode=ro", uri=True) if os.path.exists(raw_p) \
        else sqlite3.connect(":memory:")
    return der, raw


def _bounded(value, lo, hi, name) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not lo <= value <= hi:
        raise ValueError(f"{name} must be an integer in {lo}…{hi}")
    return value


def settings_json(der) -> dict:
    """Настройки для приложения: цель, возраст, tg_notify и текст ВОЗ."""
    return {**settings(der), "who_text": WHO_TEXT}


def save_settings(der, body: dict, now_unix: int) -> dict:
    """Правит только переданные поля; вне границ — ValueError (422 на эндпоинте)."""
    cur = settings(der)
    goal, age, tg = cur["week_goal"], cur["age"], cur["tg_notify"]
    if "week_goal" in body:
        goal = _bounded(body["week_goal"], GOAL_MIN, GOAL_MAX, "week_goal")
    if "age" in body:
        age = _bounded(body["age"], AGE_MIN, AGE_MAX, "age")
    if "tg_notify" in body:
        v = body["tg_notify"]
        if isinstance(v, bool) or v in (0, 1):
            tg = bool(v)
        else:
            raise ValueError("tg_notify must be true/false or 0/1")
    ensure_ru_schema(der)
    with der:
        der.execute("INSERT INTO activity_settings (id, week_goal, tg_notify, updated_unix)"
                    " VALUES (1, ?, ?, ?) ON CONFLICT(id) DO UPDATE SET"
                    " week_goal=excluded.week_goal, tg_notify=excluded.tg_notify,"
                    " updated_unix=excluded.updated_unix",
                    (goal, int(tg), int(now_unix)))
        if "age" in body:
            # рост/вес/пол — чужие поля профиля, их не трогаем
            der.execute("INSERT INTO user_profile (id, age_years, updated_unix) VALUES (1, ?, ?)"
                        " ON CONFLICT(id) DO UPDATE SET age_years=excluded.age_years,"
                        " updated_unix=excluded.updated_unix", (age, int(now_unix)))
    return settings_json(der)


def _label(start: int, kind: str) -> dict:
    """Ставит метку отрезку, начало которого ближе всего к start (± 10 мин)."""
    if kind not in KINDS:
        raise ValueError(f"unknown kind {kind!r}; known: {', '.join(KINDS)}")
    now = int(time.time())
    der, raw = _conns()
    try:
        day = oura_core.activity_day(start)
        near = [s for s in segments(der, raw, day) if abs(s["start"] - start) <= LABEL_TOL_S]
        if not near:
            raise ValueError("unknown segment")
        seg = min(near, key=lambda s: abs(s["start"] - start))
        prev = _one(der, "SELECT kind FROM activity_labels WHERE day=? AND start_unix=?",
                    (day, seg["start"]))
        with der:
            der.execute("INSERT OR REPLACE INTO activity_labels VALUES (?, ?, ?, ?, 'app', ?)",
                        (day, seg["start"], seg["end"], kind, now))
        if kind == "workout":
            end = datetime.fromtimestamp(seg["end"], tz()).strftime("%H:%M")
            add_factors(der, day, {"workout": end}, source="app")
        elif prev and prev[0] == "workout":
            remove_factor(der, day, "workout")
        return {"ok": True, "day": day, "start": seg["start"]}
    finally:
        der.close()
        raw.close()


def _settings_req() -> dict:
    der, _raw = _conns()
    try:
        return settings_json(der)
    finally:
        der.close()


def _settings_save(body: dict) -> dict:
    der, _raw = _conns()
    try:
        return save_settings(der, body, int(time.time()))
    finally:
        der.close()


async def _json_body(request: Request) -> dict:
    try:
        body = await request.json()
    except ValueError:
        raise HTTPException(422, "JSON expected")
    if not isinstance(body, dict):
        raise HTTPException(422, "JSON object expected")
    return body


@router.post("/ingest/activity/label")
async def post_label(request: Request):
    check_token(request)
    body = await _json_body(request)
    start, kind = body.get("start"), body.get("kind")
    if isinstance(start, bool) or not isinstance(start, int) or not isinstance(kind, str):
        raise HTTPException(422, "expected {start, kind}")
    try:
        return await run_in_threadpool(_label, start, kind)
    except ValueError as e:
        raise HTTPException(422, str(e))


@router.get("/ingest/settings")
async def get_settings(request: Request):
    check_token(request)
    return await run_in_threadpool(_settings_req)


@router.post("/ingest/settings")
async def post_settings(request: Request):
    check_token(request)
    body = await _json_body(request)
    try:
        return await run_in_threadpool(_settings_save, body)
    except ValueError as e:
        raise HTTPException(422, str(e))
