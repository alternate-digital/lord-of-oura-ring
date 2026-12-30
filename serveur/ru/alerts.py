"""Лента событий для приложения: `GET /ingest/alerts?since=<id>` (дизайн 09.12).

События те же, что у `ru.notify` (ночь, стресс, перерыв, шаги, активность), но без
фильтра `activity_settings.tg_notify`: приложение показывает уведомления всегда.
Записи — `app_alerts` с UNIQUE(kind, key): повторный проход не плодит событий.
Телефон помнит `last` (id) в своих prefs, поэтому `since=0` на первом запуске
получает только свежее: за 6 ч и не больше 3.
"""
import os
import sqlite3
import time
from datetime import datetime

from fastapi import APIRouter, Request
from fastapi.concurrency import run_in_threadpool

from ru.i18n import t, tz
from ru.ingest_phone import check_token, derived_path
from ru.schema import ensure_ru_schema

router = APIRouter()

FEED_WINDOW_S = 6 * 3600      # первому опросу — только за последние 6 ч
FEED_MAX = 3                  # …и не больше трёх
FEED_KEEP_S = 30 * 24 * 3600  # старые записи чистим

APP_KINDS = ("night", "night_fix", "night_sync", "stress", "break", "steps", "act_goal", "act_behind", "walk",
             "food_guests", "food_risk", "food_party", "food_weight", "streak_wait",
             "streak_milestone", "diary_ask")
TITLES = {"night": "al.night", "night_fix": "al.night_fix", "night_sync": "al.night_sync", "stress": "al.stress", "break": "al.break", "steps": "al.steps",
          "act_goal": "al.act_goal", "act_behind": "al.act_behind", "walk": "al.walk",
          "food_guests": "al.food_guests", "food_risk": "al.food_risk", "food_party": "al.food_party",
          "food_weight": "al.food_weight", "streak_wait": "al.streak_wait",
          "streak_milestone": "al.streak_milestone", "diary_ask": "al.diary_ask"}
# Приложение знает только свои виды ленты: поправка и просьба синхронизировать — это «ночь».
FEED_KIND = {"night_fix": "night", "night_sync": "night"}
_PREFIXES = {"act_goal": "al.pfx.act", "act_behind": "al.pfx.act", "walk": "al.pfx.walk"}
_TELEGRAM = "[oura] "


def _night_text(der, night):
    try:
        s = der.execute("SELECT score FROM sleep_scores WHERE night=?", (night,)).fetchone()
        r = der.execute("SELECT score FROM readiness WHERE day=?", (night,)).fetchone()
    except sqlite3.Error:
        return t("al.night_plain")
    if not s or s[0] is None or not r or r[0] is None:
        return t("al.night_plain")
    return t("al.night_text", s=int(s[0]), r=int(r[0]))


def _title_text(der, item):
    """(заголовок, текст) уведомления приложения: текст — тело события без словаря вида."""
    kind = item["kind"]
    text = item["text"]
    if text.startswith(_TELEGRAM):
        text = text[len(_TELEGRAM):]
    if kind in _PREFIXES:
        prefix = t(_PREFIXES[kind])
        if text.startswith(prefix):
            text = text[len(prefix):]
    if kind == "night":
        text = _night_text(der, item["key"])
    elif kind == "night_fix":
        end = int(item["key"].rsplit("@", 1)[1])
        text = t("al.night_fix_text", hm=datetime.fromtimestamp(end, tz()).strftime("%H:%M"))
    elif kind == "night_sync":
        text = t("al.night_sync_text")
    return t(TITLES[kind]), text


def record(der, items, now_unix: int) -> None:
    """Пишет события в app_alerts; те же kind+key второй раз не добавляются."""
    rows = [(i["kind"], i["key"], *_title_text(der, i), int(now_unix), i["text"])
            for i in items if i["kind"] in APP_KINDS]
    ensure_ru_schema(der)
    with der:
        der.executemany("INSERT OR IGNORE INTO app_alerts (kind, key, title, text, created_unix, msg)"
                        " VALUES (?, ?, ?, ?, ?, ?)", rows)
        der.execute("DELETE FROM app_alerts WHERE created_unix < ?", (int(now_unix) - FEED_KEEP_S,))


def collect(der, raw, now_unix: int) -> None:
    """Собирает ленту: генераторы ru.notify (запись в app_alerts — внутри generate)."""
    from ru import notify     # notify импортирует alerts на уровне модуля — здесь наоборот
    notify.generate(der, raw, now_unix)


def fetch(der, raw, since: int, now_unix: int) -> dict:
    """Свежие события после id=since: за 6 ч, самые новые три, `last` — отметка для телефона."""
    collect(der, raw, now_unix)
    ensure_ru_schema(der)
    rows = der.execute("SELECT id, kind, title, text, created_unix FROM app_alerts"
                       " WHERE id > ? AND created_unix >= ? ORDER BY id DESC LIMIT ?",
                       (int(since), int(now_unix) - FEED_WINDOW_S, FEED_MAX)).fetchall()
    rows.reverse()
    newest = der.execute("SELECT MAX(id) FROM app_alerts").fetchone()[0] or int(since)
    return {"alerts": [{"id": i, "kind": FEED_KIND.get(k, k), "title": title, "text": text, "created": c}
                       for i, k, title, text, c in rows],
            "last": max(int(since), newest)}


def _raw_path() -> str:
    return os.environ.get("OURA_RAW_DB", "/srv/oura/oura.db")


def _fetch(since: int) -> dict:
    der_p, raw_p = derived_path(), _raw_path()
    der = sqlite3.connect(der_p, timeout=15) if os.path.exists(der_p) else sqlite3.connect(":memory:")
    raw = sqlite3.connect(f"file:{raw_p}?mode=ro", uri=True) if os.path.exists(raw_p) \
        else sqlite3.connect(":memory:")
    try:
        return fetch(der, raw, since, int(time.time()))
    finally:
        der.close()
        raw.close()


@router.get("/ingest/alerts")
async def get_alerts(request: Request, since: int = 0):
    check_token(request)
    return await run_in_threadpool(_fetch, since)
