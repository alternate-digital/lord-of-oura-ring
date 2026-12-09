"""Эталонная прогулка: множитель шагомера телефона.

Эталон — метры прогулки и рост (шаг ≈ 0,415 роста) или шаги, если им можно верить.
phone_k = эталон / шаги телефона за тот же интервал. derive_night умножает на него все
интервалы телефона, кольцо калибруется уже под исправленный телефон.
CLI (в контейнере):
    python -m ru.steps_calib set 2027-01-10T13:00:00+03:00 2027-01-10T13:25:40+03:00 --meters 2000 --height 180
    python -m ru.steps_calib set START END --steps 2800
    python -m ru.steps_calib show
Код 2 — время без пояса, нет эталона, мало шагов телефона или множитель вне 0,8…1,5;
ничего не записано.
"""
import argparse
import os
import sqlite3
import sys
import time
from datetime import datetime

import oura_core as oc
from ru.schema import ensure_ru_schema


def _unix(s: str) -> int:
    t = datetime.fromisoformat(s)
    if t.tzinfo is None:
        raise ValueError(f"time without a time zone: {s!r}")
    return int(t.timestamp())


def _ref(steps, meters, height):
    if steps:
        return steps
    if meters and height:
        return oc.steps_from_distance(meters, height)
    raise ValueError("reference needed: --steps N or --meters M --height CM")


def save_walk(con, start: int, end: int, ref: int, meters=None, height=None) -> float:
    ensure_ru_schema(con)
    phone = con.execute("SELECT start_unix, end_unix, steps FROM phone_steps"
                        " WHERE end_unix > ? AND start_unix < ?", (start, end)).fetchall()
    ph = oc.phone_in(phone, start, end)
    k = oc.phone_k_from_walk(phone, start, end, ref)
    if k is None:
        raise ValueError(f"phone {ph:.0f} steps, reference {ref}: factor not saved"
                         f" (need ≥ {oc.CALIB_PHONE_MIN} phone steps and"
                         f" {oc.PHONE_K_RANGE[0]}…{oc.PHONE_K_RANGE[1]})")
    with con:
        con.execute("INSERT OR REPLACE INTO steps_calib VALUES (1, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (k, start, end, ref, int(round(ph)), meters, height, int(time.time())))
    return k


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="ru.steps_calib")
    ap.add_argument("--db", default=os.environ.get("OURA_DERIVED_DB", "/data/derived.db"))
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("set")
    a.add_argument("start")
    a.add_argument("end")
    a.add_argument("--steps", type=int)
    a.add_argument("--meters", type=int)
    a.add_argument("--height", type=int, help="height, cm")
    sub.add_parser("show")
    args = ap.parse_args(argv)
    con = sqlite3.connect(args.db, timeout=15)
    try:
        if args.cmd == "set":
            ref = _ref(args.steps, args.meters, args.height)
            meters, height = (None, None) if args.steps else (args.meters, args.height)
            k = save_walk(con, _unix(args.start), _unix(args.end), ref, meters, height)
            print(f"phone_k={k:.3f} reference {ref} steps")
        else:
            ensure_ru_schema(con)
            row = con.execute("SELECT phone_k, start_unix, end_unix, ref_steps, phone_steps, meters,"
                              " height_cm FROM steps_calib WHERE id=1").fetchone()
            print("no reference, phone_k=1" if not row else
                  "phone_k={:.3f} interval {}–{} reference {} phone {} meters {} height {}".format(*row))
    except ValueError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    finally:
        con.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
