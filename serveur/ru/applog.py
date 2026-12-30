"""Журнал приложения кольца: `POST /ingest/applog` и событие `applog` для ассистента.

Телефон по кнопке «Отправить журнал» шлёт текст (шапка + строки журнала) с токеном
X-Oura-Token. Сервер кладёт файл `ГГГГММДД-ЧЧММСС.log` по МСК в `OURA_APPLOG_DIR`
(по умолчанию /data/applog), держит 30 последних; `ru.notify` отдаёт событие
`[oura] журнал приложения ИМЯ` за файлы моложе 2 суток. Прочитать журнал:
`bin/oura ru.applog list` и `bin/oura ru.applog cat ИМЯ`.
"""
import argparse
import os
import re
import sys
import time
from datetime import datetime

from fastapi import APIRouter, HTTPException, Request
from fastapi.concurrency import run_in_threadpool

from ru.i18n import tz
from ru.ingest_phone import check_token

router = APIRouter()

MAX_BYTES = 1048576           # 1 МиБ, как лимит файла журнала на телефоне
KEEP = 30                     # сколько файлов храним
RECENT_DAYS = 2               # событие — только за свежие файлы
DEFAULT_DIR = "/data/applog"
_NAME = re.compile(r"[0-9-]+")


class TooLarge(ValueError):
    pass


def applog_dir() -> str:
    return os.environ.get("OURA_APPLOG_DIR") or DEFAULT_DIR


def _stamp(now: float) -> str:
    return datetime.fromtimestamp(now, tz()).strftime("%Y%m%d-%H%M%S")


def _names(dirpath: str) -> list:
    """Имена файлов без .log, по возрастанию (в имени дата-время МСК, суффикс -2 идёт следом)."""
    try:
        found = [n[:-4] for n in os.listdir(dirpath) if n.endswith(".log")]
    except OSError:
        return []
    return sorted(found)


def _trim(dirpath: str) -> None:
    names = _names(dirpath)
    if len(names) <= KEEP:
        return
    for name in names[:-KEEP]:
        try:
            os.unlink(os.path.join(dirpath, name + ".log"))
        except OSError:
            pass


def save(dirpath: str, data: bytes, now: float) -> dict:
    if not data:
        raise ValueError("empty log")
    if len(data) > MAX_BYTES:
        raise TooLarge("log larger than 1 MiB")
    os.makedirs(dirpath, exist_ok=True)
    base = _stamp(now)
    name, n = base, 2
    while os.path.exists(os.path.join(dirpath, name + ".log")):
        name = f"{base}-{n}"
        n += 1
    with open(os.path.join(dirpath, name + ".log"), "wb") as f:
        f.write(data)
    _trim(dirpath)
    return {"name": name, "bytes": len(data)}


def recent(dirpath: str, now: float, days: int = RECENT_DAYS) -> list:
    """Имена файлов моложе `days` суток (по времени записи), от старых к новым."""
    out = []
    for name in _names(dirpath):
        try:
            written = os.path.getmtime(os.path.join(dirpath, name + ".log"))
        except OSError:
            continue
        if written >= now - days * 24 * 3600:
            out.append(name)
    return out


def read(dirpath: str, name: str) -> bytes:
    if not _NAME.fullmatch(name):
        raise ValueError(f"bad log name: {name!r}")
    with open(os.path.join(dirpath, name + ".log"), "rb") as f:
        return f.read()


@router.post("/ingest/applog")
async def ingest_applog(request: Request):
    check_token(request)
    try:
        if int(request.headers.get("content-length") or 0) > MAX_BYTES:
            raise HTTPException(413, "log larger than 1 MiB")
    except ValueError:
        raise HTTPException(400, "bad Content-Length")
    buf = bytearray()
    async for chunk in request.stream():       # не держим в памяти больше лимита + кусок
        buf += chunk
        if len(buf) > MAX_BYTES:
            raise HTTPException(413, "log larger than 1 MiB")
    data = bytes(buf)
    try:
        return await run_in_threadpool(save, applog_dir(), data, time.time())
    except TooLarge as e:
        raise HTTPException(413, str(e))
    except ValueError as e:
        raise HTTPException(422, str(e))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="ru.applog")
    ap.add_argument("--dir", default=None)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    p = sub.add_parser("cat")
    p.add_argument("name")
    a = ap.parse_args(argv)
    dirpath = a.dir or applog_dir()
    if a.cmd == "list":
        for name in _names(dirpath):
            try:
                size = os.path.getsize(os.path.join(dirpath, name + ".log"))
            except OSError:
                continue
            print(f"{name}\t{size}")
        return 0
    try:
        data = read(dirpath, a.name)
    except (ValueError, OSError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    sys.stdout.write(data.decode("utf-8", "replace"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
