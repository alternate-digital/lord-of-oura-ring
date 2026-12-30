"""Дневник вечера: факторы сна, которые кольцо не видит.

День — вечер перед ночью (факторы 08.12 объясняют ночь с 08.12 на 09.12).
CLI (в контейнере):  python -m ru.factors add 2026-12-08 caffeine_last=15:30 mind_load=4
                     python -m ru.factors show 2026-12-08
Код 2 — неверный ключ или значение, ничего не записано.
"""
import argparse
import os
import re
import sqlite3
import sys
import time
from datetime import date

from ru.schema import ensure_ru_schema

FACTOR_KEYS = {"caffeine_last": "0|HH:MM", "meditation": "0|1", "mind_load": "1-5",
               "alcohol": "0|1", "late_meal": "0|1", "workout": "0|1|HH:MM",
               "walk": "0|1", "rules": "0|1", "trigger": "text100", "note": "text"}

_HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
_CHECK = {
    "HH:MM": lambda v: bool(_HHMM.match(v)),
    "0|1": lambda v: v in ("0", "1"),
    "1-5": lambda v: v in ("1", "2", "3", "4", "5"),
    "0|HH:MM": lambda v: v == "0" or bool(_HHMM.match(v)),  # 0 — кофеина не было
    "0|1|HH:MM": lambda v: v in ("0", "1") or bool(_HHMM.match(v)),
    "text": lambda v: 0 < len(v) <= 500,
    "text100": lambda v: 0 < len(v) <= 100,
}


def _check_day(day: str) -> None:
    try:
        if date.fromisoformat(day).isoformat() != day:
            raise ValueError
    except ValueError:
        raise ValueError(f"day must be YYYY-MM-DD: {day!r}")


def validate(day: str, pairs: dict) -> None:
    _check_day(day)
    for k, v in pairs.items():
        if k not in FACTOR_KEYS:
            raise ValueError(f"unknown factor {k!r}; known: {', '.join(FACTOR_KEYS)}")
        if not _CHECK[FACTOR_KEYS[k]](str(v).strip()):
            raise ValueError(f"{k}={v!r}: expected {FACTOR_KEYS[k]}")


def add_factors(con: sqlite3.Connection, day: str, pairs: dict, source: str = "tg") -> None:
    validate(day, pairs)
    ensure_ru_schema(con)
    now = int(time.time())
    with con:
        con.executemany("INSERT OR REPLACE INTO factors VALUES (?, ?, ?, ?, ?)",
                        [(day, k, str(v).strip(), source, now) for k, v in pairs.items()])


def remove_factor(con: sqlite3.Connection, day: str, key: str) -> None:
    ensure_ru_schema(con)
    with con:
        con.execute("DELETE FROM factors WHERE day = ? AND key = ?", (day, key))


def get_factors(con: sqlite3.Connection, day: str) -> dict:
    ensure_ru_schema(con)
    return dict(con.execute("SELECT key, value FROM factors WHERE day = ? ORDER BY key", (day,)))


def _parse_pairs(items):
    pairs = {}
    for it in items:
        if "=" not in it:
            raise ValueError(f"expected key=value: {it!r}")
        k, v = it.split("=", 1)
        pairs[k.strip()] = v
    return pairs


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="ru.factors")
    ap.add_argument("--db", default=os.environ.get("OURA_DERIVED_DB", "/data/derived.db"))
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("add")
    a.add_argument("day")
    a.add_argument("pairs", nargs="+")
    s = sub.add_parser("show")
    s.add_argument("day")
    args = ap.parse_args(argv)
    con = sqlite3.connect(args.db, timeout=15)
    try:
        if args.cmd == "add":
            add_factors(con, args.day, _parse_pairs(args.pairs))
            print(f"saved: {args.day} " + " ".join(args.pairs))
        else:
            _check_day(args.day)
            for k, v in get_factors(con, args.day).items():
                print(f"{k}={v}")
    except ValueError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    finally:
        con.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
