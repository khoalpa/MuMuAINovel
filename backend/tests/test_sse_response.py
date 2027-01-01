import asyncio
import unittest

import anyio

from app.utils.sse_response import heartbeats_until_done, wrap_stream_with_heartbeat


class StopTests(unittest.IsolatedAsyncioTestCase):
    async def test_a_stopped_request_can_close_its_connection(self):
        closed = []

        async def request():
            try:
                await asyncio.sleep(10)
            finally:
                await asyncio.sleep(0.01)  # closing takes a moment
                closed.append(True)

        async def stream():
            await request()
            yield "text"

        for name, waiting in (("request", heartbeats_until_done(request(), 0.01)), ("stream", wrap_stream_with_heartbeat(stream(), 0.01))):
            with self.subTest(name):
                closed.clear()
                with anyio.move_on_after(0.05):  # how the framework stops a response when the client leaves
                    async for _ in waiting:
                        pass
                await asyncio.sleep(0.05)
                self.assertEqual(closed, [True])


if __name__ == "__main__":
    unittest.main()
