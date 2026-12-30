"""«Восьмёрка»: WS /ingest/talk — телефон ↔ нарезка фраз + сервис stt aimeet ↔ хостовый демон oura-talkd.

Спецификация: docs/superpowers/specs/2026-12-08-oura-live-talk-design.md, задача 6 плана.
Вверх: binary — PCM 16 кГц моно → talk/vad.Segmenter → POST $OURA_STT_URL/recognize →
непустой текст → демону J {"phrase"}; text — только {"stop":true} / {"close":true}.
Вниз: кадры демона один к одному (J → text, A → binary).
Пока демон в состоянии speaking и 300 мс после — звук отбрасывается (эхо динамика).
Звук и текст фраз не сохраняются и в журнал не пишутся.
"""
import asyncio
import hmac
import json
import os
import sys
import time
from pathlib import Path

import anyio
import httpx
from fastapi import APIRouter, WebSocket, WebSocketDisconnect

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "talk"))  # контейнер: /app/talk
import frames  # noqa: E402
import vad  # noqa: E402

from ru.ingest_phone import _tokens  # noqa: E402

SR = 16000
GUARD = 0.3
END_MS = int(os.environ.get("OURA_TALK_END_MS", "2500"))  # тишина, после которой фраза кончилась
STT_TIMEOUT = 40.0
WARM = b"\x00\x00" * (SR // 2)  # 0,5 с тишины: поднять модель stt из swap
CONTROL = ("stop", "close")
GONE = (ConnectionError, WebSocketDisconnect, RuntimeError, ValueError, OSError)  # обрыв одной из сторон

router = APIRouter()
_bg: set = set()  # прогревы stt: держим ссылки, пока идут


def sock_path() -> str:
    return os.environ.get("OURA_TALK_SOCK", "/data/talk/talkd.sock")


def stt_url() -> str:
    return os.environ.get("OURA_STT_URL", "http://stt:8000").rstrip("/")


def recognize(url: str, pcm: bytes) -> str:
    r = httpx.post(f"{url}/recognize", content=pcm, timeout=STT_TIMEOUT,
                   headers={"X-Rate": str(SR), "Content-Type": "application/octet-stream"})
    r.raise_for_status()
    return str(r.json().get("text") or "").strip()


def _token_ok(got: str) -> bool:
    return any(hmac.compare_digest(t, got) for t in _tokens())


class Relay:
    def __init__(self, ws: WebSocket, w: asyncio.StreamWriter, url: str, clock=time.monotonic):
        self.ws, self.w, self.url, self.clock = ws, w, url, clock
        self.seg = vad.Segmenter(sr=SR, end_ms=END_MS)
        self.speaking = False
        self.quiet_until = 0.0
        self.phrases: asyncio.Queue = asyncio.Queue()

    def muted(self) -> bool:
        return self.speaking or self.clock() < self.quiet_until

    async def to_daemon(self, obj) -> None:
        self.w.write(frames.pack("J", json.dumps(obj, ensure_ascii=False).encode()))
        await self.w.drain()

    async def up(self) -> None:
        """Телефон → демон. Кончается, когда телефон ушёл."""
        while True:
            m = await self.ws.receive()
            if m["type"] == "websocket.disconnect":
                return
            if m.get("bytes") is not None:
                if self.muted():
                    continue
                for p in self.seg.feed(m["bytes"]):
                    self.phrases.put_nowait(p)
            elif m.get("text") is not None:
                try:
                    obj = json.loads(m["text"])
                except ValueError:
                    continue
                if isinstance(obj, dict):
                    ctl = {k: v for k, v in obj.items() if k in CONTROL and v is True}
                    if ctl:
                        await self.to_daemon(ctl)

    async def stt(self) -> None:
        """Фразы по одной → stt → демон; stt недоступен — предупредить телефон, фраза теряется."""
        while True:
            pcm = await self.phrases.get()
            try:
                text = await asyncio.to_thread(recognize, self.url, pcm)
            except (httpx.HTTPError, ValueError):
                await self.ws.send_text(json.dumps({"state": "listening", "warn": "stt"}))
                continue
            if text:
                await self.to_daemon({"phrase": text})

    async def down(self, r: asyncio.StreamReader) -> None:
        """Демон → телефон. Кончается, когда демон закрыл сокет."""
        while True:
            f = await frames.read(r)
            if f is None:
                return
            kind, data = f
            if kind == "A":
                await self.ws.send_bytes(data)
            elif kind == "J":
                self._track(data)
                await self.ws.send_text(data.decode())

    def _track(self, data: bytes) -> None:
        try:
            st = json.loads(data).get("state")
        except (ValueError, AttributeError):
            return
        if st is None:
            return
        if st == "speaking":
            self.speaking = True
            self.seg.reset()
        elif self.speaking:
            self.speaking = False
            self.quiet_until = self.clock() + GUARD


def _warm(url: str) -> None:
    try:
        recognize(url, WARM)
    except Exception:
        pass


@router.websocket("/ingest/talk")
async def talk(ws: WebSocket):
    if not _token_ok(ws.headers.get("x-oura-token", "")):
        await ws.close(code=4401)
        return
    await ws.accept()
    try:
        r, w = await asyncio.open_unix_connection(sock_path())
    except OSError:
        await ws.send_text(json.dumps({"state": "closed", "reason": "offline"}))
        await ws.close()
        return
    url = stt_url()
    relay = Relay(ws, w, url)
    warm = asyncio.create_task(asyncio.to_thread(_warm, url))
    _bg.add(warm)
    warm.add_done_callback(_bg.discard)
    try:
        await relay.to_daemon({"hello": "phone"})
        async with anyio.create_task_group() as tg:
            async def side(run):
                """Конец любой стороны (или её обрыв) снимает весь разговор."""
                try:
                    await run()
                except GONE:
                    pass
                finally:
                    tg.cancel_scope.cancel()
            tg.start_soon(side, relay.up)
            tg.start_soon(side, lambda: relay.down(r))
            tg.start_soon(side, relay.stt)
    except GONE:
        pass
    finally:
        w.close()
        try:
            await ws.close()
        except Exception:  # телефон уже ушёл
            pass
