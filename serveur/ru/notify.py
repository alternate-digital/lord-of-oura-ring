"""Что сессии claude-tg сказать сейчас: `[oura] …` для bin/oura-notify (cron */5).

night   — завершённая ночь (end_unix) за сегодня/вчера МСК, сейчас ≥ 05:00 МСК, ещё не отправлена, и
          проснулся: кольцо прислало ≥ 20 мин данных после конца сна (sleep_scores.
          ring_data_unix, derive), а конец сна при этом не сдвинулся; к 12:00 без этого — с пометкой
          «данные неполные». Конец сна при отправке — notify_night;
night_sync — данных кольца после сна нет, а телефон ≥ 20 мин после сна в ходу (экран, шаги):
          приложению «синхронизируй кольцо» (только лента, раз за ночь);
night_fix — после отправки сон продолжился: конец сна позже отправленного (или прошлой поправки)
          на ≥ 15 мин и после него снова ≥ 20 мин данных → «[oura] поправка ночи DD.MM: подъём ЧЧ:ММ»;
diary_note — «что ещё» вечернего дневника приложения (factors key='note', source='app') за сегодня/вчера
          МСК; ключ day@ts — правка заметки приходит снова (вечерний вопрос evening снят);
stress  — эпизод ru.stress за последние 2 ч → медитация 10 мин;
break   — перерыв: напоминание по утреннему плану 13:30–15:00 (уровень ≥ 1, раз в день)
          или экран ≥ 90 мин без паузы ≥ 5 мин, кончившийся ≤ 20 мин назад (сон до 20 мин до 15:00
          при плане с дневным сном, иначе нидра 20 мин); только при свежих данных телефона (≤ 30 мин)
          и без отдыха (rests) за 2 ч.
stress и break — общий лимит: 08:00–22:00 МСК, ≥ 2 ч с прошлой подсказки, ≤ 3 в день, за проход одна
(stress важнее). План дня не хранится — пересчитывается ru.scores.day_plan.
act_goal — цель недели выполнена (раз в неделю), act_behind — отставание на 1/3, 1/2, 3/4 недели
(один раз на порог, пропущенный не досылается), walk — «пора прогуляться» (≥ 2 ч без движения при
отставании, 10:00–20:00); всё это — 09:00–21:00, walk входит в общий лимит подсказок.
food_* и streak_* — подсказки питания и серия (ru.food.alerts): только в ленте приложения, не в
Telegram; food_review — «[oura] питание DD.MM» после дневника или с 22:30, служебное;
applog — «[oura] журнал приложения ИМЯ» за файлы ru.applog моложе 2 суток, служебное.
diary_remind — с 20:04 МСК дневник за сегодня пуст (нет factors), а за 14 дней анкета приложения
          была → «[oura] дневник DD.MM не заполнен», служебное, только Telegram.
diary_ask — с 19:04 МСК дневник за сегодня пуст → уведомление приложения «Вечерний дневник» (серия,
          правило про усталость при риске mid/high), только лента, раз в день.
Отправленное — notify_log(kind, key) в derived.db; всё найденное — ещё и в app_alerts (лента
приложения, ru.alerts); при activity_settings.tg_notify=0 pending отдаёт только служебные
(card_day, card_week, week_review, diary_note, food_review, applog, diary_remind) — приложение получает события всегда.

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
from ru import activity, alerts, applog, food, scores, stress
from ru.i18n import dm, plural, t, tz
from ru.schema import ensure_ru_schema

KINDS = ("night", "night_fix", "night_sync", "evening", "diary_note", "stress", "break", "steps", "card_day", "card_week",
         "week_review", "act_goal", "act_behind", "walk", "food_guests", "food_risk", "food_party",
         "food_weight", "streak_wait", "streak_milestone", "food_review", "applog", "diary_remind")
NIGHT_FROM = (5, 0)
NIGHT_AWAKE_S = 20 * 60              # «не сплю уже 20 минут» — данные кольца после сна
NIGHT_LATE = (12, 0)                 # …не набралось к 12:00 — разбор с пометкой «данные неполные»
NIGHT_FIX_S = 15 * 60                # сон продлился на ≥ 15 мин после отправки — поправка
PHONE_AWAKE_S = 10 * 60              # телефон в ходу ≥ 10 мин после сна — просим синхронизировать кольцо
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
WEEK_REVIEW_AT = ((11, 15), (12, 15))
DIARY_ASK_AT = (19, 4)               # позвать в дневник уведомлением приложения (лента)
DIARY_REMIND_AT = (20, 4)            # приложение зовёт в 19:04, через час пусто — в Telegram
DIARY_USED_DAYS = 14                 # …если дневником в приложении пользовались за 14 дней  # выводы недели — суббота, после сброса лимита 11:00
ACT_HOURS = (9, 21)                  # уведомления активности — 09:00–21:00 МСК
ACT_THRESHOLDS = ((1 / 3, "third", "ev.act_third"), (0.5, "half", "ev.act_half"),
                  (0.75, "3q", "ev.act_3q"))
WALK_HOURS = (10, 20)                # «пора прогуляться» — только днём
WALK_STILL_S = 2 * 3600              # ≥ 2 ч без движения…
WALK_MIN_MIN = 90                    # …при ≥ 90 записанных минутах
WALK_MET = 1.5                       # движение — MET ≥ 1,5
HINT_KINDS = ("stress", "break", "walk")   # общий лимит подсказок Telegram и приложения
TG_BACKFILL = HINT_KINDS + ("act_goal", "act_behind")   # дедуп по app_alerts: досылаем из неё
TG_HINT_TTL_S = 30 * 60              # неотмеченная подсказка ждёт Telegram 30 мин
TG_ACT_TTL_S = 6 * 3600              # событие активности — 6 ч
TG_ALWAYS = ("card_day", "card_week", "week_review", "diary_note", "food_review",
             "applog", "diary_remind")  # служебные: в Telegram всегда
# Подсказки питания и серия — только в ленте приложения (никаких [oura] в Telegram)
APP_ONLY = food.FOOD_APP_ONLY + ("diary_ask", "night_sync")


def _sent(con, kind, key) -> bool:
    return con.execute("SELECT 1 FROM notify_log WHERE kind=? AND key=?", (kind, key)).fetchone() is not None


def _alerted(con, kind, key) -> bool:
    """Событие уже ушло: отмечено в Telegram (notify_log) или записано в ленту приложения."""
    if _sent(con, kind, key):
        return True
    try:
        return con.execute("SELECT 1 FROM app_alerts WHERE kind=? AND key=?",
                           (kind, key)).fetchone() is not None
    except sqlite3.Error:
        return False


def _hhmm(ts) -> str:
    return datetime.fromtimestamp(ts, tz()).strftime("%H:%M")


def _phone_awake(con, end) -> bool:
    """Телефон в ходу после конца сна: экран или шаги охватывают ≥ 10 мин и тянутся
    до конца сна + 20 мин (один взгляд на экран — ещё не подъём)."""
    try:
        r = con.execute("SELECT MIN(a), MAX(b) FROM (SELECT start_unix a, end_unix b FROM screen_intervals"
                        " WHERE start_unix>=? UNION ALL SELECT start_unix, end_unix FROM phone_steps"
                        " WHERE start_unix>=? AND steps>0)", (int(end), int(end))).fetchone()
    except sqlite3.Error:
        return False
    return bool(r and r[0] is not None and r[1] - r[0] >= PHONE_AWAKE_S
                and r[1] >= int(end) + NIGHT_AWAKE_S)


def _night_base(con, night):
    """Конец сна, о котором уже сказано: последняя поправка, иначе конец при отправке разбора,
    иначе (разбор ушёл до появления этого правила) — время отправки."""
    fixes = [int(k.rsplit("@", 1)[1]) for (k,) in con.execute(
        "SELECT key FROM notify_log WHERE kind='night_fix' AND key LIKE ? UNION "
        "SELECT key FROM app_alerts WHERE kind='night_fix' AND key LIKE ?", (night + "@%", night + "@%"))]
    if fixes:
        return max(fixes)
    r = con.execute("SELECT end_unix FROM notify_night WHERE night=?", (night,)).fetchone()
    if r:
        return r[0]
    r = con.execute("SELECT sent_unix FROM notify_log WHERE kind='night' AND key=?", (night,)).fetchone()
    return r[0] if r else None


def _night(con, now_dt):
    if (now_dt.hour, now_dt.minute) < NIGHT_FROM:
        return None
    try:
        r = con.execute("SELECT night, end_unix, ring_data_unix FROM sleep_scores WHERE end_unix IS NOT NULL "
                        "ORDER BY night DESC LIMIT 1").fetchone()
    except sqlite3.Error:
        return None
    if not r:
        return None
    night, end, data = r
    today = now_dt.date()
    if not (today - timedelta(days=1)).isoformat() <= night <= today.isoformat():
        return None
    d = dm(date.fromisoformat(night))
    awake = data is not None and data >= end + NIGHT_AWAKE_S
    if _sent(con, "night", night):
        base = _night_base(con, night)
        if awake and base is not None and end >= base + NIGHT_FIX_S:
            return {"kind": "night_fix", "key": f"{night}@{end}",
                    "text": t("ev.night_fix", d=d, hm=_hhmm(end))}
        return None
    late = (now_dt.hour, now_dt.minute) >= NIGHT_LATE
    if not awake and not late:
        if _phone_awake(con, end) and not _alerted(con, "night_sync", f"{night}:sync"):
            return {"kind": "night_sync", "key": f"{night}:sync", "text": t("ev.night_sync", d=d)}
        return None
    con.execute("INSERT OR IGNORE INTO notify_night VALUES (?, ?, ?)", (night, int(end), int(now_dt.timestamp())))
    return {"kind": "night", "key": night, "text": t("ev.night" if awake else "ev.night_partial", d=d)}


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


def _steps(con, con_raw, now_unix, now_dt):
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
    pts = activity.day_points(con, con_raw, day, activity.settings(con)["age"])["points"]
    wk = activity.week(con, con_raw, now_unix)
    return {"kind": "steps", "key": day,
            "text": head + t("ev.steps_body", steps=int(r[0]), k=oc.ring_k_label(r[5]), at=at,
                                    low=m(r[1]), mid=m(r[2]), high=m(r[3]))
                    + t("ev.steps_points", n=pts, m=wk["points"], g=wk["goal"])}


def _hint_marks(con) -> list:
    """Моменты подсказок stress/break/walk из обоих журналов: лимит общий для Telegram и приложения."""
    out = {}
    ph = ",".join("?" * len(HINT_KINDS))
    for sql in (f"SELECT kind, key, sent_unix FROM notify_log WHERE kind IN ({ph})",  # nosec B608 # only "?" placeholders from code constants, values are bound
                f"SELECT kind, key, created_unix FROM app_alerts WHERE kind IN ({ph})"):  # nosec B608 # only "?" placeholders from code constants, values are bound
        try:
            for kind, key, ts in con.execute(sql, HINT_KINDS):
                if ts is not None:
                    out[(kind, key)] = max(out.get((kind, key), 0), ts)
        except sqlite3.Error:
            pass
    return list(out.values())


def _hint_allowed(con, now_unix, now_dt) -> bool:
    """Общий лимит stress+break+walk: окно 08–22 МСК, ≥ 2 ч с прошлой, < 3 за день."""
    if not STRESS_HOURS[0] <= now_dt.hour < STRESS_HOURS[1]:
        return False
    day0 = int(datetime(now_dt.year, now_dt.month, now_dt.day, tzinfo=tz()).timestamp())
    sent = _hint_marks(con)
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


def _diary_ask(con, raw, now_dt, now_unix):
    """19:04–24:00 МСК, за сегодня в дневнике пусто — уведомление приложения (только лента).

    Текст — вопрос дневника, серия и правило про усталость в день риска mid/high (как было на телефоне)."""
    if (now_dt.hour, now_dt.minute) < DIARY_ASK_AT:
        return None
    day = now_dt.date().isoformat()
    try:
        if con.execute("SELECT 1 FROM app_alerts WHERE kind = 'diary_ask' AND key = ?", (day,)).fetchone() or \
                con.execute("SELECT 1 FROM factors WHERE day = ? LIMIT 1", (day,)).fetchone():
            return None
        parts = [t("ev.diary_ask")]
        n = food.streak(con, day)["current"]
        if n > 0:
            parts.append(t("ev.diary_ask_streak", n=n, days=plural("days", n)))
        if food.plan(con):
            level = food.risk(con, raw, day, now_unix)["level"]
            rule = food._rule_then(food.rules(con), "устал") if level in ("mid", "high") else None
            if rule:
                parts.append(t("ev.diary_ask_tired", rule=rule))
    except sqlite3.Error:
        return None
    return {"kind": "diary_ask", "key": day, "text": ". ".join(parts)}


def _diary_remind(con, now_dt):
    """20:04–24:00 МСК: за сегодня в дневнике ничего нет — напомнить в Telegram, раз в день.

    Только если анкету приложения заполняли за последние DIARY_USED_DAYS дней (иначе — молчим)."""
    if (now_dt.hour, now_dt.minute) < DIARY_REMIND_AT:
        return None
    day = now_dt.date().isoformat()
    since = (now_dt.date() - timedelta(days=DIARY_USED_DAYS)).isoformat()
    try:
        if _sent(con, "diary_remind", day) or \
                con.execute("SELECT 1 FROM factors WHERE day = ? LIMIT 1", (day,)).fetchone() or \
                not con.execute("SELECT 1 FROM factors WHERE source = 'app' AND day >= ? LIMIT 1",
                                (since,)).fetchone():
            return None
    except sqlite3.Error:
        return None
    return {"kind": "diary_remind", "key": day, "text": t("ev.diary_remind", d=dm(now_dt.date()))}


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


def _applogs(con, now_unix):
    """Журналы приложения (ru.applog) моложе 2 суток, ещё не переданные ассистенту."""
    return [{"kind": "applog", "key": name, "text": t("ev.applog", name=name)}
            for name in applog.recent(applog.applog_dir(), now_unix)
            if not _sent(con, "applog", name)]


def _activity(con, con_raw, now_unix, now_dt):
    """(события активности, неделя): «цель выполнена» раз в неделю, отставание по порогам.

    Ночью молчим (09:00–21:00). Порог — только самый высокий достигнутый: пропущенный
    (проскочили между запусками) не досылается."""
    if not ACT_HOURS[0] <= now_dt.hour < ACT_HOURS[1]:
        return [], None
    try:
        wk = activity.week(con, con_raw, now_unix)
    except sqlite3.Error:
        return [], None
    if wk["status"] == "done":
        if _alerted(con, "act_goal", wk["start"]):
            return [], wk
        return [{"kind": "act_goal", "key": wk["start"],
                 "text": t("ev.act_goal", n=wk["points"])}], wk
    if wk["status"] != "behind":
        return [], wk
    crossed = [x for x in ACT_THRESHOLDS if wk["share"] >= x[0]]
    if not crossed:
        return [], wk
    _share, tag, ev = crossed[-1]
    key = f"{wk['start']}:{tag}"
    if _alerted(con, "act_behind", key):
        return [], wk
    return [{"kind": "act_behind", "key": key,
             "text": t(ev, n=wk["points"], g=wk["goal"])}], wk


def _walk(con, con_raw, now_unix, now_dt, wk):
    """«Пора прогуляться»: ≥ 2 ч без движения при отставании от графика, 10:00–20:00."""
    if not wk or wk["status"] != "behind" or not WALK_HOURS[0] <= now_dt.hour < WALK_HOURS[1]:
        return None
    day = oc.activity_day(now_unix)
    mets, _hr = activity.minutes(con_raw, day)
    still = [m for at, m in mets.items() if now_unix - WALK_STILL_S <= at <= now_unix and m is not None]
    if len(still) < WALK_MIN_MIN or any(m >= WALK_MET for m in still):
        return None
    key = f"{day}:{now_dt.hour}"
    if _alerted(con, "walk", key):
        return None
    return {"kind": "walk", "key": key, "text": t("ev.walk", n=wk["points"], g=wk["goal"])}


def generate(con_derived, con_raw, now_unix: int) -> list:
    """Все события — и для Telegram, и для ленты приложения; запись в app_alerts здесь же."""
    ensure_ru_schema(con_derived)
    now_dt = datetime.fromtimestamp(now_unix, tz())
    items = [_night(con_derived, now_dt), _diary_note(con_derived, now_dt),
             _diary_ask(con_derived, con_raw, now_dt, now_unix), _diary_remind(con_derived, now_dt),
             _steps(con_derived, con_raw, now_unix, now_dt),
             _card_day(con_derived, now_dt), _card_week(con_derived, now_dt),
             _week_review(con_derived, now_dt)]
    items += _applogs(con_derived, now_unix)
    act, wk = _activity(con_derived, con_raw, now_unix, now_dt)
    items += act
    if _hint_allowed(con_derived, now_unix, now_dt):
        items.append(_stress(con_derived, con_raw, now_unix, now_dt)
                     or _break(con_derived, con_raw, now_unix, now_dt)
                     or _walk(con_derived, con_raw, now_unix, now_dt, wk))
    items += food.alerts(con_derived, con_raw, now_unix)
    items = [i for i in items if i]
    alerts.record(con_derived, items, now_unix)
    return items


def _unsent(con, now_unix, now_dt, items) -> list:
    """Подсказки и события активности из app_alerts, ещё не отмеченные в Telegram.

    Второй раз их не порождает generate (лимит подсказок и дедуп учитывают app_alerts), а запись
    могла сделать лента приложения или прошлый проход, отдавший сессии только первое событие.
    Подсказка живёт 30 мин; активность — 6 ч и только 09–21; из порогов отставания — последний."""
    have = {(i["kind"], i["key"]) for i in items}
    act_ok = ACT_HOURS[0] <= now_dt.hour < ACT_HOURS[1]
    if any(i["kind"] == "act_behind" for i in items):
        have.add(("act_behind", None))
    ph = ",".join("?" * len(TG_BACKFILL))
    rows = con.execute(f"SELECT kind, key, msg, created_unix FROM app_alerts WHERE kind IN ({ph})"  # nosec B608 # only "?" placeholders from code constants, values are bound
                       " AND msg IS NOT NULL AND created_unix BETWEEN ? AND ? ORDER BY id DESC",
                       (*TG_BACKFILL, int(now_unix) - TG_ACT_TTL_S, int(now_unix))).fetchall()
    out = []
    for k, key, m, c in rows:
        act = k in ("act_goal", "act_behind")
        if (act and not act_ok) or (not act and c < now_unix - TG_HINT_TTL_S):
            continue
        if k == "act_behind":
            if ("act_behind", None) in have:
                continue
            have.add(("act_behind", None))          # пропущенный порог не досылаем
        if (k, key) not in have and not _sent(con, k, key):
            out.append({"kind": k, "key": key, "text": m})
    return out[::-1]


def pending(con_derived, con_raw, now_unix: int) -> list:
    """Что сказать сессии: при tg_notify=0 — только служебные (карточки, выводы, дневник).

    Подсказки питания и серия — только в ленте приложения, в Telegram их нет.
    """
    items = [i for i in generate(con_derived, con_raw, now_unix) if i["kind"] not in APP_ONLY]
    items += _unsent(con_derived, now_unix, datetime.fromtimestamp(now_unix, tz()), items)
    if activity.settings(con_derived)["tg_notify"]:
        return items
    return [i for i in items if i["kind"] in TG_ALWAYS]


def mark_sent(con, kind: str, key: str, now_unix: int) -> None:
    if kind not in KINDS:
        raise ValueError(f"unknown notification kind: {kind!r}")
    ensure_ru_schema(con)
    con.execute("INSERT OR IGNORE INTO notify_log VALUES (?, ?, ?)", (kind, key, int(now_unix)))
    if kind == "night":   # разбор собран сейчас — поправка считается от нынешнего конца сна
        try:
            r = con.execute("SELECT end_unix FROM sleep_scores WHERE night=?", (key,)).fetchone()
        except sqlite3.Error:
            r = None
        if r and r[0] is not None:
            con.execute("INSERT OR REPLACE INTO notify_night VALUES (?, ?, ?)", (key, int(r[0]), int(now_unix)))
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
