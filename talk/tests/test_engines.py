import os, unittest
import _path  # noqa: F401


@unittest.skipUnless(os.environ.get("OURA_SLOW"), "OURA_SLOW=1 — грузит модель Silero")
class TtsTest(unittest.TestCase):
    def test_synth_pcm16_24k(self):
        import engines
        tts = engines.Tts()
        self.assertEqual(tts.rate, 24000)
        pcm = tts.synth("Привет, это проверка.")
        self.assertEqual(len(pcm) % 2, 0)
        self.assertGreater(len(pcm), 24000 * 2 * 0.5)  # больше полсекунды звука


if __name__ == "__main__":
    unittest.main()
