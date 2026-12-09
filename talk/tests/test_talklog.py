"""Журнал разговора «восьмёрки»: data/talk/log.jsonl, 30 дней (задача 9)."""
import json, os, stat, tempfile, unittest
import _path  # noqa: F401
import talklog

DAY = 86400.0


class Now:
    def __init__(self, t=1_800_000_000.0):
        self.t = t

    def __call__(self):
        return self.t


class TalkLogTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.dir.name, "talk", "log.jsonl")
        self.now = Now()
        self.log = talklog.TalkLog(self.path, now=self.now)

    def tearDown(self):
        self.dir.cleanup()

    def test_add_and_read_in_order(self):
        self.log.add("me", "привет")
        self.now.t += 5
        self.log.add("bot", "Привет. Слушаю.")
        self.assertEqual(talklog.read(self.path, now=self.now()), [
            {"t": 1_800_000_000.0, "who": "me", "text": "привет"},
            {"t": 1_800_000_005.0, "who": "bot", "text": "Привет. Слушаю."}])

    def test_legacy_named_rows_read_as_bot(self):
        os.makedirs(os.path.dirname(self.path))
        with open(self.path, "w", encoding="utf-8") as f:
            f.write(json.dumps({"t": 1_800_000_000.0, "who": "assistant", "text": "старое"}) + "\n")
        self.assertEqual(talklog.read(self.path, now=self.now()),
                         [{"t": 1_800_000_000.0, "who": "bot", "text": "старое"}])

    def test_add_rejects_unknown_who(self):
        with self.assertRaises(ValueError):
            self.log.add("assistant", "x")

    def test_file_private(self):
        self.log.add("me", "привет")
        self.assertEqual(stat.S_IMODE(os.stat(self.path).st_mode), 0o600)

    def test_read_skips_older_than_30_days_and_garbage(self):
        self.log.add("me", "старое")
        self.now.t += 30 * DAY + 1
        with open(self.path, "a", encoding="utf-8") as f:
            f.write("не json\n")
            f.write(json.dumps({"t": "x", "who": "me", "text": 1}) + "\n")
        self.log.add("bot", "новое")
        self.assertEqual([r["text"] for r in talklog.read(self.path, now=self.now())], ["новое"])

    def test_read_missing_file_empty(self):
        self.assertEqual(talklog.read(os.path.join(self.dir.name, "нет.jsonl"), now=self.now()), [])

    def test_prune_drops_older_than_30_days(self):
        self.log.add("me", "старое")
        self.now.t += 29 * DAY
        self.log.add("me", "среднее")
        self.now.t += 2 * DAY
        self.log.prune()
        with open(self.path, encoding="utf-8") as f:
            texts = [json.loads(x)["text"] for x in f]
        self.assertEqual(texts, ["среднее"])
        self.assertEqual(stat.S_IMODE(os.stat(self.path).st_mode), 0o600)

    def test_add_prunes_once_a_day(self):
        self.log.add("me", "старое")
        self.now.t += 31 * DAY
        self.log.add("me", "новое")  # прошли сутки с прошлой чистки — чистит
        with open(self.path, encoding="utf-8") as f:
            self.assertEqual([json.loads(x)["text"] for x in f], ["новое"])

    def test_bad_who_rejected(self):
        with self.assertRaises(ValueError):
            self.log.add("кто-то", "текст")

    def test_write_error_does_not_raise(self):
        bad = talklog.TalkLog(os.path.join(self.path, "под-файлом", "log.jsonl"), now=self.now)
        self.log.add("me", "есть файл")
        bad.add("me", "не запишется")  # журнал не должен ронять разговор


if __name__ == "__main__":
    unittest.main()
