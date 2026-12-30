"""Демон oura-talkd на настоящем unix-сокете с фальшивыми tts, inject, ready и часами."""
import asyncio, importlib, json, os, tempfile, threading, unittest
import _path  # noqa: F401
import frames
import talkd

PCM = b"\x01\x00" * 240  # 10 мс при 24 кГц


class FakeTts:
    rate = 24000

    def __init__(self, gated=False):
        self.said = []
        self.gate = threading.Semaphore(0) if gated else None

    def synth(self, s):
        if self.gate:
            self.gate.acquire(timeout=5)
        self.said.append(s)
        return PCM


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class Gate:
    """Асинхронная фальшивка inject/ready: пишет вызовы, ждёт открытия, если закрыта."""
    def __init__(self, open_=True, code=0):
        self.calls = []
        self.ev = asyncio.Event()
        self.code = code
        if open_:
            self.ev.set()

    async def __call__(self, *a):
        self.calls.append(a[0] if a else None)
        await self.ev.wait()
        return self.code


class Conn:
    def __init__(self, r, w):
        self.r, self.w = r, w

    async def send(self, obj):
        self.w.write(frames.pack("J", json.dumps(obj, ensure_ascii=False).encode()))
        await self.w.drain()

    async def recv(self, timeout=2.0):
        f = await asyncio.wait_for(frames.read(self.r), timeout)
        if f is None:
            return None
        return (f[0], json.loads(f[1])) if f[0] == "J" else f

    async def state(self, timeout=2.0):
        """Следующее состояние (кадры A пропускаются)."""
        while True:
            f = await self.recv(timeout)
            if f is None or f[0] == "J":
                return f and f[1]

    async def silent(self, wait=0.2):
        try:
            f = await asyncio.wait_for(frames.read(self.r), wait)
        except asyncio.TimeoutError:
            return True
        return False

    def close(self):
        self.w.close()


class FakeLog:
    def __init__(self):
        self.rows = []

    def add(self, who, text):
        self.rows.append((who, text))


class TalkdTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.dir.name, "talk", "talkd.sock")
        self.clock = Clock()
        self.tts = FakeTts()
        self.inject = Gate()
        self.ready = Gate()
        await self.start()

    async def start(self):
        self.log = FakeLog()
        self.d = talkd.Talkd(self.tts, self.inject, clock=self.clock, ready=self.ready, talklog=self.log)
        self.srv = await self.d.serve(self.path)

    async def asyncTearDown(self):
        if self.tts.gate:
            for _ in range(10):
                self.tts.gate.release()
        self.srv.close()
        await self.d.shutdown()
        self.dir.cleanup()

    async def connect(self):
        r, w = await asyncio.open_unix_connection(self.path)
        return Conn(r, w)

    async def phone(self):
        c = await self.connect()
        await c.send({"hello": "phone"})
        self.assertEqual(await c.state(), {"state": "listening"})
        return c

    async def say(self, text):
        c = await self.connect()
        await c.send({"say": text})
        f = await c.recv(5)
        c.close()
        return f[1]["code"]

    async def until(self, cond, wait=2.0):
        for _ in range(int(wait / 0.01)):
            if cond():
                return True
            await asyncio.sleep(0.01)
        return False

    # --- сокет

    async def test_socket_only_for_owner(self):
        # фраза от «телефона» уходит в сессию claude-tg: чужие локальные пользователи
        # (exec, antigravity) не должны подключаться; контейнер oura-web — тот же uid 1000
        self.assertEqual(os.stat(self.path).st_mode & 0o777, 0o600)
        self.assertEqual(os.stat(os.path.dirname(self.path)).st_mode & 0o777, 0o700)

    async def test_stale_socket_replaced(self):
        self.srv.close()
        await self.d.shutdown()
        await self.start()  # файл сокета остался от прошлого запуска
        c = await self.phone()
        c.close()

    # --- фразы

    async def test_phrase_injected_with_states(self):
        c = await self.phone()
        await c.send({"phrase": "привет"})
        self.assertEqual(await c.state(), {"state": "queued"})
        self.assertEqual(await c.state(), {"state": "thinking"})
        self.assertEqual(self.inject.calls, ["привет"])
        c.close()

    async def test_phrases_merged_while_window_busy(self):  # Review 2
        self.ready.ev.clear()
        c = await self.phone()
        await c.send({"phrase": "а"})
        self.assertEqual(await c.state(), {"state": "queued"})
        await c.send({"phrase": "б"})
        await asyncio.sleep(0.05)
        self.ready.ev.set()
        self.assertEqual(await c.state(), {"state": "thinking"})
        self.assertEqual(self.inject.calls, ["а … б"])
        c.close()

    async def test_phrases_merged_while_inject_running(self):  # Review 2
        self.inject.ev.clear()
        c = await self.phone()
        await c.send({"phrase": "ноль"})
        await self.until(lambda: self.inject.calls)
        await c.send({"phrase": "а"})
        await c.send({"phrase": "б"})
        await asyncio.sleep(0.05)
        self.inject.ev.set()
        await self.until(lambda: len(self.inject.calls) == 2)
        self.assertEqual(self.inject.calls, ["ноль", "а … б"])
        c.close()

    async def test_inject_failed_warns(self):
        self.inject.code = 1
        c = await self.phone()
        await c.send({"phrase": "привет"})
        self.assertEqual(await c.state(), {"state": "queued"})
        self.assertEqual(await c.state(), {"state": "listening", "warn": "busy"})
        c.close()

    async def test_busy_window_says_once_then_injects(self):
        self.d.busy_after = 0.05
        self.ready.ev.clear()
        c = await self.phone()
        await c.send({"phrase": "привет"})
        self.assertEqual(await c.state(), {"state": "queued"})
        self.assertEqual(await c.state(), {"state": "speaking"})
        self.assertEqual(await c.state(), {"state": "queued"})
        self.assertEqual(self.tts.said, [talkd.BUSY_TEXT])
        await asyncio.sleep(0.2)
        self.assertEqual(len(self.tts.said), 1)
        self.ready.ev.set()
        self.assertEqual(await c.state(), {"state": "thinking"})
        self.assertEqual(self.inject.calls, ["привет"])
        c.close()

    async def test_busy_note_once_per_connection(self):  # «Записала» перебивала
        self.d.busy_after = 0.05
        self.ready.ev.clear()
        c = await self.phone()
        await c.send({"phrase": "привет"})
        self.assertEqual(await c.state(), {"state": "queued"})
        self.assertEqual(await c.state(), {"state": "speaking"})
        self.assertEqual(await c.state(), {"state": "queued"})
        self.ready.ev.set()
        self.assertEqual(await c.state(), {"state": "thinking"})
        self.ready.ev.clear()
        self.clock.t += 5  # тишина после фразы занятости кончилась
        await c.send({"phrase": "ещё"})
        self.assertEqual(await c.state(), {"state": "queued"})
        await asyncio.sleep(0.2)
        self.assertEqual(self.tts.said, [talkd.BUSY_TEXT])
        self.ready.ev.set()
        self.assertEqual(await c.state(), {"state": "thinking"})
        self.assertEqual(self.inject.calls, ["привет", "ещё"])
        c.close()

    def test_busy_after_waits_long(self):  # в разговоре окно занято секунды — молчать
        self.assertEqual(talkd.BUSY_AFTER, 20.0)

    async def test_close_after_heard_injects_note(self):  # знать, что разговор кончился
        c = await self.phone()
        await c.send({"phrase": "привет"})
        self.assertEqual(await c.state(), {"state": "queued"})
        self.assertEqual(await c.state(), {"state": "thinking"})
        c.close()
        for _ in range(40):
            if len(self.inject.calls) > 1:
                break
            await asyncio.sleep(0.05)
        self.assertEqual(self.inject.calls, ["привет", talkd.CLOSED_TEXT])

    async def test_close_without_phrases_no_note(self):
        c = await self.phone()
        c.close()
        await asyncio.sleep(0.2)
        self.assertEqual(self.inject.calls, [])

    async def test_replaced_phone_no_note(self):
        c = await self.phone()
        await c.send({"phrase": "привет"})
        self.assertEqual(await c.state(), {"state": "queued"})
        self.assertEqual(await c.state(), {"state": "thinking"})
        c2 = await self.phone()
        await asyncio.sleep(0.2)
        self.assertEqual(self.inject.calls, ["привет"])
        c.close()
        c2.close()

    async def test_free_window_no_busy_note(self):
        self.d.busy_after = 0.05
        c = await self.phone()
        await c.send({"phrase": "привет"})
        self.assertEqual(await c.state(), {"state": "queued"})
        self.assertEqual(await c.state(), {"state": "thinking"})
        await asyncio.sleep(0.1)
        self.assertEqual(self.tts.said, [])
        c.close()

    async def test_ready_timeout_keeps_waiting(self):  # не отбрасывать молча
        codes = [1, 1, 0]
        calls = []

        async def ready():
            calls.append(1)
            return codes.pop(0)
        self.d.ready = ready
        c = await self.phone()
        await c.send({"phrase": "привет"})
        self.assertEqual(await c.state(), {"state": "queued"})
        self.assertEqual(await c.state(), {"state": "thinking"})
        self.assertEqual(len(calls), 3)
        self.assertEqual(self.inject.calls, ["привет"])
        c.close()

    async def test_no_session_drops_with_warn(self):
        self.ready.code = 2
        c = await self.phone()
        await c.send({"phrase": "привет"})
        self.assertEqual(await c.state(), {"state": "queued"})
        self.assertEqual(await c.state(), {"state": "listening", "warn": "busy"})
        self.assertEqual(self.inject.calls, [])
        c.close()

    async def test_phrase_dropped_while_speaking_and_guard(self):  # Review 1
        self.tts.gate = threading.Semaphore(0)
        c = await self.phone()
        t = asyncio.create_task(self.say("Раз. Два."))
        self.assertEqual(await c.state(), {"state": "speaking"})
        await c.send({"phrase": "эхо во время ответа"})
        await asyncio.sleep(0.05)
        self.tts.gate.release(); self.tts.gate.release()
        self.assertEqual(await t, 0)
        self.assertEqual(await c.state(), {"state": "listening"})
        self.clock.t += 0.2  # внутри 300 мс после ответа
        await c.send({"phrase": "хвост эха"})
        self.assertTrue(await c.silent())
        self.assertEqual(self.inject.calls, [])
        self.clock.t += 0.2  # 300 мс прошло
        await c.send({"phrase": "моя фраза"})
        self.assertEqual(await c.state(), {"state": "queued"})
        await self.until(lambda: self.inject.calls)
        self.assertEqual(self.inject.calls, ["моя фраза"])
        c.close()

    # --- журнал (задача 9)

    async def test_log_phrase_and_answer(self):
        c = await self.phone()
        await c.send({"phrase": "как спалось"})
        self.assertEqual(await c.state(), {"state": "queued"})
        self.assertEqual(await self.say("Хорошо, восемь часов."), 0)
        self.assertEqual(self.log.rows, [("me", "как спалось"), ("bot", "Хорошо, восемь часов.")])
        c.close()

    async def test_log_skips_echo_and_unspeakable(self):
        self.tts.gate = threading.Semaphore(0)
        c = await self.phone()
        t = asyncio.create_task(self.say("Раз."))
        self.assertEqual(await c.state(), {"state": "speaking"})
        await c.send({"phrase": "эхо"})
        await asyncio.sleep(0.05)
        self.tts.gate.release()
        self.assertEqual(await t, 0)
        self.assertEqual(await self.say("В 7 утра"), 3)
        self.assertEqual(self.log.rows, [("bot", "Раз.")])
        c.close()

    # --- ответ

    async def test_say_streams_sentences_then_listening(self):
        c = await self.phone()
        t = asyncio.create_task(self.say("Раз. Два! Три?"))
        self.assertEqual(await c.state(), {"state": "speaking"})
        audio = []
        while True:
            f = await c.recv()
            if f[0] == "J":
                break
            audio.append(f[1])
        self.assertEqual(f[1], {"state": "listening"})
        self.assertEqual(audio, [PCM, PCM, PCM])
        self.assertEqual(self.tts.said, ["Раз.", "Два!", "Три?"])
        self.assertEqual(await t, 0)
        c.close()

    async def test_long_sentence_split_into_chunks(self):
        self.tts.synth = lambda s: b"\x00" * (talkd.CHUNK * 2 + 10)
        c = await self.phone()
        t = asyncio.create_task(self.say("Длинное предложение."))
        self.assertEqual(await c.state(), {"state": "speaking"})
        sizes = []
        while True:
            f = await c.recv()
            if f[0] == "J":
                break
            sizes.append(len(f[1]))
        self.assertEqual(sizes, [talkd.CHUNK, talkd.CHUNK, 10])
        self.assertEqual(await t, 0)
        c.close()

    async def test_say_without_phone_4(self):  # Review 5
        self.assertEqual(await self.say("Привет."), 4)
        self.assertEqual(self.tts.said, [])

    async def test_say_digits_3_empty_2(self):
        c = await self.phone()
        self.assertEqual(await self.say("Пульс 60."), 3)
        self.assertEqual(await self.say("Hello."), 3)
        self.assertEqual(await self.say("  "), 2)
        self.assertEqual(self.tts.said, [])
        self.assertTrue(await c.silent())
        c.close()

    async def test_stop_mid_answer_drops_rest(self):  # Review 5
        self.tts.gate = threading.Semaphore(0)
        c = await self.phone()
        t = asyncio.create_task(self.say("Раз. Два. Три."))
        self.assertEqual(await c.state(), {"state": "speaking"})
        self.tts.gate.release()
        self.assertEqual((await c.recv())[0], "A")
        await c.send({"stop": True})
        self.assertEqual(await c.state(), {"state": "listening"})
        self.tts.gate.release(); self.tts.gate.release()
        self.assertEqual(await t, 0)
        self.assertTrue(await c.silent(0.3))
        self.assertLessEqual(len(self.tts.said), 2)
        c.close()

    async def test_phone_drop_during_synth_say_4(self):  # Review 3
        self.tts.gate = threading.Semaphore(0)
        c = await self.phone()
        t = asyncio.create_task(self.say("Раз. Два."))
        self.assertEqual(await c.state(), {"state": "speaking"})
        c.close()
        await self.until(lambda: self.d.phone is None)
        self.tts.gate.release(); self.tts.gate.release()
        self.assertEqual(await asyncio.wait_for(t, 3), 4)
        self.assertEqual(await self.say("Ещё."), 4)

    async def test_waiting_say_gets_4_after_drop(self):  # Review 3
        self.tts.gate = threading.Semaphore(0)
        c = await self.phone()
        t1 = asyncio.create_task(self.say("Раз."))
        self.assertEqual(await c.state(), {"state": "speaking"})
        t2 = asyncio.create_task(self.say("Два."))
        await asyncio.sleep(0.05)
        c.close()
        await self.until(lambda: self.d.phone is None)
        self.tts.gate.release()
        self.assertEqual(await asyncio.wait_for(t1, 3), 4)
        self.assertEqual(await asyncio.wait_for(t2, 3), 4)

    # --- подключения

    async def test_second_phone_replaces_first(self):  # Review 4
        c1 = await self.phone()
        c2 = await self.phone()
        self.assertEqual(await c1.state(), {"state": "closed", "reason": "replaced"})
        self.assertIsNone(await c1.recv())
        await c2.send({"phrase": "новый"})
        self.assertEqual(await c2.state(), {"state": "queued"})
        await self.until(lambda: self.inject.calls)
        self.assertEqual(self.inject.calls, ["новый"])
        c2.close()

    async def test_close_by_user(self):
        c = await self.phone()
        await c.send({"close": True})
        self.assertEqual(await c.state(), {"state": "closed", "reason": "user"})
        self.assertIsNone(await c.recv())
        self.assertIsNone(self.d.phone)
        self.assertEqual(await self.say("Привет."), 4)

    async def test_garbage_first_frame_closed(self):
        c = await self.connect()
        c.w.write(frames.pack("J", b"not json"))
        await c.w.drain()
        self.assertIsNone(await c.recv())
        c = await self.connect()
        await c.send(["список"])
        self.assertIsNone(await c.recv())
        c = await self.phone()  # демон жив
        c.close()

    # --- тишина

    async def test_silence_120s_closes(self):
        c = await self.phone()
        self.clock.t += 119
        await self.d.check_silence()
        self.assertTrue(await c.silent(0.1))
        self.clock.t += 2
        await self.d.check_silence()
        self.assertEqual(await c.state(), {"state": "closed", "reason": "silence"})
        self.assertIsNone(await c.recv())
        self.assertIsNone(self.d.phone)

    async def test_silence_not_while_phrase_queued(self):
        self.ready.ev.clear()
        c = await self.phone()
        await c.send({"phrase": "жду окно"})
        self.assertEqual(await c.state(), {"state": "queued"})
        self.clock.t += 300
        await self.d.check_silence()
        self.assertTrue(await c.silent(0.1))
        self.assertIsNotNone(self.d.phone)
        self.ready.ev.set()
        self.assertEqual(await c.state(), {"state": "thinking"})
        c.close()

    async def test_silence_counts_from_last_answer(self):
        c = await self.phone()
        self.clock.t += 100
        self.assertEqual(await self.say("Да."), 0)
        self.assertEqual(await c.state(), {"state": "speaking"})
        self.assertEqual(await c.state(), {"state": "listening"})
        self.clock.t += 100
        await self.d.check_silence()
        self.assertTrue(await c.silent(0.1))
        c.close()


class BusyTextTest(unittest.TestCase):
    def tearDown(self):
        os.environ.pop("OURA_TALK_BUSY_TEXT", None)
        importlib.reload(talkd)

    def test_default_is_neutral(self):
        os.environ.pop("OURA_TALK_BUSY_TEXT", None)
        importlib.reload(talkd)
        self.assertEqual(talkd.BUSY_TEXT, "Ассистент занят, ответит позже.")

    def test_env_overrides(self):
        os.environ["OURA_TALK_BUSY_TEXT"] = "Занято."
        importlib.reload(talkd)
        self.assertEqual(talkd.BUSY_TEXT, "Занято.")


if __name__ == "__main__":
    unittest.main()
