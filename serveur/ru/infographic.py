"""Инфографика кольца: JSON блоков для bin/oura-card (AntV Infographic + headless Chrome).

day  — 09:00 МСК за сутки: сигнал болезни, сон ночи D, оценки, пульс/HRV против нормы, шаги D−1, стресс
       за окно D−1 09:00 … D 09:00;
week — суббота 10:00 МСК за дни S−7 … S−1: сон, оценки, шаги по дням, лучшая/худшая ночь, обычный отбой, вывод;
stress — 17:00 МСК: стресс по 5-мин окнам от подъёма до 17:00 (ru.stress.stress_timeline), блок zones.

Блоки: banner{text} · stats{title, items[{label, value, sub}]} · text{title, lines} ·
antv{height, format: int|num1, options} (опции AntV без функций; format → valueFormatter в card.js) ·
zones{height, t0, t1, windows[{t, s, zone, state}], ticks[{t, label}]} (свой SVG в card.js).
Пустой блок пропускается; нет блоков — картинки нет.

CLI: python -m ru.infographic [--raw] [--derived] day|week|stress [ДАТА]  (по умолчанию — сегодня МСК)
"""
import argparse
import json
import os
import sqlite3
import sys
from datetime import date, datetime, timedelta

from ru import stress
from ru.i18n import decimal, dm, lang, t, tz

BLOCK_H = {"banner": 70, "stats": 150, "text": 50}
TEXT_LINE_H = 30
CARD_PAD_H = 80
RINGS_H = 230
RING_SIZE = 170   # кольцо шире — подпись «Готовность — обратить внимание, предв.» влезает в 2 строки
BAR_H = 200
COLUMN_H = 300
ZONES_H = 360


def _dm(d: str) -> str:
    return dm(date.fromisoformat(d))


def _wd(d: str) -> str:
    return t("ig.wd").split("|")[date.fromisoformat(d).weekday()]


def dur(minutes) -> str:
    m = int(round(minutes))
    h, mm = divmod(m, 60)
    if h == 0:
        return t("unit.min", n=mm)
    return t("unit.h", h=h) if mm == 0 else t("unit.h_min", h=h, m=mm)


def thousands(n) -> str:
    s = f"{int(round(n)):,}"
    return s.replace(",", " ") if lang() == "ru" else s


def _hhmm(ts) -> str:
    return datetime.fromtimestamp(ts, tz()).strftime("%H:%M")


def _vs_norm(value, norm) -> str:
    if value is None or norm is None:
        return ""
    d = int(round(value)) - int(round(norm))
    if d == 0:
        return t("ig.eq_norm", n=int(round(norm)))
    return t("ig.vs_norm", arrow="↑" if d > 0 else "↓", d=abs(d), n=int(round(norm)))


def _antv(structure, item, title, items, height, fmt="int", **item_opts):
    return {"type": "antv", "height": height, "format": fmt, "options": {
        "design": {"title": "default", "structure": {"type": structure},
                   "items": [{"type": item, "showIcon": False, "usePaletteColor": True, **item_opts}]},
        "data": {"title": title, "items": items}}}


def _height(blocks) -> int:
    h = CARD_PAD_H
    for b in blocks:
        if b["type"] in ("antv", "zones"):
            h += b["height"]
        else:
            h += BLOCK_H[b["type"]] + (TEXT_LINE_H * len(b["lines"]) if b["type"] == "text" else 0)
    return h


def _card(kind, title, blocks):
    return {"kind": kind, "title": title, "height": _height(blocks), "blocks": blocks}


# ---------- день ----------

def _sleep_blocks(n):
    out = []
    norm = n.get("norm") or {}
    total = n.get("total_sleep_min")
    sub = t("ig.norm", v=dur(norm['total_min'])) if norm.get("total_min") is not None else ""
    out.append({"type": "stats", "title": t("ig.sleep"), "items": [
        {"label": t("ig.slept"), "value": dur(total) if total is not None else "—", "sub": sub},
        {"label": t("ig.bedtime"), "value": n.get("bedtime") or "—", "sub": ""},
        {"label": t("ig.wake"), "value": n.get("wake_time") or "—", "sub": ""}]})
    rings = []
    for key, name in (("sleep_score", t("ig.sleep_score")), ("readiness", t("ig.readiness"))):
        s = n.get(key) or {}
        if s.get("score") is None:
            continue
        label = f"{name} — {s['rating']}"
        if s.get("provisional"):
            label += t("ig.prelim")
        rings.append({"label": label, "value": s["score"]})
    if rings:
        out.append(_antv("list-row", "circular-progress", t("ig.scores"), rings, RINGS_H, size=RING_SIZE))
    else:
        cal = [c for c in ((n.get("sleep_score") or {}).get("calibration"),
                           (n.get("readiness") or {}).get("calibration")) if c]
        if cal:
            out.append({"type": "text", "title": t("ig.scores"), "lines": [cal[0]]})
    hr, hrv = n.get("hr_min"), n.get("hrv_rmssd")
    if hr is not None or hrv is not None:
        out.append({"type": "stats", "title": t("ig.hr_hrv"), "items": [
            {"label": t("ig.rhr"), "value": t("ig.bpm", n=int(round(hr))) if hr is not None else "—",
             "sub": _vs_norm(hr, norm.get("hr_min"))},
            {"label": "HRV", "value": t("ig.ms", n=int(round(hrv))) if hrv is not None else "—",
             "sub": _vs_norm(hrv, norm.get("hrv"))}]})
    return out


def _activity_blocks(act, prev_day):
    if not act:
        return []
    mins = [act.get("low_min"), act.get("medium_min"), act.get("high_min")]
    if act.get("steps") is None and all(m is None for m in mins):
        return []
    out = [{"type": "stats", "title": t("ig.steps_for", d=_dm(prev_day)), "items": [
        {"label": t("ig.steps"), "value": thousands(act["steps"]) if act.get("steps") is not None else "—", "sub": ""},
        {"label": t("ig.activity"), "value": t("unit.min", n=int(round(sum(m or 0 for m in mins)))),
         "sub": t("ig.activity_sub")}]}]
    if any(m is not None for m in mins):
        out.append(_antv("chart-bar", "simple", t("ig.activity_min"),
                         [{"label": k, "value": int(round(m or 0))}
                          for k, m in zip((t("ig.low"), t("ig.mid"), t("ig.high")), mins)], BAR_H))
    return out


def _stress_block(st):
    if not st or st.get("status") != "ok":
        return []
    lines = [t("ig.stress_line", a=_hhmm(e['start_unix']), b=_hhmm(e['end_unix']),
               hr=int(round(e['hr_mean'])), base=int(round(e['hr_base']))) for e in st.get("episodes") or []]
    return [{"type": "text", "title": t("ig.stress"), "lines": lines or [t("ig.stress_none")]}]


def build_day(data: dict) -> dict:
    """data = {day, night: night_report|None, activity: {steps, low_min, medium_min, high_min}|None, stress}."""
    d = data["day"]
    prev = (date.fromisoformat(d) - timedelta(days=1)).isoformat()
    n = data.get("night")
    blocks = []
    if n and (n.get("illness") or {}).get("alert"):
        blocks.append({"type": "banner", "text": n["illness"]["text"]})
    if n:
        blocks += _sleep_blocks(n)
    blocks += _activity_blocks(data.get("activity"), prev)
    blocks += _stress_block(data.get("stress"))
    return _card("day", t("ig.day_title", d=_dm(d), wd=_wd(d)), blocks)


def _activity(der, day):
    try:
        r = der.execute("SELECT steps, low_min, medium_min, high_min FROM activity_daily WHERE day=?",
                        (day,)).fetchone()
    except sqlite3.Error:
        return None
    return dict(zip(("steps", "low_min", "medium_min", "high_min"), r)) if r else None


def gather_day(der, raw, day: str) -> dict:
    from ru.report import night_report
    try:
        n = night_report(der, raw, day)
    except (KeyError, sqlite3.Error):
        n = None
    d = date.fromisoformat(day)
    t1 = int(datetime(d.year, d.month, d.day, 9, 0, tzinfo=tz()).timestamp())
    try:
        st = stress.stress_episodes(raw, der, t1 - 86400, t1)
    except sqlite3.Error:
        st = {"status": "no_day_data", "episodes": []}
    return {"day": day, "night": n, "activity": _activity(der, (d - timedelta(days=1)).isoformat()),
            "stress": st}


def day_card(der, raw, day: str) -> dict:
    return build_day(gather_day(der, raw, day))


# ---------- неделя ----------

def _label(d: str) -> str:
    return f"{_wd(d)} {_dm(d)}"


def _vs_norm_min(avg, norm) -> str:
    d = int(round(avg)) - int(round(norm))
    if abs(d) < 10:
        return t("ig.as_usual")
    return t("ig.more_norm" if d > 0 else "ig.less_norm", d=dur(abs(d)))


def build_week(data: dict) -> dict:
    """data = {saturday, days: [{day, sleep_min, score, bedtime, steps}] (S−7…S−1), norm: {n, total_min}}."""
    sat = date.fromisoformat(data["saturday"])
    first, last = (sat - timedelta(days=7)).isoformat(), (sat - timedelta(days=1)).isoformat()
    days = data.get("days") or []
    norm = data.get("norm") or {}
    norm_min = norm.get("total_min") if norm.get("n") else None
    slept = [d for d in days if d.get("sleep_min") is not None]
    scored = [d for d in slept if d.get("score") is not None]
    walked = [d for d in days if d.get("steps") is not None]
    blocks = []
    if slept:
        title = t("ig.sleep_h") + (t("ig.norm_h", v=decimal(norm_min / 60)) if norm_min else "")
        blocks.append(_antv("chart-column", "simple", title,
                            [{"label": _label(d["day"]), "value": round(d["sleep_min"] / 60, 1)} for d in slept],
                            COLUMN_H, "num1"))
    if scored:
        blocks.append(_antv("chart-column", "simple", t("ig.sleep_score"),
                            [{"label": _label(d["day"]), "value": int(d["score"])} for d in scored], COLUMN_H))
    if walked:
        blocks.append(_antv("chart-column", "simple", t("ig.steps"),
                            [{"label": _label(d["day"]), "value": int(d["steps"])} for d in walked], COLUMN_H))
    items = []
    if len(slept) >= 2:
        if len(scored) >= 2:
            key, pool, sub = (lambda d: d["score"]), scored, (lambda d: t("ig.score_n", n=int(d['score'])))
        else:
            key, pool, sub = (lambda d: d["sleep_min"]), slept, (lambda d: dur(d["sleep_min"]))
        best, worst = max(pool, key=key), min(pool, key=key)
        items += [{"label": t("ig.best"), "value": _label(best["day"]), "sub": sub(best)},
                  {"label": t("ig.worst"), "value": _label(worst["day"]), "sub": sub(worst)}]
    from ru.report import tod_median
    bed = tod_median(d.get("bedtime") for d in slept)
    if bed:
        items.append({"label": t("ig.usual_bed"), "value": bed, "sub": ""})
    if items:
        blocks.append({"type": "stats", "title": t("ig.summary"), "items": items})
    parts = []
    if slept:
        avg = sum(d["sleep_min"] for d in slept) / len(slept)
        s = t("ig.avg_sleep", d=dur(avg))
        if norm_min:
            s += f" — {_vs_norm_min(avg, norm_min)}"
        parts.append(s)
    if walked:
        parts.append(t("ig.avg_steps", n=thousands(sum(d['steps'] for d in walked) / len(walked))))
    if parts:
        blocks.append({"type": "text", "title": t("ig.takeaway"), "lines": ["; ".join(parts)]})
    return _card("week", t("ig.week_title", a=_dm(first), b=_dm(last)), blocks)


def gather_week(der, raw, saturday: str) -> dict:
    from ru.report import history_nights, norms
    sat = date.fromisoformat(saturday)
    if sat.weekday() != 5:
        raise ValueError(f"{saturday} is not a Saturday")
    span = [(sat - timedelta(days=k)).isoformat() for k in range(7, 0, -1)]
    try:
        hist = {h["night"]: h for h in history_nights(der) if span[0] <= h["night"] <= span[-1]}
        norm = norms(der, span[0])
    except sqlite3.Error:
        hist, norm = {}, {"n": 0, "total_min": None}
    days = []
    for d in span:
        h = hist.get(d) or {}
        act = _activity(der, d) or {}
        days.append({"day": d, "sleep_min": h.get("total_min"), "score": h.get("sleep_score"),
                     "bedtime": h.get("bedtime"), "steps": act.get("steps")})
    return {"saturday": saturday, "days": days, "norm": {"n": norm["n"], "total_min": norm["total_min"]}}


def week_card(der, raw, saturday: str) -> dict:
    return build_week(gather_week(der, raw, saturday))


# ---------- график стресса ----------

def build_stress(data: dict) -> dict:
    """data = {day, t0, t1, timeline: stress_timeline}. Пустое утро до первого окна с пульсом обрезается
    до целого часа МСК. Нет данных дня — блоков нет."""
    d, t0, t1, tl = data["day"], data["t0"], data["t1"], data["timeline"]
    ws = [w for w in tl.get("windows") or [] if t0 - stress.WINDOW_S < w["t"] < t1]
    if tl.get("status") != "ok" or not ws:
        return _card("stress", t("ig.stress_title", d=_dm(d)), [])
    first = next((w["t"] for w in ws if w["state"] != "none"), ws[0]["t"])
    start = max(t0, first - first % 3600)
    ws = [w for w in ws if w["t"] >= start - start % stress.WINDOW_S]
    n = lambda f: stress.WINDOW_S // 60 * sum(1 for w in ws if f(w))   # noqa: E731
    lines = [t("ig.st_zones", a=dur(n(lambda w: w['zone'] == 3)), b=dur(n(lambda w: w['zone'] == 0))),
             t("ig.st_none", a=dur(n(lambda w: w['state'] == 'none')), b=dur(n(lambda w: w['state'] == 'move'))),
             t("ig.st_hrv", p=int(round(100 * (tl.get('hrv_share') or 0))))]
    h = start + (-start) % 3600
    ticks = []
    while h <= t1:
        ticks.append({"t": h, "label": datetime.fromtimestamp(h, tz()).strftime("%H")})
        h += 3600
    zones = {"type": "zones", "height": ZONES_H, "t0": start, "t1": t1, "ticks": ticks,
             "windows": [{"t": w["t"], "s": w["s"], "zone": w["zone"], "state": w["state"]} for w in ws]}
    return _card("stress", t("ig.stress_title_span", d=_dm(d), a=_hhmm(start), b=_hhmm(t1)),
                 [{"type": "text", "title": t("ig.total"), "lines": lines}, zones])


def gather_stress(der, raw, day: str) -> dict:
    t0 = stress.day_start(der, day)
    t1 = stress._msk_unix(day, stress.DAY_END_H)
    return {"day": day, "t0": t0, "t1": t1, "timeline": stress.stress_timeline(raw, der, t0, t1)}


def stress_card(der, raw, day: str) -> dict:
    return build_stress(gather_stress(der, raw, day))


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="ru.infographic")
    p.add_argument("--raw", default=os.environ.get("OURA_RAW_DB", "/data/oura.db"))
    p.add_argument("--derived", default=os.environ.get("OURA_DERIVED_DB", "/data/derived.db"))
    p.add_argument("kind", choices=("day", "week", "stress"))
    p.add_argument("day", nargs="?")
    a = p.parse_args(argv)
    day = a.day or datetime.now(tz()).date().isoformat()
    der = sqlite3.connect(a.derived) if os.path.exists(a.derived) else sqlite3.connect(":memory:")
    raw = sqlite3.connect(f"file:{a.raw}?mode=ro", uri=True) if os.path.exists(a.raw) \
        else sqlite3.connect(":memory:")
    try:
        card = {"day": day_card, "week": week_card, "stress": stress_card}[a.kind](der, raw, day)
    except ValueError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    finally:
        der.close()
        raw.close()
    print(json.dumps(card, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
