import asyncio, unittest
import _path  # noqa: F401
import frames


def reader_of(data: bytes) -> asyncio.StreamReader:
    r = asyncio.StreamReader()
    r.feed_data(data)
    r.feed_eof()
    return r


class FramesTest(unittest.TestCase):
    def test_roundtrip_two_frames(self):
        async def go():
            r = reader_of(frames.pack("A", b"\x01\x02" * 320) + frames.pack("J", b'{"x":1}'))
            return [await frames.read(r), await frames.read(r), await frames.read(r)]
        a, j, end = asyncio.run(go())
        self.assertEqual(a, ("A", b"\x01\x02" * 320))
        self.assertEqual(j, ("J", b'{"x":1}'))
        self.assertIsNone(end)

    def test_truncated_stream_is_none(self):
        async def go(data):
            return await frames.read(reader_of(data))
        self.assertIsNone(asyncio.run(go(frames.pack("A", b"x" * 100)[:50])))
        self.assertIsNone(asyncio.run(go(b"A\x00")))

    def test_frame_over_1mb_rejected(self):
        with self.assertRaises(ValueError):
            frames.pack("A", b"\x00" * (2 << 20))
        async def go():
            return await frames.read(reader_of(b"A" + (2 << 20).to_bytes(4, "big") + b"\x00" * 10))
        with self.assertRaises(ValueError):
            asyncio.run(go())

    def test_header_layout(self):
        self.assertEqual(frames.pack("J", b"ab"), b"J\x00\x00\x00\x02ab")


if __name__ == "__main__":
    unittest.main()
