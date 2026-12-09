"""Поддельный oura-talkd для тестов oura-say: argv — путь сокета, каталог записи.
Отвечает {"code": <содержимое файла code>} и пишет текст say в файл got."""
import asyncio, json, os, sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "talk"))
import frames

SOCK, W = sys.argv[1], sys.argv[2]


async def handle(r, w):
    f = await frames.read(r)
    if f and f[0] == "J":
        m = json.loads(f[1])
        with open(os.path.join(W, "got"), "w") as g:
            g.write(m.get("say", ""))
        code = int(open(os.path.join(W, "code")).read().strip())
        w.write(frames.pack("J", json.dumps({"code": code}).encode()))
        await w.drain()
    w.close()


async def main():
    srv = await asyncio.start_unix_server(handle, SOCK)
    open(os.path.join(W, "ready"), "w").close()
    async with srv:
        await srv.serve_forever()

asyncio.run(main())
