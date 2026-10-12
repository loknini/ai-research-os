"""Bridge blocking urllib generators without blocking the ASGI event loop."""
from __future__ import annotations

import asyncio
import threading


async def threaded_stream(factory, *args, **kwargs):
    iterator = factory(*args, **kwargs)
    close = getattr(iterator, "close", lambda: None)
    stopped = threading.Event()
    end = object()
    pending = None

    def pull():
        try:
            return next(iterator, end)
        finally:
            if stopped.is_set():
                close()

    try:
        while True:
            # One in-flight read: bounded memory and natural consumer backpressure.
            pending = asyncio.create_task(asyncio.to_thread(pull))
            item = await asyncio.shield(pending)
            if item is end:
                return
            yield item
    finally:
        stopped.set()
        if pending is None or pending.done():
            await asyncio.shield(asyncio.to_thread(close))
        else:
            # A blocking read ends at the provider timeout; pull then closes in its own thread.
            pending.add_done_callback(lambda task: None if task.cancelled() else task.exception())
