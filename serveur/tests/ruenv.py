"""Окружение прежних тестов: московское время и русские тексты (`from ruenv import setUpModule`)."""
import os


_SAVED = {}


def setUpModule():
    for k, v in (("TZ", "Europe/Moscow"), ("OURA_LANG", "ru")):
        _SAVED.setdefault(k, os.environ.get(k))
        os.environ[k] = v


def tearDownModule():
    for k, v in _SAVED.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v


class EnvMixin:
    """Временное окружение внутри теста: with self.env(TZ=None, OURA_LANG='en'): …"""

    def env(self, **kw):
        import contextlib

        @contextlib.contextmanager
        def cm():
            old = {k: os.environ.get(k) for k in kw}
            for k, v in kw.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
            try:
                yield
            finally:
                for k, v in old.items():
                    if v is None:
                        os.environ.pop(k, None)
                    else:
                        os.environ[k] = v
        return cm()
