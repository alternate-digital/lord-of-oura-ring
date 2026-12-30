"""Диктовка комментария дневника.

POST /ingest/dictate — тело: PCM s16le, 16 кГц, моно, до 2 мин (MAX_BYTES);
→ {"text": распознанное}. Распознаёт тот же сервис GigaAM, что и «восьмёрка»
(OURA_STT_URL, ru.talk_relay.recognize). Ошибки: 401 токен, 413 длинно,
422 пусто/нечётно, 502 STT недоступен.
"""
from fastapi import APIRouter, HTTPException, Request
from fastapi.concurrency import run_in_threadpool

from ru.ingest_phone import check_token
from ru.talk_relay import SR, recognize, stt_url

MAX_BYTES = SR * 2 * 120

router = APIRouter()


@router.post("/ingest/dictate")
async def dictate(request: Request):
    check_token(request)
    pcm = bytearray()
    async for chunk in request.stream():
        pcm += chunk
        if len(pcm) > MAX_BYTES:
            raise HTTPException(413, "too long: 2 min max")
    if not pcm or len(pcm) % 2:
        raise HTTPException(422, "PCM s16le 16 kHz expected")
    try:
        text = await run_in_threadpool(recognize, stt_url(), bytes(pcm))
    except Exception:
        raise HTTPException(502, "stt unavailable")
    return {"text": text}
