"""Вечерний дневник из приложения кольца (дизайн 2026-12-09-oura-evening-diary-app).

POST /ingest/diary  {"day": "ГГГГ-ММ-ДД", "factors": {ключ: значение}, "note": "что ещё"}
→ factors (source=app); ответ — state(): {"day", "answered", "factors"}.
Анкета заменяет свои ключи дня целиком: снятый ответ удаляется. «Что ещё» (note)
Ассистент разбирает из очереди ru.notify (diary_note); неизменённый текст не ставится
в очередь повторно — его строка и ts остаются прежними.
"""
import sqlite3
import time
import unicodedata
from datetime import date, datetime, timedelta

from fastapi import APIRouter, HTTPException, Request
from fastapi.concurrency import run_in_threadpool

from ru.factors import FACTOR_KEYS, get_factors, validate
from ru.ingest_phone import check_token, derived_path
from ru.i18n import tz
from ru.schema import ensure_ru_schema

router = APIRouter()

FORM_KEYS = tuple(FACTOR_KEYS)          # анкета покрывает все факторы, note — «что ещё»
DAY_START_H = 6                         # до 06:00 МСК ответ — про вчерашний вечер
MAX_AGE_DAYS = 2


def diary_day(now_unix: int) -> str:
    t = datetime.fromtimestamp(now_unix, tz())
    if t.hour < DAY_START_H:
        t -= timedelta(days=1)
    return t.date().isoformat()


def clean_note(s) -> str:
    # без управляющих и форматных символов (Cc/Cf): текст уходит в tmux send-keys
    s = "".join(ch if ch.isspace() or unicodedata.category(ch)[0] != "C" else ""
                for ch in str(s or ""))
    return " ".join(s.split())


def save(con: sqlite3.Connection, day: str, factors: dict, note, now_unix: int) -> None:
    pairs = {k: str(v).strip() for k, v in (factors or {}).items()}
    pairs.pop("note", None)
    text = clean_note(note)
    if text:
        pairs["note"] = text
    validate(day, pairs)
    if not pairs:
        raise ValueError("empty diary")
    today = date.fromisoformat(diary_day(now_unix))
    if not today - timedelta(days=MAX_AGE_DAYS) <= date.fromisoformat(day) <= today:
        raise ValueError(f"day {day} is outside the diary window")
    ensure_ru_schema(con)
    old = con.execute("SELECT value FROM factors WHERE day = ? AND key = 'note'", (day,)).fetchone()
    keep_note = old is not None and old[0] == pairs.get("note")
    with con:
        gone = [k for k in FORM_KEYS if k not in pairs]
        con.executemany("DELETE FROM factors WHERE day = ? AND key = ?", [(day, k) for k in gone])
        con.executemany("INSERT OR REPLACE INTO factors VALUES (?, ?, ?, 'app', ?)",
                        [(day, k, v, int(now_unix)) for k, v in pairs.items()
                         if not (k == "note" and keep_note)])
        # импорт внутри: ru.food сам импортирует ru.diary на уровне модуля
        from ru.food import streak_done
        streak_done(con, day)


def state(con: sqlite3.Connection, day: str) -> dict:
    f = get_factors(con, day)
    return {"day": day, "answered": bool(f), "factors": f}


def _save_json(body: dict) -> dict:
    now = int(time.time())
    con = sqlite3.connect(derived_path(), timeout=15)
    try:
        save(con, body["day"], body["factors"], body["note"], now)
        return state(con, body["day"])
    finally:
        con.close()


@router.post("/ingest/diary")
async def post_diary(request: Request):
    check_token(request)
    try:
        body = await request.json()
    except ValueError:
        raise HTTPException(422, "JSON expected")
    if not isinstance(body, dict) or not isinstance(body.get("day"), str) \
            or not isinstance(body.get("factors", {}), dict) \
            or not isinstance(body.get("note", ""), (str, type(None))):
        raise HTTPException(422, "expected {day, factors, note}")
    body = {"day": body["day"], "factors": body.get("factors") or {}, "note": body.get("note")}
    try:
        return await run_in_threadpool(_save_json, body)
    except ValueError as e:
        raise HTTPException(422, str(e))
