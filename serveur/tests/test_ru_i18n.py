"""ru.i18n: часовой пояс из TZ, язык из OURA_LANG, каталоги EN/RU."""
import os
import re
import string
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)

from ru import i18n  # noqa: E402
from ruenv import EnvMixin  # noqa: E402


def fields(s):
    return sorted({f for _, f, _, _ in string.Formatter().parse(s) if f})


class CatalogTest(unittest.TestCase):
    def test_same_keys(self):
        self.assertEqual(sorted(i18n.EN), sorted(i18n.RU))

    def test_same_placeholders(self):
        for k in i18n.EN:
            self.assertEqual(fields(i18n.EN[k]), fields(i18n.RU[k]), k)

    def test_no_cyrillic_in_en(self):
        for k, v in i18n.EN.items():
            self.assertIsNone(re.search("[А-Яа-яЁё]", v), k)


class EnvTest(EnvMixin, unittest.TestCase):
    def test_tz_from_env(self):
        with self.env(TZ="Asia/Tokyo"):
            self.assertEqual(i18n.tz().key, "Asia/Tokyo")

    def test_tz_default_utc(self):
        with self.env(TZ=None):
            self.assertEqual(i18n.tz().key, "UTC")

    def test_tz_bad_is_utc(self):
        with self.env(TZ="Nowhere/City"):
            self.assertEqual(i18n.tz().key, "UTC")

    def test_lang(self):
        with self.env(OURA_LANG="de"):
            self.assertEqual(i18n.lang(), "en")
        with self.env(OURA_LANG=None):
            self.assertEqual(i18n.lang(), "en")
        with self.env(OURA_LANG="RU"):
            self.assertEqual(i18n.lang(), "ru")

    def test_t_formats_and_falls_back(self):
        with self.env(OURA_LANG="ru"):
            self.assertEqual(i18n.t("unit.min", n=5), "5 мин")
        with self.env(OURA_LANG="en"):
            self.assertEqual(i18n.t("unit.min", n=5), "5 min")
            self.assertEqual(i18n.t("no.such.key"), "no.such.key")

    def test_plural(self):
        with self.env(OURA_LANG="ru"):
            self.assertEqual([i18n.plural("nights", n) for n in (1, 2, 5, 11, 21)],
                             ["ночь", "ночи", "ночей", "ночей", "ночь"])
        with self.env(OURA_LANG="en"):
            self.assertEqual([i18n.plural("nights", n) for n in (1, 2)], ["night", "nights"])

    def test_page(self):
        with self.env(OURA_LANG="en", TZ="Asia/Tokyo"):
            self.assertEqual(i18n.page("@@lang@@|@@tz@@|@@ig.sleep@@|@@js:ig.sleep@@"),
                             'en|Asia/Tokyo|Sleep|"Sleep"')
        with self.env(OURA_LANG="ru", TZ=None):
            self.assertEqual(i18n.page("@@lang@@|@@tz@@|@@ig.sleep@@"), "ru|UTC|Сон")


if __name__ == "__main__":
    unittest.main()
