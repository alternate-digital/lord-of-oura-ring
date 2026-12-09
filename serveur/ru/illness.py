"""Сигнал «похоже на начало простуды» в утреннем разборе.

Признак ночи: отклонение температуры ≥ +0,4 °C и (пульс покоя ≥ нормы + 4 или HRV ≤ 85 % нормы).
Сигнал: признак две ночи подряд или температура ≥ +1,0 °C в эту ночь.
Норма пульса и HRV — медианы 30 прошлых ночей (кольцо + выгрузка Oura, ru.report.norms).
Температура: ночь кольца — sleep_scores.temp_dev (после калибровки), иначе hist_night.temp_dev Oura.
"""
import argparse
import json
import os
import sqlite3
import sys
from datetime import date, timedelta

from ru.i18n import decimal, t

TEMP_UP = 0.4
TEMP_STRONG = 1.0
HR_UP = 4.0
HRV_DOWN = 0.15
NORM_N = 30


def _source(con, night):
    """(temp_dev, hr_min, hrv, source) ночи: кольцо, если у него есть температура, иначе выгрузка Oura."""
    for sql, src in (("SELECT temp_dev, hr_min, hrv_rmssd FROM sleep_scores WHERE night=?", "ring"),
                     ("SELECT temp_dev, hr_min, hrv_avg FROM hist_night WHERE night=?", "oura_export")):
        try:
            r = con.execute(sql, (night,)).fetchone()
        except sqlite3.Error:
            r = None
        if r and r[0] is not None:
            return r[0], r[1], r[2], src
    return None


def night_flags(con, night):
    """Признаки ночи против нормы; None — нет ночи или температуры."""
    from ru.report import norms              # поздний импорт: report импортирует этот модуль
    s = _source(con, night)
    if s is None:
        return None
    temp, hr, hrv, src = s
    nm = norms(con, night, n=NORM_N)
    d_hr = None if hr is None or nm["hr_min"] is None else round(hr - nm["hr_min"], 1)
    ratio = None if hrv is None or not nm["hrv"] else hrv / nm["hrv"] - 1
    d_hrv = None if ratio is None else round(ratio * 100)
    hr_up = hr is not None and nm["hr_min"] is not None and hr - nm["hr_min"] >= HR_UP
    hrv_down = ratio is not None and ratio <= -HRV_DOWN + 1e-9    # пороги — по точным значениям, не по округлённым
    temp = round(temp, 2)
    return {"temp_dev": temp, "d_hr": d_hr, "d_hrv_pct": d_hrv, "hr_up": hr_up, "hrv_down": hrv_down,
            "sign": temp >= TEMP_UP and (hr_up or hrv_down), "strong": temp >= TEMP_STRONG,
            "source": src, "norm_n": nm["n"]}


def _num(x, digits=1):
    s = decimal(abs(x), digits)
    return ("+" if x >= 0 else "−") + s


def text(f):
    parts = [t("ill.temp", v=_num(f['temp_dev']))]
    if f["hr_up"]:
        parts.append(t("ill.hr", v=_num(f['d_hr'], 0)))
    if f["hrv_down"]:
        parts.append(t("ill.hrv", v=_num(f['d_hrv_pct'], 0)))
    return t("ill.text", parts=", ".join(parts), advice=t("ill.advice"))


def check(con, night):
    """{"alert": False} или {"alert": True, "reason", "text", "temp_dev", "d_hr", "d_hrv_pct", "source"}."""
    f = night_flags(con, night)
    if f is None:
        return {"alert": False}
    prev = (date.fromisoformat(night) - timedelta(days=1)).isoformat()
    reason = None
    if f["sign"]:
        p = night_flags(con, prev)
        if p and p["sign"]:
            reason = t("ill.two_nights")
    if reason is None and f["strong"]:
        reason = t("ill.strong")
    if reason is None:
        return {"alert": False, "temp_dev": f["temp_dev"], "d_hr": f["d_hr"], "d_hrv_pct": f["d_hrv_pct"]}
    return {"alert": True, "reason": reason, "text": text(f), "temp_dev": f["temp_dev"], "d_hr": f["d_hr"],
            "d_hrv_pct": f["d_hrv_pct"], "source": f["source"]}


def adjust_plan(plan, ill):
    """При сигнале: в плане дня нет интенсивной тренировки, в причине — «признаки болезни»."""
    if plan is None or not ill.get("alert"):
        return plan
    no_hard, ill_word = t("plan.no_hard"), t("reason.illness")
    steps = [s for s in plan["steps"] if s != t("plan.no_data")]
    if no_hard not in steps:
        steps.append(no_hard)
    reason = ill_word if plan.get("level") is None else plan["reason"] + ", " + ill_word
    return {**plan, "steps": steps, "reason": reason}


def backtest(con):
    """Срабатывания по всем ночам кольца и выгрузки — для проверки порогов."""
    nights = set()
    for sql in ("SELECT night FROM sleep_scores", "SELECT night FROM hist_night"):
        try:
            nights.update(r[0] for r in con.execute(sql))
        except sqlite3.Error:
            pass
    out = []
    for n in sorted(nights):
        c = check(con, n)
        if c["alert"]:
            out.append({"night": n, "reason": c["reason"], "temp_dev": c["temp_dev"], "d_hr": c["d_hr"],
                        "d_hrv_pct": c["d_hrv_pct"]})
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="ru.illness")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check").add_argument("night")
    sub.add_parser("backtest")
    a = ap.parse_args(argv)
    con = sqlite3.connect(f"file:{os.environ.get('OURA_DERIVED_DB', 'derived.db')}?mode=ro", uri=True)
    res = check(con, a.night) if a.cmd == "check" else backtest(con)
    json.dump(res, sys.stdout, ensure_ascii=False, indent=1)
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
