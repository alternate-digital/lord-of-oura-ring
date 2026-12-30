"""POST /ingest/phone — интервалы включённого экрана и заряд кольца с телефона.

Токен — заголовок X-Oura-Token, как в /ingest/events (OURA_PHONE_TOKEN / OURA_PC_TOKEN).
Интервалы экрана хранятся слитыми: пересекающиеся и соприкасающиеся объединяются.
Неверный интервал экрана или шагов отбрасывается (поле `skipped`), остальное пакета
принимается: 11.12 интервал экрана короче секунды (end == start) сутки отклонял
весь пакет телефона с 422 (экран, шаги, заряд не доходили).
"""
import logging
import hmac
import os
import sqlite3
from typing import Any, List, Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field, model_validator

from ru.schema import ensure_ru_schema

MAX_INTERVAL_S = 24 * 3600

router = APIRouter()
log = logging.getLogger("uvicorn.error")


class ScreenInterval(BaseModel):
    start_unix: int
    end_unix: int

    @model_validator(mode="after")
    def _check(self):
        if self.end_unix <= self.start_unix:
            raise ValueError("end_unix must be greater than start_unix")
        if self.end_unix - self.start_unix > MAX_INTERVAL_S:
            raise ValueError("interval longer than 24 h")
        return self


MAX_STEP_INTERVAL_S = 12 * 3600


class StepInterval(BaseModel):
    """Шаги шагомера телефона (TYPE_STEP_COUNTER) за интервал."""
    start_unix: int
    end_unix: int
    steps: int = Field(ge=0, le=50000)

    @model_validator(mode="after")
    def _check(self):
        if self.end_unix <= self.start_unix:
            raise ValueError("end_unix must be greater than start_unix")
        if self.end_unix - self.start_unix > MAX_STEP_INTERVAL_S:
            raise ValueError("step interval longer than 12 h")
        return self


class PhonePayload(BaseModel):
    screen: List[Any] = Field(default_factory=list, max_length=5000)
    steps: List[Any] = Field(default_factory=list, max_length=5000)
    ring_battery_pct: Optional[int] = Field(default=None, ge=0, le=100)
    captured_unix: int


def _tokens():
    return [t for t in (os.environ.get("OURA_PHONE_TOKEN", ""),
                        os.environ.get("OURA_PC_TOKEN", "")) if t]


def check_token(request: Request) -> None:
    tokens = _tokens()
    if not tokens:
        raise HTTPException(503, "OURA_PHONE_TOKEN is not set")
    got = request.headers.get("x-oura-token", "")
    if not any(hmac.compare_digest(t, got) for t in tokens):
        raise HTTPException(401, "invalid X-Oura-Token")


def derived_path() -> str:
    return os.environ.get("OURA_DERIVED_DB", "/srv/oura/derived.db")


def add_screen_interval(con: sqlite3.Connection, start: int, end: int) -> bool:
    """Добавляет интервал, сливая его с пересекающимися. True — если что-то изменилось."""
    rows = con.execute(
        "SELECT start_unix, end_unix FROM screen_intervals WHERE start_unix <= ? AND end_unix >= ?",
        (end, start)).fetchall()
    if any(s <= start and e >= end for s, e in rows):
        return False
    new_s = min([start] + [s for s, _ in rows])
    new_e = max([end] + [e for _, e in rows])
    con.executemany("DELETE FROM screen_intervals WHERE start_unix = ?", [(s,) for s, _ in rows])
    con.execute("INSERT INTO screen_intervals VALUES (?, ?)", (new_s, new_e))
    return True


async def _payload(request: Request) -> PhonePayload:
    from pydantic import ValidationError
    try:
        return PhonePayload.model_validate(await request.json())
    except ValidationError as e:
        raise HTTPException(422, e.errors(include_url=False, include_context=False,
                                          include_input=False))
    except ValueError:
        raise HTTPException(422, "body is not JSON")


def _valid(model, items) -> tuple:
    """(годные интервалы, сколько отброшено); причина отброса — в журнал, без значений."""
    from pydantic import ValidationError
    ok, bad = [], 0
    for it in items:
        try:
            ok.append(model.model_validate(it))
        except ValidationError as e:
            bad += 1
            log.warning("ingest/phone: %s отброшен: %s", model.__name__,
                        "; ".join(err["msg"] for err in e.errors(include_url=False, include_input=False)))
    return ok, bad


@router.post("/ingest/phone")
async def ingest_phone(request: Request):
    check_token(request)
    p = await _payload(request)
    screen, bad_screen = _valid(ScreenInterval, p.screen)
    steps, bad_steps = _valid(StepInterval, p.steps)
    con = sqlite3.connect(derived_path(), timeout=15)
    try:
        con.execute("PRAGMA busy_timeout=15000")
        ensure_ru_schema(con)
        added = sum(add_screen_interval(con, iv.start_unix, iv.end_unix)
                    for iv in sorted(screen, key=lambda i: i.start_unix))
        steps_added = 0
        for iv in steps:
            steps_added += con.execute("INSERT OR IGNORE INTO phone_steps VALUES (?, ?, ?)",
                                       (iv.start_unix, iv.end_unix, iv.steps)).rowcount
        battery = p.ring_battery_pct is not None
        if battery:
            con.execute("INSERT OR REPLACE INTO ring_battery VALUES (?, ?)",
                        (p.captured_unix, p.ring_battery_pct))
        con.commit()
    finally:
        con.close()
    return {"screen_added": added, "steps_added": steps_added, "battery": battery,
            "skipped": bad_screen + bad_steps}
