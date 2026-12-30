"""Дневной «стресс» (экспериментальная метрика, не модель Oura).

Окна 5 мин; окно «напряжённое», если средний пульс в нём выше нормы покоя и в окне
нет движения (шаги > 0 или MET ≥ 2 — это нагрузка, а не стресс). Эпизод — ≥ 3 подряд
напряжённых окна (15 мин). Окно с пульсом меньше чем в 3 минутах не оценивается и
разрывает эпизод.

Норма покоя = ночная норма hr_min (таблица baselines, иначе медиана sleep_scores.hr_min)
+ 10 уд/мин — порог уточняется на первых днях. HRV по окну в v1 не считаем (hrv: null):
day_hr_minutes отдаёт только пульс; hrv_base — ночная норма, для справки.
"""
import sqlite3
import statistics

import oura_core

WINDOW_S = 300
MIN_WINDOWS = 3
MIN_HR_MINUTES = 3
REST_MARGIN_BPM = 10.0
MOVE_MET = 2.0
TL_MIN_HR_MINUTES = 1      # график дня: днём кольцо меряет пульс 1–3 мин из 5
TL_MOVE_STEPS = 50         # шагов за окно (шаги в activity_minutes дробные, размазаны по минутам)
TL_MOVE_MET = 3.0          # максимум MET в окне


HIST_COL = {"hr_min": "hr_min", "hrv_rmssd": "hrv_avg"}   # нормы из выгрузки Oura (hist_night)
HIST_N = 60


def _baseline(con_derived, metric):
    try:
        r = con_derived.execute("SELECT median, mean FROM baselines WHERE metric=?", (metric,)).fetchone()
    except sqlite3.Error:
        r = None
    if r and (r[0] if r[0] is not None else r[1]) is not None:
        return float(r[0] if r[0] is not None else r[1])
    try:
        # identifiers are code constants; values are bound parameters
        # nosemgrep: python.lang.security.audit.formatted-sql-query.formatted-sql-query, python.sqlalchemy.security.sqlalchemy-execute-raw-query.sqlalchemy-execute-raw-query
        vals = [v for (v,) in con_derived.execute(f"SELECT {metric} FROM sleep_scores") if v is not None]  # nosec B608 # identifiers are code constants, values are bound
    except sqlite3.Error:
        vals = []
    if not vals:
        col = HIST_COL.get(metric)
        try:
            # identifiers are code constants; values are bound parameters
            # nosemgrep: python.sqlalchemy.security.sqlalchemy-execute-raw-query.sqlalchemy-execute-raw-query
            vals = [v for (v,) in con_derived.execute(
                f"SELECT {col} FROM hist_night WHERE {col} IS NOT NULL ORDER BY night DESC LIMIT ?",  # nosec B608 # identifiers are code constants, values are bound
                (HIST_N,))] if col else []
        except sqlite3.Error:
            vals = []
    return float(statistics.median(vals)) if vals else None


def stress_episodes(con_raw, con_derived, t0: int, t1: int) -> dict:
    try:
        axis = oura_core.TimeAxis(con_raw)
        hr = oura_core.day_hr_minutes(con_raw, axis, t0, t1)
        act = oura_core.activity_minutes(con_raw, axis, t0, t1) if hr else {}
    except sqlite3.Error:
        hr, act = {}, {}
    if not hr:
        return {"status": "no_day_data", "episodes": []}
    hr_min_base = _baseline(con_derived, "hr_min")
    if hr_min_base is None:
        return {"status": "no_baseline", "episodes": []}
    hr_base = round(hr_min_base + REST_MARGIN_BPM, 1)
    hrv_base = _baseline(con_derived, "hrv_rmssd")

    start = t0 - t0 % WINDOW_S
    windows = []          # (w0, hr_mean | None если окно не оценено/не напряжённое)
    for w0 in range(start, t1, WINDOW_S):
        mins = [hr[m] for m in range(w0, w0 + WINDOW_S, 60) if m in hr]
        moving = any((a.get("steps") or 0) > 0 or (a.get("met") or 0) >= MOVE_MET
                     for m, a in act.items() if w0 <= m < w0 + WINDOW_S)
        mean = statistics.fmean(mins) if len(mins) >= MIN_HR_MINUTES else None
        windows.append((w0, mean if mean is not None and mean > hr_base and not moving else None))

    episodes, run = [], []

    def flush():
        if len(run) >= MIN_WINDOWS:
            episodes.append({
                "start_unix": run[0][0], "end_unix": run[-1][0] + WINDOW_S,
                "hr_mean": round(statistics.fmean(m for _, m in run), 1), "hr_base": hr_base,
                "hrv": None, "hrv_base": hrv_base,
            })
        run.clear()

    for w in windows:
        if w[1] is None:
            flush()
        else:
            run.append(w)
    flush()
    return {"status": "ok", "episodes": episodes}


# --- график стресса за день (spec 2026-12-07-oura-stress-chart) -----------------------------------

IBI_LO_MS, IBI_HI_MS = 300, 2000
IBI_MAX_REL = 0.2
MIN_RMSSD_DIFFS = 20
MIN_OK_WINDOWS = 6
MIN_HRV_WINDOWS = 5
DAY_START_H, DAY_END_H = 6, 17


def ibi_windows(con_raw, axis, t0: int, t1: int) -> dict:
    """{начало 5-мин окна: RMSSD, мс} по тегу 128. Разность берётся только между соседними
    ударами одного события, оба с quality 1, 300 < IBI < 2000, |ΔIBI| < 20 %; окно — при ≥ 20 разностях."""
    s_ds, e_ds = axis.to_ds(t0 - 600), axis.to_ds(t1 + 600)
    acc = {}
    for rt, cap, dj in oura_core.rows(
            con_raw, "SELECT ring_timestamp, captured_unix, decoded_json FROM events"
                     " WHERE tag=? AND ring_timestamp>=? AND ring_timestamp<?",
            (oura_core.T_GREEN_IBI, s_ds or 0, e_ds or 1 << 62)):
        t = axis(rt, cap)
        if t is None or not t0 <= t < t1:
            continue
        j = oura_core.jget(dj) or {}
        ibi, q = j.get("ibi_ms") or [], j.get("quality") or []
        w = int(t) - int(t) % WINDOW_S
        for i in range(min(len(ibi), len(q)) - 1):
            a, b = ibi[i], ibi[i + 1]
            if q[i] != 1 or q[i + 1] != 1:
                continue
            if not (isinstance(a, (int, float)) and isinstance(b, (int, float))):
                continue
            if not (IBI_LO_MS < a < IBI_HI_MS and IBI_LO_MS < b < IBI_HI_MS) or abs(b - a) >= IBI_MAX_REL * a:
                continue
            acc.setdefault(w, []).append((b - a) ** 2)
    return {w: (sum(d) / len(d)) ** 0.5 for w, d in sorted(acc.items()) if len(d) >= MIN_RMSSD_DIFFS}


def _msk_unix(day: str, hour: int) -> int:
    from datetime import datetime

    from ru.i18n import tz
    y, m, d = map(int, day.split("-"))
    return int(datetime(y, m, d, hour, 0, tzinfo=tz()).timestamp())


def day_start(con_derived, day: str) -> int:
    """Подъём: конец ночи кольца (end_unix, иначе stop_unix) в этот день МСК до 17:00; нет — 06:00 МСК."""
    lo, hi = _msk_unix(day, 0), _msk_unix(day, DAY_END_H)
    try:
        r = con_derived.execute(
            "SELECT MAX(COALESCE(end_unix, stop_unix)) FROM sleep_scores"
            " WHERE COALESCE(end_unix, stop_unix) >= ? AND COALESCE(end_unix, stop_unix) < ?", (lo, hi)).fetchone()
    except sqlite3.Error:
        r = None
    return int(r[0]) if r and r[0] else _msk_unix(day, DAY_START_H)


def day_end(con_derived, day: str, t0: int, now: int) -> int:
    """Отбой: начало следующей ночи кольца (позже подъёма, до 06:00 МСК следующего дня) — вечер
    после полуночи остаётся в этом дне; ночи нет — 06:00 МСК следующего дня. Не позже now."""
    from datetime import date, timedelta
    nxt = (date.fromisoformat(day) + timedelta(days=1)).isoformat()
    hi = _msk_unix(nxt, DAY_START_H)
    try:
        r = con_derived.execute("SELECT MIN(start_unix) FROM sleep_scores WHERE start_unix > ? AND start_unix < ?",
                                (t0, hi)).fetchone()
    except sqlite3.Error:
        r = None
    return min(int(now), int(r[0]) if r and r[0] else hi)


def _sd(v):
    return statistics.pstdev(v) if len(v) > 1 else 0.0


def stress_timeline(con_raw, con_derived, t0: int, t1: int) -> dict:
    """Окна по 5 мин: state ok|move|none, шкала s −100…+100 и зона 0–3 (ru.stress_calib)."""
    import math

    from ru import stress_calib
    try:
        axis = oura_core.TimeAxis(con_raw)
        hr = oura_core.day_hr_minutes(con_raw, axis, t0, t1)
        act = oura_core.activity_minutes(con_raw, axis, t0, t1) if hr else {}
        rm = ibi_windows(con_raw, axis, t0, t1) if hr else {}
    except sqlite3.Error:
        hr, act, rm = {}, {}, {}
    windows = []
    for w0 in range(t0 - t0 % WINDOW_S, t1, WINDOW_S):
        mins = [hr[m] for m in range(w0, w0 + WINDOW_S, 60) if m in hr]
        wa = [a for m, a in act.items() if w0 <= m < w0 + WINDOW_S]
        moving = (sum(a.get("steps") or 0 for a in wa) >= TL_MOVE_STEPS
                  or any((a.get("met") or 0) >= TL_MOVE_MET for a in wa))
        # в движении кольцо часто не меряет пульс: такое окно — «движение», а не «нет данных»
        st = "move" if moving else "none" if len(mins) < TL_MIN_HR_MINUTES else "ok"
        windows.append({"t": w0, "state": st, "s": None, "zone": None, "hrv": False,
                        "_hr": statistics.fmean(mins) if st == "ok" else None})
    ok = [w for w in windows if w["state"] == "ok"]
    empty = {"stress": 0, "recovery": 0, "none": 0, "move": 0}
    if len(ok) < MIN_OK_WINDOWS:
        return {"status": "no_day_data", "windows": [], "minutes": empty, "hrv_share": 0.0}

    med_hr = statistics.median(w["_hr"] for w in ok)
    for w in ok:
        w["_x"] = w["_hr"] - med_hr
    sd_d = _sd([w["_x"] for w in ok])
    hv = [w for w in ok if (rm.get(w["t"]) or 0) > 0]
    if len(hv) >= MIN_HRV_WINDOWS and sd_d > 0:
        lr = {w["t"]: math.log(rm[w["t"]]) for w in hv}
        med_lr, sd_l = statistics.median(lr.values()), _sd(list(lr.values()))
        if sd_l > 0:
            k = sd_d / sd_l
            comb = {w["t"]: (w["_x"] + k * (med_lr - lr[w["t"]])) / 2 for w in hv}
            sd_c = _sd(list(comb.values()))
            scale = sd_d / sd_c if sd_c > 0 else 1.0
            for w in hv:
                w["_x"], w["hrv"] = comb[w["t"]] * scale, True

    knots = stress_calib.load_knots(con_derived)
    for w in ok:
        w["s"] = round(stress_calib.score(w["_x"], knots), 1)
        w["zone"] = stress_calib.zone(w["s"])
    for w in windows:
        w.pop("_hr", None)
        w.pop("_x", None)
    n = WINDOW_S // 60
    minutes = {"stress": n * sum(w["zone"] == 3 for w in ok), "recovery": n * sum(w["zone"] == 0 for w in ok),
               "none": n * sum(w["state"] == "none" for w in windows),
               "move": n * sum(w["state"] == "move" for w in windows)}
    return {"status": "ok", "windows": windows, "minutes": minutes,
            "hrv_share": round(sum(w["hrv"] for w in ok) / len(ok), 3)}
