"""Голосовые комментарии ассистента для приложения кольца (spec 2026-12-08-oura-voice-comments-design).

Хранение: строки voice_comments в derived.db, MP3 — в каталоге voice/ рядом с базой.
Один комментарий на (kind, day); повтор заменяет; старше 30 дней удаляется при публикации.
CLI (хост: bin/oura-voice): python -m ru.voice add KIND DAY DURATION_S < mp3 → id;
                            python -m ru.voice rm ID.
KIND: night|steps|week|food.
GET /ingest/voice/{id} — MP3 по X-Oura-Token.
"""
import math
import os
import secrets
import sqlite3
import sys
from datetime import date, datetime

from fastapi import APIRouter, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse

from ru.ingest_phone import check_token, derived_path

KINDS = ("night", "steps", "week", "food")
MAX_BYTES = 10 * 1024 * 1024
MIN_S, MAX_S = 1, 600
KEEP_S = 30 * 86400
WEEK_S = 7 * 86400

router = APIRouter()


def today_msk(now: int) -> str:
    from ru.i18n import tz
    return datetime.fromtimestamp(now, tz()).date().isoformat()


def voice_dir(der_path: str) -> str:
    return os.path.join(os.path.dirname(os.path.abspath(der_path)), "voice")


def _ensure(con) -> None:
    con.execute("""CREATE TABLE IF NOT EXISTS voice_comments (
        id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, day TEXT NOT NULL,
        created INTEGER NOT NULL, duration_s REAL NOT NULL, file TEXT NOT NULL)""")


def _check(kind, day, duration_s, data) -> None:
    if kind not in KINDS:
        raise ValueError(f"kind: {kind!r}, expected {'|'.join(KINDS)}")
    try:
        if len(day) != 10 or date.fromisoformat(day).isoformat() != day:
            raise ValueError
    except (TypeError, ValueError):
        raise ValueError(f"day: {day!r}, expected YYYY-MM-DD") from None
    if not isinstance(duration_s, (int, float)) or not math.isfinite(duration_s) \
            or not MIN_S <= duration_s <= MAX_S:
        raise ValueError(f"duration {duration_s!r}: expected {MIN_S}–{MAX_S} s")
    if not data:
        raise ValueError("empty file")
    if len(data) > MAX_BYTES:
        raise ValueError("file larger than 10 MB")
    is_frame = len(data) >= 2 and data[0] == 0xFF and (data[1] & 0xE0) == 0xE0
    if not (data[:3] == b"ID3" or is_frame):
        raise ValueError("not an MP3")


def _unlink(vdir, name) -> None:
    try:
        os.remove(os.path.join(vdir, os.path.basename(name)))
    except OSError:
        pass


def add(con, vdir: str, kind: str, day: str, duration_s: float, data: bytes, now: int) -> int:
    """Публикует MP3; возвращает id. ValueError — плохой вход (ничего не записано)."""
    _check(kind, day, duration_s, data)
    _ensure(con)
    os.makedirs(vdir, exist_ok=True)
    name = f"{kind}-{day}-{secrets.token_hex(6)}.mp3"
    tmp = os.path.join(vdir, "." + name + ".part")
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, os.path.join(vdir, name))
    try:
        with con:
            old = con.execute("SELECT file FROM voice_comments WHERE (kind=? AND day=?) OR created<?",
                              (kind, day, now - KEEP_S)).fetchall()
            con.execute("DELETE FROM voice_comments WHERE (kind=? AND day=?) OR created<?",
                        (kind, day, now - KEEP_S))
            vid = con.execute("INSERT INTO voice_comments(kind, day, created, duration_s, file) VALUES (?,?,?,?,?)",
                              (kind, day, int(now), float(duration_s), name)).lastrowid
    except Exception:
        _unlink(vdir, name)
        raise
    for (f,) in old:
        _unlink(vdir, f)
    return vid


def remove(con, vdir: str, vid: int) -> bool:
    try:
        row = con.execute("SELECT file FROM voice_comments WHERE id=?", (vid,)).fetchone()
    except sqlite3.Error:
        return False
    if not row:
        return False
    with con:
        con.execute("DELETE FROM voice_comments WHERE id=?", (vid,))
    _unlink(vdir, row[0])
    return True


def path_of(con, vdir: str, vid: int):
    """Путь к MP3 или None (нет строки или файла)."""
    try:
        row = con.execute("SELECT file FROM voice_comments WHERE id=?", (vid,)).fetchone()
    except sqlite3.Error:
        return None
    if not row:
        return None
    p = os.path.join(vdir, os.path.basename(row[0]))
    return p if os.path.isfile(p) else None


def listing(con, day: str, now: int) -> list:
    """Комментарии дня day + последний week не старше 7 дней; новые сверху."""
    try:
        rows = con.execute(
            "SELECT id, kind, day, created, duration_s FROM voice_comments WHERE day=? "
            "UNION SELECT * FROM (SELECT id, kind, day, created, duration_s FROM voice_comments "
            "  WHERE kind='week' AND created>=? ORDER BY created DESC, id DESC LIMIT 1) "
            "ORDER BY created DESC, id DESC", (day, now - WEEK_S)).fetchall()
    except sqlite3.Error:
        return []
    out = []
    for vid, kind, d, created, dur in rows:
        out.append({"id": vid, "kind": kind, "day": d, "created": created,
                    "duration_s": int(dur) if float(dur).is_integer() else dur})
    return out


@router.get("/ingest/voice/{vid}")
async def get_voice(vid: int, request: Request):
    check_token(request)
    der = derived_path()

    def find():
        if not os.path.exists(der):
            return None
        con = sqlite3.connect(der, timeout=15)
        try:
            return path_of(con, voice_dir(der), vid)
        finally:
            con.close()

    p = await run_in_threadpool(find)
    if p is None:
        raise HTTPException(404, "no voice note")
    return FileResponse(p, media_type="audio/mpeg")


def main(argv) -> int:
    import time
    der = derived_path()
    try:
        if len(argv) == 4 and argv[0] == "add":
            data = sys.stdin.buffer.read(MAX_BYTES + 1)
            try:
                dur = float(argv[3])
            except ValueError:
                raise ValueError(f"duration {argv[3]!r}") from None
            con = sqlite3.connect(der, timeout=15)
            try:
                print(add(con, voice_dir(der), argv[1], argv[2], dur, data, int(time.time())))
            finally:
                con.close()
            return 0
        if len(argv) == 2 and argv[0] == "rm":
            vid = int(argv[1])
            con = sqlite3.connect(der, timeout=15)
            try:
                return 0 if remove(con, voice_dir(der), vid) else 1
            finally:
                con.close()
    except ValueError as e:
        print(f"ru.voice: {e}", file=sys.stderr)
        return 2
    print("usage: python -m ru.voice add KIND DAY DURATION_S < mp3 | rm ID", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
