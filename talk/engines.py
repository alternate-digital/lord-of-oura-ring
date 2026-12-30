"""Голос Silero v5 (xenia) в памяти демона: модель грузится один раз."""
import os, sys

MODEL = os.path.expanduser(os.environ.get("OURA_TTS_MODEL", "~/.local/share/tts/v5_ru.pt"))
EXTRA = os.path.expanduser("~/.local/share/tts/sp")  # scipy для пакета Silero, как у say-ru
# Громкость голоса: множитель амплитуды. Silero даёт пик ~0.55–0.6, поэтому 1.6 ≈ +4 дБ
# к исходному звуку; пик после множителя не выше PEAK — без клиппинга.
# 12.12: 0.5 оказалось тихо («плохо слышно, можно громче»), сделали 1.6.
GAIN = float(os.environ.get("OURA_TALK_GAIN", "1.6"))
PEAK = 0.97


def to_pcm16(a, gain: float = GAIN) -> bytes:
    """Тензор float → PCM16 с множителем громкости; пик ограничен PEAK."""
    g = max(gain, 0.0)
    peak = float(a.abs().max()) if a.numel() else 0.0
    if peak * g > PEAK:
        g = PEAK / peak
    return (a * g).clamp(-1, 1).mul(32767).short().numpy().tobytes()


class Tts:
    rate = 24000
    speaker = "xenia"

    def __init__(self, threads: int = 2):
        if os.path.isdir(EXTRA) and EXTRA not in sys.path:
            sys.path.insert(0, EXTRA)
        import torch
        torch.set_num_threads(threads)
        self._torch = torch
        m = torch.package.PackageImporter(MODEL).load_pickle("tts_models", "model")
        m.to(torch.device("cpu"))
        self._m = m
        self.synth("Готово.")  # прогрев: первый синтез в 5–10 раз медленнее следующих

    def synth(self, sentence: str) -> bytes:
        """PCM16 моно 24 кГц для одного предложения."""
        with self._torch.inference_mode():
            a = self._m.apply_tts(text=sentence, speaker=self.speaker, sample_rate=self.rate)
        return to_pcm16(a)
