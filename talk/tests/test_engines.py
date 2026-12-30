import os, unittest
import _path  # noqa: F401


class GainTest(unittest.TestCase):
    def pcm(self, a, g):
        import array, engines
        return list(array.array("h", engines.to_pcm16(a, g)))

    def test_gain_scales_amplitude(self):
        import torch
        a = torch.tensor([0.5, -0.5, 0.25])
        self.assertEqual(self.pcm(a, 1.0), [16383, -16383, 8191])
        self.assertEqual(self.pcm(a, 0.5), [8191, -8191, 4095])
        self.assertEqual(self.pcm(a, 1.6), [26213, -26213, 13106])

    def test_peak_limited_no_clipping(self):
        import torch, engines
        a = torch.tensor([0.6, -0.3])
        out = self.pcm(a, 5.0)
        self.assertEqual(out[0], int(engines.PEAK * 32767))
        self.assertAlmostEqual(out[1], -engines.PEAK * 32767 / 2, delta=1)

    def test_negative_and_silence(self):
        import torch
        self.assertEqual(self.pcm(torch.tensor([0.5]), -1.0), [0])
        self.assertEqual(self.pcm(torch.zeros(3), 2.0), [0, 0, 0])

    def test_default_louder_than_source(self):
        import engines
        self.assertGreater(engines.GAIN, 1.0)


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
