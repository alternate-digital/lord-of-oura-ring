"""Треки восстановления (йога-нидра) для вкладки «Восстановление» приложения кольца
(spec 2026-12-08-oura-recovery-tab-design).

Каталог recovery/ рядом с derived.db (data/recovery/ на томе): MP3 + манифест tracks.json —
список {id, title, subtitle, file, duration_s, size, sha256}. Треки кладутся вручную.
listing — только треки с существующим файлом нужного размера, без поля file; битый манифест → [].
GET /ingest/recovery/{id} — MP3 по X-Oura-Token.
"""
import json
import os
import re

from fastapi import APIRouter, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse

from ru.ingest_phone import check_token, derived_path

ID_RE = re.compile(r"^[a-z0-9-]{1,32}$")
FILE_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}\.mp3$")
SHA_RE = re.compile(r"^[0-9a-f]{64}$")
PUBLIC = ("id", "title", "subtitle", "duration_s", "size", "sha256")

router = APIRouter()


def recovery_dir(der_path: str) -> str:
    return os.path.join(os.path.dirname(os.path.abspath(der_path)), "recovery")


def _valid(rdir: str, t) -> bool:
    if not isinstance(t, dict):
        return False
    f = t.get("file")
    if not (isinstance(t.get("id"), str) and ID_RE.match(t["id"])
            and isinstance(f, str) and FILE_RE.match(f) and not f.startswith(".")
            and isinstance(t.get("title"), str) and isinstance(t.get("subtitle", ""), str)
            and isinstance(t.get("duration_s"), (int, float)) and not isinstance(t.get("duration_s"), bool)
            and isinstance(t.get("size"), int) and not isinstance(t.get("size"), bool) and t["size"] > 0
            and isinstance(t.get("sha256"), str) and SHA_RE.match(t["sha256"])):
        return False
    p = os.path.join(rdir, f)
    return os.path.isfile(p) and os.path.getsize(p) == t["size"]


def load(rdir: str) -> list:
    """Годные треки манифеста (с полем file) в порядке манифеста."""
    try:
        with open(os.path.join(rdir, "tracks.json"), encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return []
    if not isinstance(data, list):
        return []
    out, seen = [], set()
    for t in data:
        if _valid(rdir, t) and t["id"] not in seen:
            seen.add(t["id"])
            out.append(t)
    return out


def listing(rdir: str) -> list:
    return [{k: (t.get(k, "") if k == "subtitle" else t[k]) for k in PUBLIC} for t in load(rdir)]


def path_of(rdir: str, tid: str):
    if not isinstance(tid, str) or not ID_RE.match(tid):
        return None
    for t in load(rdir):
        if t["id"] == tid:
            return os.path.join(rdir, t["file"])
    return None


@router.get("/ingest/recovery/{tid}")
async def get_track(tid: str, request: Request):
    check_token(request)
    p = await run_in_threadpool(path_of, recovery_dir(derived_path()), tid)
    if p is None:
        raise HTTPException(404, "no track")
    return FileResponse(p, media_type="audio/mpeg")
