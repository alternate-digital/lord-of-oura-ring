"""Что сессии claude-tg сказать сейчас: `[oura] …` для bin/oura-notify (cron */5).

night   — завершённая ночь (end_unix) за сегодня/вчера МСК, сейчас ≥ 05:00 МСК, ещё не отправлена;
diary_note — «что ещё» вечернего дневника приложения (factors key='note', source='app') за сегодня/вчера
          МСК; ключ day@ts — правка заметки приходит снова (вечерний вопрос evening снят);
stress  — эпизод ru.stress за последние 2 ч → медитация 10 мин;
break   — перерыв: напоминание по утреннему плану 13:30–15:00 (уровень ≥ 1, раз в день)
          или экран ≥ 90 мин без паузы ≥ 5 мин, кончившийся ≤ 20 мин назад (сон до 20 мин до 15:00
          при плане с дневным сном, иначе нидра 20 мин); только при свежих данных телефона (≤ 30 мин)
          и без отдыха (rests) за 2 ч.
stress и break — общий лимит: 08:00–22:00 МСК, ≥ 2 ч с прошлой подсказки, ≤ 3 в день, за проход одна
(stress важнее). План дня не хранится — пересчитывается ru.scores.day_plan.
Отправленное — notify_log(kind, key) в derived.db.

CLI: python -m ru.notify [--raw] [--derived] [--now UNIX] pending | sent <kind> <key>
"""
import argparse
import json
import os
import sqlite3
import sys
import time
from datetime import date, datetime, timedelta

import oura_core as oc
from ru import scores, stress
from ru.i18n import dm, t, tz
from ru.schema import ensure_ru_schema

KINDS = ("night", "evening", "diary_note", "stress", "break", "steps", "card_day", "card_week", "week_review")
NIGHT_FROM = (5, 0)
STRESS_HOURS = (8, 22)
STRESS_LOOKBACK_S = 2 * 3600
HINT_GAP_S = 2 * 3600
HINT_PER_DAY = 3
SCREEN_RUN_S = 90 * 60
SCREEN_MERGE_S = 5 * 60
SCREEN_RECENT_S = 20 * 60
PHONE_FRESH_S = 30 * 60
REST_LOOKBACK_S = 2 * 3600
PLAN_REMIND = ((13, 30), (15, 0))
NAP_UNTIL = 15
STEPS_AT = ((17, 0), (18, 0))       # шаги к 17:00, раз в день
CARD_DAY = ((9, 0), (10, 0))        # инфографика за 24 часа, каждый день
CARD_WEEK = ((10, 0), (11, 0))      # инфографика недели, по субботам
WEEK_REVIEW_AT = ((11, 15), (12, 15))  # выводы недели — суббота, после сброса лимита 11:00


def _sent(con, kind, key) -> bool:
    return con.execute("SELECT 1 FROM notify_log WHERE kind=? AND key=?", (kind, key)).fetchone() is not None


def _hhmm(ts) -> str:
    return datetime.fromtimestamp(ts, tz()).strftime("%H:%M")


def _night(con, now_dt):
    if (now_dt.hour, now_dt.minute) < NIGHT_FROM:
        return None
    try:
        r = con.execute("SELECT night FROM sleep_scores WHERE end_unix IS NOT NULL "
                        "ORDER BY night DESC LIMIT 1").fetchone()
    except sqlite3.Error:
        return None
    if not r:
        return None
    night = r[0]
    today = now_dt.date()
    if not (today - timedelta(days=1)).isoformat() <= night <= today.isoformat():
        return None
    if _sent(con, "night", night):
        return None
    d = date.fromisoformat(night)
    return {"kind": "night", "key": night, "text": t("ev.night", d=dm(d))}


def _diary_note(con, now_dt):
    today = now_dt.date()
    rows = con.execute("SELECT day, value, ts FROM factors WHERE key = 'note' AND source = 'app'"
                       " AND day IN (?, ?) ORDER BY day, ts",
                       ((today - timedelta(days=1)).isoformat(), today.isoformat())).fetchall()
    for day, note, ts in rows:
        key = f"{day}@{ts}"
        if note and not _sent(con, "diary_note", key):
            return {"kind": "diary_note", "key": key,
                    "text": t("ev.diary", d=dm(date.fromisoformat(day)), note=note)}
    return None


def _steps(con, now_dt):
    if not STEPS_AT[0] <= (now_dt.hour, now_dt.minute) < STEPS_AT[1]:
        return None
    day = now_dt.date().isoformat()
    if _sent(con, "steps", day):
        return None
    head = t("ev.steps", h=STEPS_AT[0][0])
    try:
        r = con.execute("SELECT steps, low_min, medium_min, high_min, ts, steps_k FROM activity_daily"
                        " WHERE day=?",
                        (day,)).fetchone()
    except sqlite3.Error:
        r = None
    if not r or r[0] is None:
        return {"kind": "steps", "key": day, "text": head + t("ev.steps_none")}
    m = lambda x: t("unit.min", n=int(round(x or 0)))
    at = t("ev.steps_at", t=_hhmm(r[4])) if r[4] else ""
    return {"kind": "steps", "key": day,
            "text": head + t("ev.steps_body", steps=int(r[0]), k=oc.ring_k_label(r[5]), at=at,
                                    low=m(r[1]), mid=m(r[2]), high=m(r[3]))}


def _hint_allowed(con, now_unix, now_dt) -> bool:
    """Общий лимит stress+break: окно 08–22 МСК, ≥ 2 ч с прошлой, < 3 за день."""
    if not STRESS_HOURS[0] <= now_dt.hour < STRESS_HOURS[1]:
        return False
    day0 = int(datetime(now_dt.year, now_dt.month, now_dt.day, tzinfo=tz()).timestamp())
    sent = [t for (t,) in con.execute("SELECT sent_unix FROM notify_log WHERE kind IN ('stress', 'break')")]
    if any(now_unix - t < HINT_GAP_S for t in sent):
        return False
    return sum(1 for t in sent if t >= day0) < HINT_PER_DAY


def _stress(con, con_raw, now_unix, now_dt):
    res = stress.stress_episodes(con_raw, con, now_unix - STRESS_LOOKBACK_S, now_unix)
    if res.get("status") != "ok":
        return None
    for e in sorted(res["episodes"], key=lambda e: e["start_unix"], reverse=True):
        key = str(e["start_unix"])
        if _sent(con, "stress", key):
            continue
        return {"kind": "stress", "key": key,
                "text": t("ev.stress", a=_hhmm(e['start_unix']), b=_hhmm(e['end_unix']),
                          hr=round(e['hr_mean']), base=round(e['hr_base']))}
    return None


def _phone_fresh(con_raw, now_unix) -> bool:
    try:
        r = con_raw.execute("SELECT MAX(last_push_unix) FROM push_telemetry").fetchone()
    except sqlite3.Error:
        return False
    return bool(r and r[0] is not None and r[0] >= now_unix - PHONE_FRESH_S)


def _rested(con, now_unix) -> bool:
    try:
        r = con.execute("SELECT 1 FROM rests WHERE end_unix >= ? LIMIT 1", (now_unix - REST_LOOKBACK_S,)).fetchone()
    except sqlite3.Error:
        return False
    return r is not None


def _screen_run(con, now_unix):
    """(start, end) последней сессии экрана (паузы < 5 мин склеены), если она ≥ 90 мин и кончилась ≤ 20 мин назад."""
    rows = con.execute("SELECT start_unix, end_unix FROM screen_intervals WHERE end_unix >= ? AND start_unix <= ? "
                       "ORDER BY start_unix", (now_unix - 24 * 3600, now_unix)).fetchall()
    run = None
    for a, b in rows:
        if run and a - run[1] < SCREEN_MERGE_S:
            run = (run[0], max(run[1], b))
        else:
            run = (a, b)
    if run and run[1] - run[0] >= SCREEN_RUN_S and run[1] >= now_unix - SCREEN_RECENT_S:
        return run
    return None


def _dur(sec) -> str:
    h, m = divmod(int(sec) // 60, 60)
    return t("unit.h_min", h=h, m=m) if m else t("unit.h", h=h)


def _break(con, con_raw, now_unix, now_dt):
    if not _phone_fresh(con_raw, now_unix) or _rested(con, now_unix):
        return None
    try:
        plan = scores.day_plan(con, now_dt.date().isoformat())
    except sqlite3.Error:
        plan = None
    level = plan["level"] if plan else None
    hm = (now_dt.hour, now_dt.minute)
    key = f"plan:{now_dt.date().isoformat()}"
    if level is not None and level >= 1 and PLAN_REMIND[0] <= hm < PLAN_REMIND[1] and not _sent(con, "break", key):
        return {"kind": "break", "key": key,
                "text": t("ev.break_plan", reason=plan['reason'])}
    run = _screen_run(con, now_unix)
    if run is None or _sent(con, "break", f"screen:{run[0]}"):
        return None
    what = t("ev.nap") if plan and plan["nap"] and now_dt.hour < NAP_UNTIL else t("ev.nidra")
    return {"kind": "break", "key": f"screen:{run[0]}",
            "text": t("ev.break_screen", dur=_dur(run[1] - run[0]), what=what)}


def _card_day(con, now_dt):
    if not CARD_DAY[0] <= (now_dt.hour, now_dt.minute) < CARD_DAY[1]:
        return None
    day = now_dt.date()
    if _sent(con, "card_day", day.isoformat()):
        return None
    return {"kind": "card_day", "key": day.isoformat(), "text": t("ev.card_day", d=dm(day))}


def _card_week(con, now_dt):
    if now_dt.weekday() != 5 or not CARD_WEEK[0] <= (now_dt.hour, now_dt.minute) < CARD_WEEK[1]:
        return None
    sat = now_dt.date()
    if _sent(con, "card_week", sat.isoformat()):
        return None
    first, last = sat - timedelta(days=7), sat - timedelta(days=1)
    return {"kind": "card_week", "key": sat.isoformat(),
            "text": t("ev.card_week", a=dm(first), b=dm(last))}


def _week_review(con, now_dt):
    if now_dt.weekday() != 5 or not WEEK_REVIEW_AT[0] <= (now_dt.hour, now_dt.minute) < WEEK_REVIEW_AT[1]:
        return None
    sat = now_dt.date()
    if _sent(con, "week_review", sat.isoformat()):
        return None
    first, last = sat - timedelta(days=7), sat - timedelta(days=1)
    return {"kind": "week_review", "key": sat.isoformat(),
            "text": t("ev.week_review", a=dm(first), b=dm(last))}


def pending(con_derived, con_raw, now_unix: int) -> list:
    ensure_ru_schema(con_derived)
    now_dt = datetime.fromtimestamp(now_unix, tz())
    items = [_night(con_derived, now_dt), _diary_note(con_derived, now_dt), _steps(con_derived, now_dt),
             _card_day(con_derived, now_dt), _card_week(con_derived, now_dt),
             _week_review(con_derived, now_dt)]
    if _hint_allowed(con_derived, now_unix, now_dt):
        items.append(_stress(con_derived, con_raw, now_unix, now_dt)
                     or _break(con_derived, con_raw, now_unix, now_dt))
    return [i for i in items if i]


def mark_sent(con, kind: str, key: str, now_unix: int) -> None:
    if kind not in KINDS:
        raise ValueError(f"unknown notification kind: {kind!r}")
    ensure_ru_schema(con)
    con.execute("INSERT OR IGNORE INTO notify_log VALUES (?, ?, ?)", (kind, key, int(now_unix)))
    con.commit()


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="ru.notify")
    p.add_argument("--raw", default=os.environ.get("OURA_RAW_DB", "/data/oura.db"))
    p.add_argument("--derived", default=os.environ.get("OURA_DERIVED_DB", "/data/derived.db"))
    p.add_argument("--now", type=int, default=None)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("pending")
    sp = sub.add_parser("sent")
    sp.add_argument("kind")
    sp.add_argument("key")
    a = p.parse_args(argv)
    now = a.now if a.now is not None else int(time.time())
    if a.cmd == "sent" and a.kind not in KINDS:
        print(f"error: kind must be {'|'.join(KINDS)}", file=sys.stderr)
        return 2
    if not os.path.exists(a.derived):
        if a.cmd == "pending":
            print("[]")
            return 0
        print(f"error: {a.derived} not found", file=sys.stderr)
        return 2
    der = sqlite3.connect(a.derived)
    raw = sqlite3.connect(f"file:{a.raw}?mode=ro", uri=True) if os.path.exists(a.raw) \
        else sqlite3.connect(":memory:")
    try:
        if a.cmd == "pending":
            print(json.dumps(pending(der, raw, now), ensure_ascii=False))
        else:
            mark_sent(der, a.kind, a.key, now)
    finally:
        der.close()
        raw.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
