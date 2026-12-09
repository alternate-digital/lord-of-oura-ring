"""Импорт истории из официальной выгрузки Oura (data.zip) в таблицы hist_* derived.db.

Архив недоверенный: читаем zip без распаковки на диск, открываем только файлы
`App Data/<имя>` из белого списка ALLOWED, каждый не больше MAX_FILE_BYTES.
Геолокацию, платежи и прочее не открываем вовсе.

Берём только дни >= since (по умолчанию 2026-01-01).
Ночь = `day` из sleepmodel (дата пробуждения), только `long_sleep`; если таких
периодов на день два — берём более длинный.
Повторный импорт: в одной транзакции удаляем строки в диапазоне ключей этого
импорта и вставляем заново — без дублей.

CLI: python -m ru.import_oura ZIP [--derived PATH] [--since ДАТА] → JSON; ошибка — код 2.
"""
import argparse
import csv
import io
import json
import os
import sqlite3
import sys
import zipfile
from datetime import datetime

from ru.i18n import tz
from ru.report import HIST_WAKE_MIN_EPOCHS, wakes
from ru.schema import ensure_ru_schema

PREFIX = "App Data/"
ALLOWED = ("sleepmodel.csv", "dailysleep.csv", "dailyreadiness.csv", "dailyactivity.csv",
           "dailystress.csv", "tag.csv", "workout.csv", "heartrate.csv", "daytimestress.csv")
MAX_FILE_BYTES = 300 * 1024 * 1024
HR_SOURCES = ("awake", "rest")          # дневной пульс в покое — для нормы стресса
PHASE_STAGE = {"1": "deep", "2": "light", "3": "rem", "4": "awake"}
EPOCHS_PER_5MIN = 10                    # фаза Oura = 5 мин = 10 эпох по 30 с
WAKE_MIN_EPOCHS = HIST_WAKE_MIN_EPOCHS  # пробуждение ≥ 10 мин (дизайн: «≥ 10 мин в 0:30–3:30»)


def _read_csv(zf: zipfile.ZipFile, name: str):
    """Строки CSV `App Data/name` как dict; None — файла нет. Лимит размера — ValueError."""
    assert name in ALLOWED
    try:
        info = zf.getinfo(PREFIX + name)
    except KeyError:
        return None
    if info.file_size > MAX_FILE_BYTES:
        raise ValueError(f"{name}: {info.file_size} bytes exceeds the limit {MAX_FILE_BYTES}")
    with zf.open(info) as f:
        data = f.read(MAX_FILE_BYTES + 1)     # заголовок zip может врать о размере
    if len(data) > MAX_FILE_BYTES:
        raise ValueError(f"{name}: exceeds the limit of {MAX_FILE_BYTES} bytes")
    csv.field_size_limit(max(csv.field_size_limit(), MAX_FILE_BYTES))
    return list(csv.DictReader(io.StringIO(data.decode("utf-8-sig")), delimiter=";"))


def _num(v):
    v = (v or "").strip()
    if not v:
        return None
    try:
        return float(v)
    except ValueError:
        return None


def _int(v):
    x = _num(v)
    return None if x is None else int(round(x))


def _min(v):
    x = _num(v)
    return None if x is None else x / 60


def _unix(v):
    v = (v or "").strip()
    if not v:
        return None
    try:
        d = datetime.fromisoformat(v.replace("Z", "+00:00"))
    except ValueError:
        return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=tz())
    return int(d.timestamp())


def _str(v):
    v = (v or "").strip()
    return v or None


def _hr_items(v):
    try:
        items = json.loads(v).get("items") if v else None
    except (ValueError, AttributeError):
        return None
    return json.dumps(items) if isinstance(items, list) else None


def _night_wakes(phases, start_unix):
    if not phases or start_unix is None:
        return []
    stages = [PHASE_STAGE.get(ch, "light") for ch in phases for _ in range(EPOCHS_PER_5MIN)]
    return wakes(stages, start_unix, min_epochs=WAKE_MIN_EPOCHS)


def _by_day(rows, since):
    return {r["day"]: r for r in rows or [] if (r.get("day") or "") >= since}


def _parse(zf, since):
    files = {n: _read_csv(zf, n) for n in ALLOWED}
    missing = [n for n, rows in files.items() if rows is None]
    sleep_sc = _by_day(files["dailysleep.csv"], since)
    ready = _by_day(files["dailyreadiness.csv"], since)

    best = {}
    for r in files["sleepmodel.csv"] or []:
        d = r.get("day") or ""
        if r.get("type") != "long_sleep" or d < since:
            continue
        if d not in best or (_num(r.get("total_sleep_duration")) or 0) > \
                (_num(best[d].get("total_sleep_duration")) or 0):
            best[d] = r
    nights = []
    for d, r in sorted(best.items()):
        start = _unix(r.get("bedtime_start"))
        phases = _str(r.get("sleep_phase_5_min"))
        nights.append((d, start, _unix(r.get("bedtime_end")),
                       _min(r.get("total_sleep_duration")), _min(r.get("deep_sleep_duration")),
                       _min(r.get("rem_sleep_duration")), _min(r.get("light_sleep_duration")),
                       _min(r.get("awake_time")), _num(r.get("efficiency")), _min(r.get("latency")),
                       _num(r.get("lowest_heart_rate")), _num(r.get("average_heart_rate")),
                       _num(r.get("average_hrv")), _num(r.get("average_breath")),
                       _int(sleep_sc.get(d, {}).get("score")), _int(ready.get(d, {}).get("score")),
                       _num(ready.get(d, {}).get("temperature_deviation")),
                       phases, _hr_items(r.get("heart_rate")), json.dumps(_night_wakes(phases, start))))

    act = _by_day(files["dailyactivity.csv"], since)
    stress = _by_day(files["dailystress.csv"], since)
    days = [(d, _int(act.get(d, {}).get("steps")), _int(act.get(d, {}).get("score")),
             _min(stress.get(d, {}).get("stress_high")), _min(stress.get(d, {}).get("recovery_high")),
             _str(stress.get(d, {}).get("day_summary")))
            for d in sorted(set(act) | set(stress))]

    tags = [(r["id"], r["day"], _unix(r.get("timestamp")), _str(r.get("tags")), _str(r.get("text")))
            for r in files["tag.csv"] or [] if r.get("id") and (r.get("day") or "") >= since]
    workouts = [(r["id"], r["day"], _str(r.get("activity")), _str(r.get("intensity")),
                 _unix(r.get("start_datetime")), _unix(r.get("end_datetime")),
                 _num(r.get("calories")), _str(r.get("source")))
                for r in files["workout.csv"] or [] if r.get("id") and (r.get("day") or "") >= since]

    since_unix = int(datetime.fromisoformat(since).replace(tzinfo=tz()).timestamp())
    hr = {}
    for r in files["heartrate.csv"] or []:
        t, bpm = _unix(r.get("timestamp")), _int(r.get("bpm"))
        if r.get("source") in HR_SOURCES and t is not None and t >= since_unix and bpm is not None:
            hr[t] = (t, bpm, r["source"])
    # daytimestress.csv: колонки перепутаны Oura — recovery_value это стресс, stress_value — восстановление
    # (сверка с dailystress.csv 07.12: R = 0,80–0,84 против −0,2). Пишем уже правильно.
    st = {}
    for r in files["daytimestress.csv"] or []:
        t, s_, rec = _unix(r.get("timestamp")), _num(r.get("recovery_value")), _num(r.get("stress_value"))
        if t is not None and t >= since_unix and (s_ is not None or rec is not None):
            st[t] = (t, s_, rec)
    return nights, days, tags, workouts, sorted(hr.values()), sorted(st.values()), missing


def _replace(con, table, key, rows, cols, key_idx=1):
    """Удалить строки в диапазоне ключей импорта и вставить новые."""
    if not rows:
        return
    keys = [r[key_idx] for r in rows]
    # identifiers are code constants; values are bound parameters
    # nosemgrep: python.sqlalchemy.security.sqlalchemy-execute-raw-query.sqlalchemy-execute-raw-query
    con.execute(f"DELETE FROM {table} WHERE {key} BETWEEN ? AND ?", (min(keys), max(keys)))  # nosec B608 # identifiers are code constants, values are bound
    con.executemany(f"INSERT OR REPLACE INTO {table} VALUES ({','.join('?' * cols)})", rows)


def import_zip(con: sqlite3.Connection, path, since: str = "2026-01-01") -> dict:
    with zipfile.ZipFile(path) as zf:
        nights, days, tags, workouts, hr, st, missing = _parse(zf, since)
    ensure_ru_schema(con)
    with con:
        _replace(con, "hist_night", "night", nights, 20, key_idx=0)
        _replace(con, "hist_day", "day", days, 6, key_idx=0)
        _replace(con, "hist_tag", "day", tags, 5)
        _replace(con, "hist_workout", "day", workouts, 8)
        _replace(con, "hist_hr", "t", hr, 3, key_idx=0)
        _replace(con, "hist_stress", "t", st, 3, key_idx=0)
    all_days = [r[0] for r in nights] + [r[0] for r in days] + [r[1] for r in tags] + [r[1] for r in workouts]
    return {"nights": len(nights), "days": len(days), "tags": len(tags), "workouts": len(workouts),
            "hr": len(hr), "stress": len(st), "range": [min(all_days), max(all_days)] if all_days else [None, None],
            "missing_files": missing}


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="ru.import_oura")
    p.add_argument("zip")
    p.add_argument("--derived", default=os.environ.get("OURA_DERIVED_DB", "/data/derived.db"))
    p.add_argument("--since", default="2026-01-01")
    a = p.parse_args(argv)
    try:
        datetime.fromisoformat(a.since)
        if not zipfile.is_zipfile(a.zip):        # до открытия базы: не создавать пустой derived.db
            raise ValueError(f"{a.zip}: missing or not a zip file")
        con = sqlite3.connect(a.derived)
        try:
            res = import_zip(con, a.zip, a.since)
        finally:
            con.close()
    except (OSError, zipfile.BadZipFile, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    print(json.dumps(res, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
