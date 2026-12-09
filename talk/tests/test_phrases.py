import unittest
import _path  # noqa: F401
import phrases


class PhraseQueueTest(unittest.TestCase):
    def test_merge_and_take_once(self):
        q = phrases.PhraseQueue()
        self.assertFalse(q.pending)
        q.add("а")
        q.add("б")
        self.assertTrue(q.pending)
        self.assertEqual(q.take(), "а … б")
        self.assertFalse(q.pending)
        self.assertIsNone(q.take())

    def test_control_chars_and_newlines_cleaned(self):
        q = phrases.PhraseQueue()
        q.add("при\x1b[2Jвет\nкак  \tдела\r\x00")
        self.assertEqual(q.take(), "при [2Jвет как дела")

    def test_blank_phrase_ignored(self):
        q = phrases.PhraseQueue()
        q.add(" \n\t ")
        self.assertFalse(q.pending)

    def test_limit_1000(self):
        q = phrases.PhraseQueue()
        q.add("слово " * 250)
        t = q.take()
        self.assertLessEqual(len(t), 1000)
        self.assertTrue(t.endswith("…"))


if __name__ == "__main__":
    unittest.main()
