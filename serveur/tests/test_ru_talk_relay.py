"""«Восьмёрка»: ретранслятор WS /ingest/talk (ru.talk_relay) — телефон ↔ VAD + stt ↔ демон oura-talkd."""
import json
import math
import os
import socket
import struct
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from starlette.websockets import WebSocketDisconnect  # noqa: E402

from ru import talk_relay  # noqa: E402
from ruenv import setUpModule, tearDownModule  # noqa: F401,E402

TOKEN = "jeton-de-test"
H = {"X-Oura-Token": TOKEN}
SR = 16000


def tone(sec, amp=8000):
    n = int(SR * sec)
    return struct.pack(f"<{n}h", *(int(amp * math.sin(2 * math.pi * 440 * i / SR)) for i in range(n)))


def silence(sec):
    return b"\x00\x00" * int(SR * sec)


SPEECH = tone(1.0) + silence(2.7)   # одна фраза: 1 с «речи» и тишина дольше END_MS (2,5 с)


def wait_for(cond, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.02)
    return False


class FakeDaemon:
    """Unix-сервер в потоке: принимает одно подключение, копит кадры, шлёт кадры по команде."""

    def __init__(self, path):
        self.path = path
        self.got = []           # [(вид, bytes)]
        self.eof = threading.Event()
        self.conn = None
        self.srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.srv.bind(path)
        self.srv.listen(1)
        threading.Thread(target=self._run, daemon=True).start()

    def _recv(self, n):
        b = b""
        while len(b) < n:
            c = self.conn.recv(n - len(b))
            if not c:
                return None
            b += c
        return b

    def _run(self):
        try:
            self.conn, _ = self.srv.accept()
            while True:
                h = self._recv(5)
                if h is None:
                    break
                d = self._recv(int.from_bytes(h[1:], "big"))
                if d is None:
                    break
                self.got.append((chr(h[0]), d))
        except OSError:
            pass
        self.eof.set()

    def json(self):
        return [json.loads(d) for k, d in self.got if k == "J"]

    def phrases(self):
        return [m["phrase"] for m in self.json() if "phrase" in m]

    def send(self, kind, data: bytes):
        wait_for(lambda: self.conn is not None)
        self.conn.sendall(kind.encode() + len(data).to_bytes(4, "big") + data)

    def state(self, st):
        self.send("J", json.dumps({"state": st}).encode())

    def close(self):
        if self.conn is not None:
            try:
                self.conn.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            self.conn.close()
        self.srv.close()


class FakeStt:
    """POST /recognize → {"text": TEXT}; копит (X-Rate, тело)."""
    TEXT = "привет"

    def __init__(self):
        calls = self.calls = []

        class H(BaseHTTPRequestHandler):
            def do_POST(self):
                body = self.rfile.read(int(self.headers["Content-Length"]))
                calls.append((self.path, self.headers.get("X-Rate"), body))
                out = json.dumps({"text": FakeStt.TEXT if any(body) else "", "ms": 1}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(out)))
                self.end_headers()
                self.wfile.write(out)

            def log_message(self, *a):
                pass

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def speech_calls(self):
        return [c for c in self.calls if any(c[2])]

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()


class RelayTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.sock = os.path.join(self.tmp.name, "talkd.sock")
        self.stt = FakeStt()
        self.env = mock.patch.dict(os.environ, {
            "OURA_PHONE_TOKEN": TOKEN, "OURA_TALK_SOCK": self.sock, "OURA_STT_URL": self.stt.url})
        self.env.start()
        app = FastAPI()
        app.include_router(talk_relay.router)
        self.client = TestClient(app)

    def tearDown(self):
        self.env.stop()
        self.stt.close()
        self.tmp.cleanup()

    def daemon(self):
        d = FakeDaemon(self.sock)
        self.addCleanup(d.close)
        return d

    def test_without_token_refused(self):
        d = self.daemon()
        for h in ({}, {"X-Oura-Token": "jeton-etranger"}):
            with self.assertRaises(WebSocketDisconnect) as cm:
                with self.client.websocket_connect("/ingest/talk", headers=h):
                    pass
            self.assertEqual(cm.exception.code, 4401)
        time.sleep(0.1)
        self.assertIsNone(d.conn)

    def test_daemon_offline(self):
        with self.client.websocket_connect("/ingest/talk", headers=H) as ws:
            self.assertEqual(json.loads(ws.receive_text()), {"state": "closed", "reason": "offline"})
            with self.assertRaises(WebSocketDisconnect):
                ws.receive_text()

    def test_hello_and_warmup(self):
        d = self.daemon()
        with self.client.websocket_connect("/ingest/talk", headers=H):
            self.assertTrue(wait_for(lambda: d.json()))
            self.assertEqual(d.json()[0], {"hello": "phone"})
            self.assertTrue(wait_for(lambda: self.stt.calls))
            path, rate, body = self.stt.calls[0]
            self.assertEqual((path, rate), ("/recognize", "16000"))
            self.assertEqual(body, silence(0.5))

    def test_pause_inside_phrase_keeps_one_phrase(self):
        """Фраза кончается после 2,5 с тишины — пауза в 1 с её не режет."""
        self.assertEqual(talk_relay.END_MS, 2500)
        d = self.daemon()
        audio = tone(1.0) + silence(1.0) + tone(1.0) + silence(2.7)
        with self.client.websocket_connect("/ingest/talk", headers=H) as ws:
            for i in range(0, len(audio), 640):
                ws.send_bytes(audio[i:i + 640])
            self.assertTrue(wait_for(lambda: d.phrases()), d.got)
            time.sleep(0.3)
            self.assertEqual(len(self.stt.speech_calls()), 1)
            body = self.stt.speech_calls()[0][2]
            self.assertTrue(2.9 * SR * 2 <= len(body) <= 3.1 * SR * 2, len(body))

    def test_speech_becomes_phrase(self):
        d = self.daemon()
        with self.client.websocket_connect("/ingest/talk", headers=H) as ws:
            for i in range(0, len(SPEECH), 640):
                ws.send_bytes(SPEECH[i:i + 640])
            self.assertTrue(wait_for(lambda: d.phrases()), d.got)
            self.assertEqual(d.phrases(), [FakeStt.TEXT])
            body = self.stt.speech_calls()[0][2]
            self.assertTrue(0.9 * SR * 2 <= len(body) <= 1.1 * SR * 2, len(body))

    def test_no_phrase_while_speaking_and_300ms_after(self):
        """Review 1: мой голос из динамика не уходит в распознавание."""
        d = self.daemon()
        with self.client.websocket_connect("/ingest/talk", headers=H) as ws:
            d.state("speaking")
            self.assertEqual(json.loads(ws.receive_text()), {"state": "speaking"})
            ws.send_bytes(tone(0.6))            # начало фразы во время ответа
            ws.send_bytes(SPEECH)
            d.state("listening")
            self.assertEqual(json.loads(ws.receive_text()), {"state": "listening"})
            ws.send_bytes(silence(0.5) + tone(0.15))   # в окне 300 мс: хвост не должен склеиться
            ws.send_bytes(SPEECH)
            time.sleep(0.5)
            self.assertEqual(self.stt.speech_calls(), [])
            self.assertEqual(d.phrases(), [])
            ws.send_bytes(SPEECH)                # после окна — снова слушаем
            self.assertTrue(wait_for(lambda: d.phrases()))
            self.assertEqual(len(self.stt.speech_calls()), 1)
            body = self.stt.speech_calls()[0][2]
            self.assertLessEqual(len(body), 1.1 * SR * 2)

    def test_phrase_cut_by_answer_is_dropped(self):
        """Начало фразы до ответа не склеивается с тишиной после него."""
        d = self.daemon()
        with self.client.websocket_connect("/ingest/talk", headers=H) as ws:
            ws.send_bytes(tone(0.6))             # фраза ещё идёт
            d.state("speaking")
            self.assertEqual(json.loads(ws.receive_text()), {"state": "speaking"})
            d.state("listening")
            self.assertEqual(json.loads(ws.receive_text()), {"state": "listening"})
            time.sleep(0.4)                      # окно 300 мс прошло
            ws.send_bytes(silence(1.0))
            time.sleep(0.3)
            self.assertEqual(self.stt.speech_calls(), [])

    def test_json_both_ways(self):
        d = self.daemon()
        with self.client.websocket_connect("/ingest/talk", headers=H) as ws:
            ws.send_text(json.dumps({"stop": True}))
            ws.send_text(json.dumps({"close": True}))
            ws.send_text("не json")
            ws.send_text(json.dumps({"phrase": "подделка"}))
            self.assertTrue(wait_for(lambda: len(d.json()) >= 3))
            time.sleep(0.2)
            self.assertEqual(d.json(), [{"hello": "phone"}, {"stop": True}, {"close": True}])
            d.send("J", json.dumps({"state": "thinking"}, ensure_ascii=False).encode())
            self.assertEqual(json.loads(ws.receive_text()), {"state": "thinking"})

    def test_audio_down_as_binary(self):
        d = self.daemon()
        pcm = bytes(range(256)) * 10
        with self.client.websocket_connect("/ingest/talk", headers=H) as ws:
            d.send("A", pcm)
            self.assertEqual(ws.receive_bytes(), pcm)

    def test_stt_down_warns_and_stays(self):
        self.env.stop()
        self.env = mock.patch.dict(os.environ, {
            "OURA_PHONE_TOKEN": TOKEN, "OURA_TALK_SOCK": self.sock, "OURA_STT_URL": "http://127.0.0.1:9"})
        self.env.start()
        d = self.daemon()
        with self.client.websocket_connect("/ingest/talk", headers=H) as ws:
            ws.send_bytes(SPEECH)
            self.assertEqual(json.loads(ws.receive_text()), {"state": "listening", "warn": "stt"})
            d.state("thinking")
            self.assertEqual(json.loads(ws.receive_text()), {"state": "thinking"})
            self.assertEqual(d.phrases(), [])

    def test_empty_text_not_sent(self):
        FakeStt.TEXT, old = "", FakeStt.TEXT
        self.addCleanup(setattr, FakeStt, "TEXT", old)
        d = self.daemon()
        with self.client.websocket_connect("/ingest/talk", headers=H) as ws:
            ws.send_bytes(SPEECH)
            self.assertTrue(wait_for(lambda: self.stt.speech_calls()))
            time.sleep(0.2)
            d.state("listening")
            self.assertEqual(json.loads(ws.receive_text()), {"state": "listening"})
            self.assertEqual(d.phrases(), [])

    def test_daemon_closes_ws(self):
        d = self.daemon()
        with self.client.websocket_connect("/ingest/talk", headers=H) as ws:
            self.assertTrue(wait_for(lambda: d.json()))
            d.state("closed")
            d.close()
            self.assertEqual(json.loads(ws.receive_text()), {"state": "closed"})
            with self.assertRaises(WebSocketDisconnect):
                ws.receive_text()

    def test_phone_leaves_closes_daemon_socket(self):
        d = self.daemon()
        with self.client.websocket_connect("/ingest/talk", headers=H):
            self.assertTrue(wait_for(lambda: d.json()))
        self.assertTrue(d.eof.wait(5))


if __name__ == "__main__":
    unittest.main()
