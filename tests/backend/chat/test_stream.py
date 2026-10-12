import asyncio
import threading

import pytest

from backend.server.services.chat_stream import threaded_stream

pytestmark = [pytest.mark.fast, pytest.mark.core]


@pytest.mark.parametrize("cancel", [False, True])
def test_blocking_read_keeps_loop_responsive_and_closes_on_exit(cancel):
    entered, release, closed = threading.Event(), threading.Event(), threading.Event()

    def stream():
        try:
            entered.set()
            release.wait(2)
            yield "delta"
        finally:
            closed.set()

    async def run():
        generator = threaded_stream(stream)
        read = asyncio.create_task(anext(generator))
        try:
            assert await asyncio.to_thread(entered.wait, 1)
            # The event loop remains available while the producer blocks.
            await asyncio.sleep(0)
            assert not read.done()
            if cancel:
                read.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await read
            release.set()
            if not cancel:
                assert await read == "delta"
                await generator.aclose()
            assert await asyncio.to_thread(closed.wait, 1)
        finally:
            release.set()

    asyncio.run(run())
