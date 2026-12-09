"""Очередь распознанных фраз: пока окно сессии занято, фразы копятся и уходят одним сообщением."""
LIMIT = 1000
SEP = " … "


def clean(text: str) -> str:
    return " ".join("".join(c if c.isprintable() else " " for c in text).split())


class PhraseQueue:
    def __init__(self, limit: int = LIMIT):
        self.limit = limit
        self._items = []

    def add(self, text: str):
        t = clean(text)
        if t:
            self._items.append(t)

    @property
    def pending(self) -> bool:
        return bool(self._items)

    def take(self):
        if not self._items:
            return None
        s = SEP.join(self._items)
        self._items = []
        if len(s) > self.limit:
            s = s[:self.limit - 1].rstrip() + "…"
        return s
