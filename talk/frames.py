"""Кадры сокета talkd: 1 байт вида (A — аудио, J — JSON), 4 байта длины big-endian, данные."""
import asyncio

MAX = 1 << 20


def pack(kind: str, payload: bytes) -> bytes:
    if len(kind) != 1:
        raise ValueError("kind")
    if len(payload) > MAX:
        raise ValueError("frame too large")
    return kind.encode("ascii") + len(payload).to_bytes(4, "big") + payload


async def read(reader: asyncio.StreamReader):
    """(вид, данные) или None при конце потока; кадр больше 1 МБ — ValueError."""
    try:
        hdr = await reader.readexactly(5)
        n = int.from_bytes(hdr[1:], "big")
        if n > MAX:
            raise ValueError("frame too large")
        data = await reader.readexactly(n)
    except asyncio.IncompleteReadError:
        return None
    return chr(hdr[0]), data
