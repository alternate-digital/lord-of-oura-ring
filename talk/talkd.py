"""oura-talkd — хостовый демон «восьмёрки» (живой разговор с сессией claude-tg).

Unix-сокет $OURA_TALK_SOCK (по умолчанию data/talk/talkd.sock), кадры talk/frames.py.
Первый кадр J определяет вид подключения:
  {"hello":"phone"} — телефон через oura-web: вверх {"phrase"}, {"stop":true}, {"close":true};
      вниз {"state": listening|queued|thinking|speaking|closed, "reason"?, "warn"?} и A (PCM 24 кГц);
  {"say":"<текст>"} — bin/oura-say: ответ {"code": 0|2|3|4}, когда последнее предложение ушло.
Фразы копятся, пока окно сессии занято, и уходят одним сообщением (bin/oura-talk-inject).
Во время ответа и GUARD после конца его воспроизведения фразы отбрасываются (эхо динамика).
Текст фраз и ответов в stdout/journal не пишется; он идёт только в журнал разговора
$OURA_TALK_LOG (data/talk/log.jsonl, файл 600, 30 дней, talk/talklog.py) — страница /oura/talk.
"""
import asyncio, json, os, sys, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # служба запускает python -I
import frames
import text as speech_text
from phrases import PhraseQueue, clean as clean_phrase
from talklog import TalkLog

SILENCE = 120.0
GUARD = 0.3
BUSY_AFTER = 20.0  # с: окно занято дольше — сказать BUSY_TEXT; в разговоре окно занято секунды
BUSY_TEXT = os.environ.get("OURA_TALK_BUSY_TEXT", "Ассистент занят, ответит позже.")
# После разговора, где хоть одна фраза дошла до сессии, — «[голос] разговор закрыт»:
# сессия во время разговора только отвечает, долгую работу начинает по этой отметке.
CLOSED_TEXT = "разговор закрыт"
CHUNK = 24000  # байт PCM в кадре A: 0,5 с при 24 кГц
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
INJECT = os.path.join(ROOT, "bin", "oura-talk-inject")
SOCK = os.environ.get("OURA_TALK_SOCK", os.path.join(ROOT, "data", "talk", "talkd.sock"))
TALK_LOG = os.environ.get("OURA_TALK_LOG", os.path.join(ROOT, "data", "talk", "log.jsonl"))


def log(msg):
    print(f"oura-talkd: {msg}", flush=True)


class Phone:
    def __init__(self, writer):
        self.w = writer
        self.alive = True

    async def send(self, kind, payload: bytes):
        if not self.alive:
            return
        try:
            self.w.write(frames.pack(kind, payload))
            await self.w.drain()
        except (ConnectionError, RuntimeError):
            self.alive = False

    async def state(self, st, **kw):
        await self.send("J", json.dumps({"state": st, **kw}, ensure_ascii=False).encode())

    def close(self):
        self.alive = False
        try:
            self.w.close()
        except Exception:
            pass


class Speech:
    def __init__(self, phone):
        self.phone = phone
        self.stopped = False


async def _ready_always():
    return 0


class Talkd:
    def __init__(self, tts, inject, clock=time.monotonic, ready=None, silence=SILENCE, guard=GUARD,
                 talklog=None):
        self.tts, self.inject, self.clock = tts, inject, clock
        self.talklog = talklog  # .add(who, text) или None
        self.ready = ready or _ready_always
        self.silence, self.guard = silence, guard
        self.busy_after = BUSY_AFTER
        self.told = False       # BUSY_TEXT уже звучал в этом разговоре
        self.phone = None
        self.queue = PhraseQueue()
        self.worker = None      # задача вставки фраз
        self.speech = None      # текущий ответ (для «стоп»)
        self.after = None       # задача «дождаться конца воспроизведения → listening»
        self.speaking = False
        self.heard = False      # в этом разговоре фраза дошла до сессии
        self.play_end = 0.0     # оценка конца воспроизведения на телефоне (часы clock)
        self.quiet_until = 0.0  # до этого момента фразы отбрасываются
        self.last = clock()     # последняя активность (для тишины)
        self._lock = asyncio.Lock()
        self._tasks = set()

    # --- служебное

    def _spawn(self, coro):
        t = asyncio.create_task(coro)
        self._tasks.add(t)
        t.add_done_callback(self._tasks.discard)
        return t

    async def _state(self, st, **kw):
        if self.phone:
            await self.phone.state(st, **kw)

    def _log(self, who, t):
        if self.talklog and t.strip():
            self.talklog.add(who, t.strip())

    def _muted(self):
        return self.speaking or self.clock() < self.quiet_until

    def _cancel_after(self):
        if self.after and not self.after.done():
            self.after.cancel()
        self.after = None

    def _detach(self, ph):
        if self.phone is not ph:
            return
        self.phone = None
        self.speaking = False
        self._cancel_after()
        if self.speech:
            self.speech.stopped = True
        log("разговор снят")
        if self.heard:
            self.heard = False
            self._spawn(self._closed_note())

    async def _closed_note(self):
        """После вставки накопленных фраз — отметка конца разговора (если не подключился новый)."""
        if self.worker and not self.worker.done():
            await asyncio.wait({self.worker})
        if self.phone is None and await self._wait_ready() == 0 and self.phone is None:
            code = await self.inject(CLOSED_TEXT)
            log(f"отметка «{CLOSED_TEXT}», код {code}")

    async def _close(self, ph, reason):
        await ph.state("closed", reason=reason)
        ph.close()
        self._detach(ph)

    # --- фразы

    async def _phrase(self, t):
        if self._muted():
            log("фраза во время ответа отброшена")
            return
        self.queue.add(t)
        self._log("me", clean_phrase(t))
        if not self.queue.pending:
            return
        self.last = self.clock()
        if not self.worker or self.worker.done():
            self.worker = self._spawn(self._inject_loop())

    async def _inject_loop(self):
        while self.queue.pending:
            await self._state("queued")
            if await self._wait_ready() != 0:
                log("нет сеанса — фразы отброшены")
                self.queue.take()
                self.last = self.clock()
                await self._state("listening", warn="busy")
                return
            t = self.queue.take()
            if t is None:
                return
            code = await self.inject(t)
            self.last = self.clock()
            log(f"фраза {len(t)} знаков → вставка, код {code}")
            self.heard = self.heard or code == 0
            if self.speaking:
                continue
            if code == 0:
                await self._state("thinking")
            else:
                await self._state("listening", warn="busy")

    async def _wait_ready(self):
        """Ждёт свободное окно; занято дольше busy_after — BUSY_TEXT, один раз за разговор.
        Код 1 (окно не освободилось за OURA_TALK_WAIT) — ждать дальше, фразы не терять."""
        while True:
            task = asyncio.ensure_future(self.ready())
            if not self.told:
                done, _ = await asyncio.wait({task}, timeout=self.busy_after)
                if not done:
                    self.told = True
                    log("окно занято — BUSY_TEXT")
                    await self._busy_note()
            code = await task
            if code != 1:
                return code
            log("окно не освободилось — жду дальше")

    async def _busy_note(self):
        if await self._speak(BUSY_TEXT) == 0 and self.after:
            await asyncio.wait({self.after})

    # --- ответ

    async def _speak(self, t):
        if not self.phone:
            return 4
        why = speech_text.check_speakable(t)
        if why:
            return 2 if not t.strip() else 3
        async with self._lock:
            ph = self.phone
            if ph is None:
                return 4
            sp = self.speech = Speech(ph)
            self._log("bot", t)
            self._cancel_after()
            self.speaking = True
            await ph.state("speaking")
            parts = speech_text.sentences(t)
            try:
                for s in parts:
                    pcm = await asyncio.to_thread(self.tts.synth, s)
                    if self.phone is not ph or not ph.alive:
                        return 4
                    if sp.stopped:
                        return 0
                    self.play_end = max(self.play_end, self.clock()) + len(pcm) / 2 / self.tts.rate
                    for i in range(0, len(pcm), CHUNK):
                        await ph.send("A", pcm[i:i + CHUNK])
                    if not ph.alive:
                        return 4
                    self.last = self.clock()
                self.after = self._spawn(self._finish(ph))
                log(f"ответ: {len(parts)} предл.")
                return 0
            finally:
                if self.speech is sp:
                    self.speech = None

    async def _finish(self, ph):
        await asyncio.sleep(max(0.0, self.play_end - self.clock()))
        if self.phone is not ph:
            return
        self.speaking = False
        self.quiet_until = self.play_end + self.guard
        self.last = self.clock()
        await ph.state("queued" if self.queue.pending else "listening")

    async def _stop(self, ph):
        if self.speech:
            self.speech.stopped = True
        self._cancel_after()
        if self.speaking:
            now = self.clock()
            self.speaking = False
            self.play_end = now
            self.quiet_until = now + self.guard
            self.last = now
            await ph.state("listening")

    # --- подключения

    async def handle(self, r, w):
        try:
            f = await frames.read(r)
            if not f or f[0] != "J":
                return
            m = json.loads(f[1])
            if not isinstance(m, dict):
                return
            if "say" in m:
                code = await self._speak(str(m["say"]))
                w.write(frames.pack("J", json.dumps({"code": code}).encode()))
                await w.drain()
            elif m.get("hello") == "phone":
                await self._phone(r, w)
        except (ValueError, ConnectionError):
            pass
        finally:
            try:
                w.close()
            except Exception:
                pass

    async def _phone(self, r, w):
        ph = Phone(w)
        old = self.phone
        if old:
            await self._close(old, "replaced")
        self.phone = ph
        self.speaking = False
        self.heard = False
        self.told = False
        self.quiet_until = 0.0
        self.last = self.clock()
        log("телефон подключён")
        await ph.state("listening")
        try:
            while self.phone is ph:
                f = await frames.read(r)
                if f is None:
                    break
                if f[0] != "J":
                    continue
                m = json.loads(f[1])
                if not isinstance(m, dict) or self.phone is not ph:
                    break
                if "phrase" in m:
                    await self._phrase(str(m["phrase"]))
                elif m.get("stop"):
                    await self._stop(ph)
                elif m.get("close"):
                    await self._close(ph, "user")
        finally:
            self._detach(ph)

    async def check_silence(self):
        ph = self.phone
        if not ph or self.speaking or self.queue.pending or self._lock.locked():
            return
        if self.worker and not self.worker.done():
            return
        if self.clock() - self.last >= self.silence:
            log("тишина — разговор закрыт")
            await self._close(ph, "silence")

    async def _ticker(self):
        while True:
            await asyncio.sleep(1)
            await self.check_silence()

    async def serve(self, path=SOCK):
        d = os.path.dirname(path)
        os.makedirs(d, exist_ok=True)
        # 0o700 is owner-only, stricter than the default
        # nosemgrep: python.lang.security.audit.insecure-file-permissions.insecure-file-permissions
        os.chmod(d, 0o700)  # только владелец: фраза «телефона» уходит в сессию claude-tg
        if os.path.exists(path):
            os.unlink(path)
        old = os.umask(0o177)
        try:
            srv = await asyncio.start_unix_server(self.handle, path)
        finally:
            os.umask(old)
        os.chmod(path, 0o600)  # контейнер oura-web работает тем же uid 1000
        self._spawn(self._ticker())
        return srv

    async def shutdown(self):
        if self.phone:
            self.phone.close()
        for t in list(self._tasks):
            t.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)


async def _run_inject(*args):
    p = await asyncio.create_subprocess_exec(
        INJECT, *args, stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
    return await p.wait()


async def inject_tmux(t):
    return await _run_inject(t)


async def ready_tmux():
    return await _run_inject("--wait")


def main():
    from engines import Tts
    tts = Tts()

    async def run():
        d = Talkd(tts, inject_tmux, ready=ready_tmux, talklog=TalkLog(TALK_LOG))
        srv = await d.serve(SOCK)
        log(f"слушаю {SOCK}")
        async with srv:
            await srv.serve_forever()

    asyncio.run(run())


if __name__ == "__main__":
    sys.exit(main())
