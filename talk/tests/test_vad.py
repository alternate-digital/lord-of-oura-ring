import math, struct, unittest
import _path  # noqa: F401
import vad

SR = 16000


def tone(sec, amp=8000.0, hz=200.0):
    n = int(SR * sec)
    return struct.pack("<%dh" % n, *(int(amp * math.sin(2 * math.pi * hz * i / SR)) for i in range(n)))


def silence(sec):
    return b"\x00\x00" * int(SR * sec)


def feed_chunks(seg, pcm, chunk=640 * 3 + 7):
    out = []
    for i in range(0, len(pcm), chunk):
        out += seg.feed(pcm[i:i + chunk])
    return out


def sec(b):
    return len(b) / 2 / SR


class SegmenterTest(unittest.TestCase):
    def test_one_second_tone_then_silence_is_one_phrase(self):
        out = feed_chunks(vad.Segmenter(), silence(0.3) + tone(1.0) + silence(0.8))
        self.assertEqual(len(out), 1)
        self.assertAlmostEqual(sec(out[0]), 1.0, delta=0.05)

    def test_no_phrase_until_700ms_silence(self):
        seg = vad.Segmenter()
        self.assertEqual(feed_chunks(seg, tone(1.0) + silence(0.6)), [])
        self.assertEqual(len(feed_chunks(seg, silence(0.2))), 1)

    def test_short_pause_keeps_one_phrase(self):
        out = feed_chunks(vad.Segmenter(), tone(0.6) + silence(0.3) + tone(0.6) + silence(0.8))
        self.assertEqual(len(out), 1)
        self.assertAlmostEqual(sec(out[0]), 1.5, delta=0.05)

    def test_click_is_dropped(self):
        self.assertEqual(feed_chunks(vad.Segmenter(), tone(0.2) + silence(1.0)), [])

    def test_long_speech_split_at_20s(self):
        # речь без пауз длиннее 700 мс: слоги 0,5 с с провалами 0,1 с, всего 25,2 с
        speech = (tone(0.5) + silence(0.1)) * 42
        out = feed_chunks(vad.Segmenter(), speech + silence(0.8), chunk=64000)
        self.assertEqual([round(sec(p)) for p in out], [20, 5])

    def test_long_speech_with_shallow_dips_not_eaten(self):
        # 10 с речи, провалы между слогами не до тишины, а до 15 % громкости
        speech = (tone(0.25) + tone(0.08, amp=1200.0)) * 30
        out = feed_chunks(vad.Segmenter(), silence(0.5) + speech + silence(0.8))
        self.assertEqual(len(out), 1)
        self.assertAlmostEqual(sec(out[0]), 9.9, delta=0.1)

    def test_noise_floor_adapts_to_hum(self):
        seg = vad.Segmenter()
        hum = lambda s: tone(s, amp=1200.0, hz=50.0)
        feed_chunks(seg, hum(6.0))  # привыкание; что вышло за это время — неважно
        self.assertEqual(feed_chunks(seg, hum(5.0)), [], "гул после привыкания — не речь")
        out = feed_chunks(seg, tone(1.0, amp=9000.0) + hum(1.0))
        self.assertEqual(len(out), 1)
        self.assertAlmostEqual(sec(out[0]), 1.0, delta=0.06)

    def test_reset_drops_partial_phrase(self):
        seg = vad.Segmenter()
        feed_chunks(seg, tone(1.0))
        seg.reset()
        self.assertEqual(feed_chunks(seg, silence(1.0)), [])


if __name__ == "__main__":
    unittest.main()
