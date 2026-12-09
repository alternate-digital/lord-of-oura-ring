"""Голос Silero v5 (xenia) в памяти демона: модель грузится один раз."""
import os, sys

MODEL = os.path.expanduser(os.environ.get("OURA_TTS_MODEL", "~/.local/share/tts/v5_ru.pt"))
EXTRA = os.path.expanduser("~/.local/share/tts/sp")  # scipy для пакета Silero, как у say-ru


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
        return (a.clamp(-1, 1) * 32767).short().numpy().tobytes()
