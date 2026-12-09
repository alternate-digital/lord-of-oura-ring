"""Текст ответа для озвучки: проверка и разбивка на предложения."""
import re

MAX = 300
_SPLIT = re.compile(r"(?<=[.!?…])\s+|\n+")


def _chunks(s: str) -> list[str]:
    out, cur = [], ""
    for w in s.split():
        while len(w) > MAX:  # слово без пробелов длиннее куска — режем как есть
            if cur:
                out.append(cur); cur = ""
            out.append(w[:MAX]); w = w[MAX:]
        if cur and len(cur) + 1 + len(w) > MAX:
            out.append(cur); cur = ""
        cur = f"{cur} {w}" if cur else w
    if cur:
        out.append(cur)
    return out


def sentences(t: str) -> list[str]:
    """Предложения по .!?… и переводам строк; куски не длиннее MAX, режутся по пробелам."""
    out = []
    for s in _SPLIT.split(t):
        s = s.strip()
        if any(c.isalnum() for c in s):
            out.extend(_chunks(s))
    return out


def check_speakable(t: str) -> str | None:
    """Причина отказа (как у say-ru) или None, если текст можно озвучить."""
    if not t.strip():
        return "пустой текст"
    if re.search(r"[0-9A-Za-z]", t):
        return "цифры или латиница — напишите словами по-русски"
    return None
