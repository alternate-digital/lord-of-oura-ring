import unittest
import _path  # noqa: F401
import text


class SentencesTest(unittest.TestCase):
    def test_split_on_punctuation(self):
        self.assertEqual(text.sentences("Привет. Как ты? Всё хорошо!"),
                         ["Привет.", "Как ты?", "Всё хорошо!"])

    def test_split_on_newlines_and_ellipsis(self):
        self.assertEqual(text.sentences("Ну… ладно\n\nпотом"), ["Ну…", "ладно", "потом"])

    def test_long_chunks_on_spaces(self):
        t = " ".join(["слово"] * 117)  # 701 знак, без точек
        parts = text.sentences(t)
        self.assertGreater(len(parts), 2)
        self.assertTrue(all(len(p) <= 300 for p in parts))
        self.assertEqual(" ".join(parts), t)

    def test_empty_and_blank_dropped(self):
        self.assertEqual(text.sentences("  \n . \n"), [])


class SpeakableTest(unittest.TestCase):
    def test_digits_refused(self):
        self.assertIsNotNone(text.check_speakable("пульс 60"))

    def test_latin_refused(self):
        self.assertIsNotNone(text.check_speakable("HRV низкий"))

    def test_cyrillic_ok(self):
        self.assertIsNone(text.check_speakable("Пульс шестьдесят, всё хорошо."))

    def test_empty_refused(self):
        self.assertIsNotNone(text.check_speakable("   "))


if __name__ == "__main__":
    unittest.main()
