"""Журнал разговора «восьмёрки» (задача 9 плана oura-live-talk): JSONL {t, who, text}.

who — "me" (распознанная фраза пользователя) или "bot" (ответ ассистента; любое другое старое имя читается как "bot"). Файл 600, записи старше KEEP_DAYS
удаляются при записи раз в сутки; read() тоже отбрасывает старые и битые строки.
Пишет демон oura-talkd (хост), читает страница /oura/talk (контейнер oura-web, тот же uid).
"""
import json, os, time

KEEP_DAYS = 30
WHO = ("me", "bot")
DAY = 86400.0


def _rows(path):
    try:
        f = open(path, encoding="utf-8")
    except OSError:
        return
    with f:
        for line in f:
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if not isinstance(r, dict):
                continue
            who = r.get("who")
            if isinstance(who, str) and who and who != "me":
                who = "bot"  # старые журналы писали имя ассистента
            if isinstance(r.get("t"), (int, float)) and who in WHO and isinstance(r.get("text"), str):
                yield {"t": float(r["t"]), "who": who, "text": r["text"]}


def read(path, now=None, days=KEEP_DAYS):
    """Записи за последние days суток по порядку записи; нет файла — []."""
    edge = (time.time() if now is None else now) - days * DAY
    return [r for r in _rows(path) if r["t"] >= edge]


class TalkLog:
    def __init__(self, path, now=time.time, days=KEEP_DAYS):
        self.path, self.now, self.days = path, now, days
        self.pruned = None

    def _open(self, flags):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        fd = os.open(self.path, flags, 0o600)
        os.fchmod(fd, 0o600)
        return os.fdopen(fd, "w", encoding="utf-8")

    def add(self, who, text):
        if who not in WHO:
            raise ValueError(who)
        t = self.now()
        try:
            if self.pruned is None or t - self.pruned >= DAY:
                self.prune()
            with self._open(os.O_WRONLY | os.O_CREAT | os.O_APPEND) as f:
                f.write(json.dumps({"t": t, "who": who, "text": text}, ensure_ascii=False) + "\n")
        except OSError as e:
            print(f"oura-talkd: журнал не записан: {e.__class__.__name__}", flush=True)

    def prune(self):
        """Переписать файл без записей старше days суток (через временный файл)."""
        t = self.now()
        self.pruned = t
        if not os.path.exists(self.path):
            return
        keep = read(self.path, now=t, days=self.days)
        tmp = self.path + ".tmp"
        with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
            os.fchmod(f.fileno(), 0o600)
            for r in keep:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        os.replace(tmp, self.path)
