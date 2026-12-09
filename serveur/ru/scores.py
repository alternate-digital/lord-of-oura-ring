"""Оценки ночи (сон, готовность) по шкале Oura и план перерывов на день.

Оценки кольца берутся из derived.db: sleep_scores.score и readiness (readiness_for).
Пока оценки нет — строка «калибровка: нужно ещё N ночей».
"""
import json

from ru.i18n import plural, t

CONTRIB_KEYS = ("rhr", "hrv_balance", "previous_day_activity", "recovery_index", "sleep",
                "sleep_balance", "sleep_regularity", "temperature")


def rating_ru(score):
    """Шкала Oura: ≥ 85 оптимально, 70–84 хорошо, < 70 обратить внимание."""
    if score is None:
        return None
    if score >= 85:
        return t("rating.optimal")
    if score >= 70:
        return t("rating.good")
    return t("rating.attention")


def weak_contributors(contrib, n=2):
    """Русские имена n составляющих с наименьшим score; None пропускаются, при равенстве — порядок ключей."""
    items = [(v.get("score"), i, k) for i, (k, v) in enumerate((contrib or {}).items())
             if isinstance(v, dict) and v.get("score") is not None]
    return [t("contrib." + k) if k in CONTRIB_KEYS else k for _, _, k in sorted(items)[:n]]


def calibration(n_prev):
    k = max(1, 3 - n_prev)
    return t("calibration", k=k, nights=plural("nights", k))


def _int(x):
    return None if x is None else int(round(x))


def night_scores(con, night):
    """{"sleep_score": {...}, "readiness": {...}} для ночи кольца; source всегда "ring"."""
    n_prev = con.execute("SELECT COUNT(*) FROM sleep_scores WHERE night < ?", (night,)).fetchone()[0]
    row = con.execute("SELECT score FROM sleep_scores WHERE night=?", (night,)).fetchone()
    s = _int(row[0]) if row else None
    sleep = {"score": s, "rating": rating_ru(s), "calibration": None if s is not None else calibration(n_prev),
             "source": "ring"}
    r = None
    has_table = con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='readiness'").fetchone()
    if has_table:
        r = con.execute("SELECT score, contributors, provisional FROM readiness WHERE day=?", (night,)).fetchone()
    score = _int(r[0]) if r else None
    weak = []
    if score is not None:
        try:
            weak = weak_contributors(json.loads(r[1] or "{}"))
        except ValueError:
            weak = []
    ready = {"score": score, "rating": rating_ru(score), "provisional": bool(r and r[2]) and score is not None,
             "weak": weak, "calibration": None if score is not None else calibration(n_prev), "source": "ring"}
    return {"sleep_score": sleep, "readiness": ready}


PLAN_STEPS = {
    None: ("plan.no_data",),
    0: ("plan.none",),
    1: ("plan.break",),
    2: ("plan.nap", "plan.nidra", "plan.no_hard"),
}


def make_plan(readiness, deficit_min):
    """План перерывов: срабатывает более тяжёлое условие; без готовности — только по недосыпу."""
    levels = []
    if readiness is not None:
        levels.append(2 if readiness < 70 else 1 if readiness < 85 else 0)
    if deficit_min is not None:
        levels.append(2 if deficit_min > 90 else 1 if deficit_min >= 30 else 0)
    level = max(levels) if levels else None
    reason = []
    if readiness is not None:
        reason.append(t("reason.readiness", n=round(readiness)))
    if deficit_min is not None:
        reason.append(t("reason.debt", n=round(deficit_min)) if round(deficit_min) > 0 else t("reason.no_debt"))
    return {"level": level, "nap": level in (1, 2), "reason": ", ".join(reason) or t("reason.no_data"),
            "steps": [t(k) for k in PLAN_STEPS[level]]}


def day_plan(con, night):
    """План на день после ночи night; None — ночи нет. Пересчитывается из базы, не хранится."""
    from ru.report import norms              # поздний импорт: report импортирует этот модуль
    row = con.execute("SELECT total FROM sleep_scores WHERE night=?", (night,)).fetchone()
    if row is None:
        return None
    norm_total = norms(con, night)["total_min"]
    deficit = None if norm_total is None or row[0] is None else norm_total - round(row[0] * 60)
    return make_plan(night_scores(con, night)["readiness"]["score"], deficit)
