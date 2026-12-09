"""Нарезка речи на фразы по энергии окон 20 мс с адаптивным шумовым полом."""
import math
from array import array

WIN_MS = 20
UP_SLOW = 0.002   # вверх пол ползёт медленно (постоянная ~10 с): к гулу привыкает за ~3 с, речь почти не двигает
DOWN_FAST = 0.05  # вниз — быстро: провалы речи и тишина сразу возвращают пол


def rms(win: bytes) -> float:
    a = array("h")
    a.frombytes(win)
    return math.sqrt(sum(x * x for x in a) / len(a)) if a else 0.0


class Segmenter:
    def __init__(self, sr=16000, end_ms=700, min_ms=400, max_ms=20000, min_rms=300.0):
        self.win = sr * WIN_MS // 1000 * 2
        self.end_w = end_ms // WIN_MS
        self.min_b = min_ms // WIN_MS * self.win
        self.max_b = max_ms // WIN_MS * self.win
        self.min_rms = min_rms
        self.floor = min_rms / 3
        self.reset()

    def reset(self):
        """Сбросить недослушанное (шумовой пол — свойство комнаты, остаётся)."""
        self._buf = b""
        self._phrase = bytearray()
        self._voiced_end = 0
        self._silence = 0
        self._in = False

    def _emit(self, out):
        seg = bytes(self._phrase[:self._voiced_end])
        if len(seg) >= self.min_b:
            out.append(seg)
        self._phrase = bytearray()
        self._voiced_end = 0
        self._in = False

    def feed(self, pcm: bytes) -> list:
        out = []
        self._buf += pcm
        while len(self._buf) >= self.win:
            w, self._buf = self._buf[:self.win], self._buf[self.win:]
            r = rms(w)
            voiced = r > max(self.floor * 3, self.min_rms)
            self.floor += (DOWN_FAST if r < self.floor else UP_SLOW) * (r - self.floor)
            if voiced:
                self._in = True
                self._phrase += w
                self._voiced_end = len(self._phrase)
                self._silence = 0
            elif self._in:
                self._phrase += w
                self._silence += 1
                if self._silence >= self.end_w:
                    self._emit(out)
                    continue
            if self._in and len(self._phrase) >= self.max_b:
                self._emit(out)
        return out
