"""Экран «Сегодня» приложения кольца: JSON по токену телефона (spec 2026-12-08-oura-app-today-design).

GET /ingest/today — сон, оценки, пульс/HRV, план, стресс от подъёма до отбоя (утром — и вчерашний, stress_prev), активность, заряд, 7 ночей.
GET /ingest/stress?day= — стресс прошлого дня (до 60 дней).
POST /ingest/refresh — сначала пересчёт derive_night (один за раз, не чаще раза в 60 с), затем то же.
Нет данных — null, без выдуманных чисел.
"""
import fcntl
import os
import sqlite3
import threading
import time
from datetime import date, datetime, timedelta

from fastapi import APIRouter, HTTPException, Request
from fastapi.concurrency import run_in_threadpool

import oura_core
from ru import activity, diary, food, recovery, stress, voice
from ru.ingest_phone import check_token, derived_path
from ru.i18n import tz
from ru.report import history_nights, night_report, norms

router = APIRouter()

STAGE_CODE = {"awake": "W", "light": "L", "deep": "D", "rem": "R", "off": "X"}
EPOCH_S = 30
WEEK_N = 7
REFRESH_MIN_S = 60
LOCK_NAME = "derive.lock"          # тот же файл берёт bin/oura-derive.sh (flock), каталог /data

_lock = threading.Lock()
_last_refresh = 0.0


def raw_path() -> str:
    return os.environ.get("OURA_RAW_DB", "/srv/oura/oura.db")


def _one(con, sql, args=()):
    try:
        return con.execute(sql, args).fetchone()
    except sqlite3.Error:
        return None


def _hypnogram(der, night, start):
    try:
        st = [r[0] for r in der.execute("SELECT stage FROM night_staging WHERE night=? ORDER BY epoch", (night,))]
    except sqlite3.Error:
        st = []
    return {"start": start, "epoch_s": EPOCH_S, "stages": "".join(STAGE_CODE.get(s, "X") for s in st)}


def _stages_min(der, night):
    r = _one(der, "SELECT deep, rem, light, awake FROM sleep_scores WHERE night=?", (night,))
    if not r:
        return None
    return {k: (round(v * 60) if v is not None else None) for k, v in zip(("deep", "rem", "light", "awake"), r)}


def _night_blocks(der, raw, day):
    """(scores, sleep, vitals, plan, illness) — первые три None, если ночи нет."""
    try:
        n = night_report(der, raw, day)
    except (KeyError, sqlite3.Error):
        return None, None, None, None, None
    ss, rd = n.get("sleep_score") or {}, n.get("readiness") or {}
    scores = {"sleep": {k: ss.get(k) for k in ("score", "rating", "calibration")},
              "readiness": {k: rd.get(k) for k in ("score", "rating", "provisional", "weak", "calibration")}}
    norm = n.get("norm") or {}
    start = (_one(der, "SELECT start_unix FROM sleep_scores WHERE night=?", (day,)) or [None])[0]
    sleep = {"bedtime": n["bedtime"], "wake_time": n["wake_time"], "total_min": n["total_sleep_min"],
             "norm_total_min": norm.get("total_min"), "norm_bedtime": norm.get("bedtime"),
             "efficiency": n.get("efficiency"), "wakes": n.get("wakes") or [],
             "awakenings": n.get("awakenings_total"), "stages": _stages_min(der, day),
             "hypnogram": _hypnogram(der, day, start)}
    vitals = {"hr_min": n.get("hr_min"), "norm_hr_min": norm.get("hr_min"), "hrv": n.get("hrv_rmssd"),
              "norm_hrv": norm.get("hrv"), "temp_dev": n.get("temp_dev")}
    p = n.get("plan") or {}
    plan = {k: p.get(k) for k in ("level", "nap", "reason", "steps")}
    ill = n.get("illness") or {}
    return scores, sleep, vitals, plan, {"alert": bool(ill.get("alert")), "text": ill.get("text")}


def day_hr(minutes, t0, t1):
    """Дневной пульс для графика (glass14): {minute_unix: bpm} → средние по окнам stress.WINDOW_S
    на сетке окон стресса [[t, bpm], …] и последний замер {"bpm", "t"} в [t0, t1) (или None)."""
    acc = {}
    for m, b in sorted(minutes.items()):
        if t0 <= m < t1:
            acc.setdefault(m - m % stress.WINDOW_S, []).append(b)
    inside = [m for m in minutes if t0 <= m < t1]
    last = max(inside) if inside else None
    return {"hr": [[w, round(sum(v) / len(v))] for w, v in sorted(acc.items())],
            "last": {"bpm": round(minutes[last]), "t": last} if last is not None else None}


def _stress(der, raw, day, now):
    """Стресс дня: от подъёма до отбоя (начала следующей ночи), не позже now."""
    t0 = stress.day_start(der, day)
    t1 = stress.day_end(der, day, t0, now)
    hr = {"hr": [], "last": None}
    if t1 <= t0:
        tl = {"status": "no_day_data", "windows": [], "minutes": {}, "hrv_share": 0.0}
    else:
        tl = stress.stress_timeline(raw, der, t0, t1)
        try:
            hr = day_hr(oura_core.day_hr_minutes(raw, oura_core.TimeAxis(raw), t0, t1), t0, t1)
        except sqlite3.Error:
            pass
    return {"status": tl["status"], "day": day, "t0": t0, "t1": t1,
            "windows": [[w["t"], w["zone"], w["state"]] for w in tl.get("windows") or []],
            "minutes": tl.get("minutes") or {}, "hrv_share": tl.get("hrv_share") or 0.0,
            "hr": hr["hr"], "hr_last": hr["last"]}


ACT_COLS = ("steps", "low_min", "medium_min", "high_min", "active_kcal", "total_kcal", "steps_k")


def _activity(der, raw, day, now):
    """Активность дня: поля activity_daily (нет строки — null) + баллы, добавка, неделя, отрезки."""
    r = _one(der, f"SELECT {', '.join(ACT_COLS)} FROM activity_daily WHERE day=?", (day,))  # nosec B608 # identifiers are code constants, values are bound
    # steps_k — множитель кольца (например 1,625): дробный, не округлять
    a = ({k: (round(v) if isinstance(v, float) and k != "steps_k" else v)
          for k, v in zip(ACT_COLS, r)} if r else {k: None for k in ACT_COLS})
    pts = activity.day_points(der, raw, day, activity.settings(der)["age"])
    a.update(points=pts["points"], hr_bonus=pts["hr_bonus"],
             week=activity.week(der, raw, int(now)), segments=activity.segments(der, raw, day))
    return a


def _week(der, day):
    try:
        hist = {h["night"]: h for h in history_nights(der)}
        norm = norms(der, day).get("total_min")
    except sqlite3.Error:
        hist, norm = {}, None
    d = date.fromisoformat(day)
    nights = []
    for i in range(WEEK_N - 1, -1, -1):
        k = (d - timedelta(days=i)).isoformat()
        h = hist.get(k) or {}
        nights.append({"night": k, "total_min": h.get("total_min"), "sleep_score": h.get("sleep_score"),
                       "source": h.get("source")})
    return {"nights": nights, "norm_total_min": norm}


def build_today(der, raw, now: int) -> dict:
    day = datetime.fromtimestamp(now, tz()).date().isoformat()
    scores, sleep, vitals, plan, ill = _night_blocks(der, raw, day)
    bat = _one(der, "SELECT pct FROM ring_battery ORDER BY t DESC LIMIT 1")
    act_day = oura_core.activity_day(int(now))      # день активности — 04:00–03:59
    st = _stress(der, raw, day, int(now))
    prev = None
    if st["status"] != "ok":                         # утро: сегодня мало — сразу и вчерашний день
        prev = _stress(der, raw, (date.fromisoformat(day) - timedelta(days=1)).isoformat(), int(now))
    return {"generated": int(now), "day": day, "illness": ill or {"alert": False, "text": None},
            "scores": scores, "sleep": sleep, "vitals": vitals, "plan": plan,
            "stress": st, "stress_prev": prev, "activity": _activity(der, raw, act_day, now),
            "battery": bat[0] if bat else None, "week": _week(der, day),
            "voice": voice.listing(der, day, int(now)),
            "recovery": recovery.listing(recovery.recovery_dir(derived_path())),
            "diary": diary.state(der, diary.diary_day(int(now))), "food": _food(der, raw, now)}


def _food(der, raw, now):
    """Блок питания; ошибка базы не должна ронять экран «Сегодня»."""
    try:
        return food.today(der, raw, now)
    except sqlite3.Error:
        return None


def _has_events(raw) -> bool:
    if not os.path.exists(raw):
        return False
    try:
        con = sqlite3.connect(f"file:{raw}?mode=ro", uri=True)
        try:
            return con.execute("SELECT 1 FROM sqlite_master WHERE name='events'").fetchone() is not None
        finally:
            con.close()
    except sqlite3.Error:
        return False


def refresh(raw, der, now=None) -> bool:
    """Пересчёт ночей; False — пропущен (идёт другой, был < 60 с назад, нет событий)."""
    global _last_refresh
    now = time.time() if now is None else now
    if now - _last_refresh < REFRESH_MIN_S or not _has_events(raw):
        return False
    if not _lock.acquire(blocking=False):
        return False
    try:
        with open(os.path.join(os.path.dirname(os.path.abspath(der)), LOCK_NAME), "a") as f:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                return False                       # идёт пересчёт из cron
            import derive_night
            derive_night.run(raw, der, log=lambda *_: None)
            _last_refresh = now
            return True
    finally:
        _lock.release()


def _open():
    raw_p, der_p = raw_path(), derived_path()
    der = sqlite3.connect(der_p, timeout=15) if os.path.exists(der_p) else sqlite3.connect(":memory:")
    raw = sqlite3.connect(f"file:{raw_p}?mode=ro", uri=True) if os.path.exists(raw_p) \
        else sqlite3.connect(":memory:")
    der.execute("PRAGMA busy_timeout=15000")
    return der, raw


def _today_json() -> dict:
    der, raw = _open()
    try:
        return build_today(der, raw, int(time.time()))
    finally:
        der.close()
        raw.close()


STRESS_DAYS_BACK = 60


def stress_day(day: str, now: int) -> dict:
    """Стресс любого прошлого дня (стрелки ‹ › в приложении): не в будущем и не старше 60 дней."""
    try:
        d = date.fromisoformat(day) if len(day) == 10 else None
    except ValueError:
        d = None
    today = datetime.fromtimestamp(now, tz()).date()
    if d is None or d > today or d < today - timedelta(days=STRESS_DAYS_BACK):
        raise HTTPException(400, "day: ГГГГ-ММ-ДД, не позже сегодня и не раньше 60 дней назад")
    der, raw = _open()
    try:
        return _stress(der, raw, d.isoformat(), now)
    finally:
        der.close()
        raw.close()


@router.get("/ingest/today")
async def today(request: Request):
    check_token(request)
    return await run_in_threadpool(_today_json)


@router.get("/ingest/stress")
async def stress_of_day(request: Request, day: str = ""):
    check_token(request)
    return await run_in_threadpool(stress_day, day, int(time.time()))


@router.post("/ingest/refresh")
async def refresh_today(request: Request):
    check_token(request)
    done = await run_in_threadpool(refresh, raw_path(), derived_path())
    out = await run_in_threadpool(_today_json)
    out["refreshed"] = done
    return out
