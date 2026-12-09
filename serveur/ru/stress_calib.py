"""Шкала дневного стресса −100…+100 по истории Oura (квантильное отображение).

Пары: 5-мин окна дня (06:00–17:00 МСК) из hist_hr (средний пульс) и hist_stress
(шкала Oura = стресс − восстановление). Признак x = пульс окна − медиана окон того же дня.
Узлы — квантили x и шкалы через 5 % на первых 70 % пар по времени; метрики совпадения
зон — на последних 30 %. Нет калибровки — DEFAULT_KNOTS (спайк 07.12.2026).
"""
import argparse
import json
import os
import sqlite3
import statistics
import sys
import time
from collections import defaultdict
from datetime import datetime

from ru.i18n import tz

WINDOW_S = 300
DAY_FROM_H, DAY_TO_H = 6, 17
MIN_PAIRS = 500
TRAIN_SHARE = 0.7

DEFAULT_KNOTS = [(-22, -100), (-9.6, -63), (-7.5, -48), (-6.2, -35), (-5, -26), (-4, -19), (-3, -12),
                 (-2.2, -7), (-1.5, -2), (-0.7, 3), (0, 9), (0.7, 15), (1.5, 21), (2.3, 27), (3.2, 33),
                 (4.3, 40), (5.6, 46), (7, 52), (9.2, 58), (12.6, 65), (58.5, 100)]

def score(x, knots):
    """Кусочно-линейно по узлам; за краями — крайнее значение."""
    if x <= knots[0][0]:
        return float(knots[0][1])
    for (x0, y0), (x1, y1) in zip(knots, knots[1:]):
        if x <= x1:
            return float(y0 + (y1 - y0) * (x - x0) / (x1 - x0))
    return float(knots[-1][1])


def zone(s):
    """0 Восстановление (≤ −60), 1 Спокойствие, 2 Напряжение (0…55), 3 Стресс (≥ 55)."""
    if s >= 55:
        return 3
    if s >= 0:
        return 2
    if s > -60:
        return 1
    return 0


def _day_window(t):
    d = datetime.fromtimestamp(t, tz())
    return (d.date().isoformat() if DAY_FROM_H <= d.hour < DAY_TO_H else None), t - t % WINDOW_S


def pairs(der):
    """[(t, dhr, signed)] по дневным окнам, где есть и пульс, и шкала Oura; сортировка по t."""
    hr = defaultdict(list)
    for t, bpm in der.execute("SELECT t, bpm FROM hist_hr WHERE bpm IS NOT NULL"):
        day, w = _day_window(t)
        if day:
            hr[w].append(bpm)
    sig = {}
    for t, s_, r_ in der.execute("SELECT t, stress, recovery FROM hist_stress"):
        day, w = _day_window(t)
        if day:
            sig[w] = (s_ or 0) - (r_ or 0)
    by_day = defaultdict(list)
    for w in sorted(k for k in hr if k in sig):
        by_day[_day_window(w)[0]].append((w, statistics.fmean(hr[w]), sig[w]))
    out = []
    for rows in by_day.values():
        med = statistics.median(m for _, m, _ in rows)
        out.extend((w, m - med, s) for w, m, s in rows)
    out.sort()
    return out


def _quantile(vals, p):
    k = (len(vals) - 1) * p
    i = int(k)
    j = min(i + 1, len(vals) - 1)
    return vals[i] + (vals[j] - vals[i]) * (k - i)


def fit(ps):
    """Узлы на первых 70 % по времени, метрики (та же зона, ±1 зона, сторона) — на последних 30 %."""
    ps = sorted(ps)
    cut = int(len(ps) * TRAIN_SHARE)
    train, test = ps[:cut], ps[cut:]
    xs = sorted(p[1] for p in train)
    ys = sorted(p[2] for p in train)
    knots = []
    for q in range(21):
        x, y = round(_quantile(xs, q / 20), 4), round(_quantile(ys, q / 20), 4)
        if knots and x <= knots[-1][0]:
            knots[-1] = (knots[-1][0], y)      # повтор x (плато пульса) — берём верхний y
            continue
        knots.append((x, y))
    same = near = side = 0
    for _, x, y in test:
        s = score(x, knots)
        zs, zy = zone(s), zone(y)
        same += zs == zy
        near += abs(zs - zy) <= 1
        side += (s >= 0) == (y >= 0)
    n_t = max(len(test), 1)
    return {"knots": knots, "test_zone": round(same / n_t, 3), "test_near": round(near / n_t, 3),
            "test_side": round(side / n_t, 3), "n": len(ps)}


def calibrate(der):
    ps = pairs(der)
    if len(ps) < MIN_PAIRS:
        raise ValueError(f"not enough pairs for calibration: {len(ps)} < {MIN_PAIRS}")
    r = fit(ps)
    meta = {k: v for k, v in r.items() if k != "knots"}
    meta["at"] = int(time.time())
    with der:
        der.execute("DELETE FROM stress_calib")
        der.executemany("INSERT INTO stress_calib VALUES (?,?,?)",
                        [(i, x, y) for i, (x, y) in enumerate(r["knots"])])
        der.execute("DELETE FROM stress_calib_meta")
        der.execute("INSERT INTO stress_calib_meta VALUES (?)", (json.dumps(meta),))
    return r


def load_knots(der):
    try:
        rows = der.execute("SELECT x, y FROM stress_calib ORDER BY i").fetchall()
    except sqlite3.Error:
        rows = []
    return [(x, y) for x, y in rows] if len(rows) >= 2 else DEFAULT_KNOTS


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="calibrate the stress scale against Oura history")
    p.add_argument("--derived", default=os.environ.get("OURA_DERIVED_DB", "/data/derived.db"))
    a = p.parse_args(argv)
    from ru.schema import ensure_ru_schema
    con = sqlite3.connect(a.derived)
    ensure_ru_schema(con)
    try:
        r = calibrate(con)
    except ValueError as e:
        print(json.dumps({"error": str(e)}, ensure_ascii=False))
        return 2
    out = {k: v for k, v in r.items() if k != "knots"}
    out["knots"] = len(r["knots"])
    print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
