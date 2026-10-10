"""Bounded document prefetch with one isolated PDF parser and no database writes."""
from __future__ import annotations

import asyncio
import multiprocessing
from pathlib import Path


class PipelineCancelled(Exception):
    pass


def extract_and_chunk(path, cleaning_enabled=None):
    # Import in the spawned parser, never share a PyMuPDF document between threads.
    from . import service
    fp = Path(path)
    meta = (service.extract_document(fp) if cleaning_enabled is None else
            service.extract_document(fp, cleaning_enabled=cleaning_enabled))
    chunks = service.chunk_local_document(
        meta["full_text"], meta["page_boundaries"], provenance=meta.get("provenance"))
    return meta, chunks


class PdfExtractor:
    """A lazily spawned single parser; terminating a job also terminates its parser."""
    def __init__(self, cancel_event=None):
        self.cancel_event = cancel_event
        self.pool = None

    async def __aenter__(self):
        return self

    async def parse(self, path, cleaning_enabled):
        if self.cancel_event and self.cancel_event.is_set():
            raise PipelineCancelled()
        if self.pool is None:
            self.pool = multiprocessing.get_context("spawn").Pool(processes=1)
        result = self.pool.apply_async(extract_and_chunk, (str(path), cleaning_enabled))
        while not result.ready():
            if self.cancel_event and self.cancel_event.is_set():
                raise PipelineCancelled()
            await asyncio.sleep(.05)
        return result.get()

    async def __aexit__(self, *args):
        if self.pool is not None:
            pool, self.pool = self.pool, None
            # Public Pool API works on Python 3.12 and stops an in-flight PDF on cancel.
            await asyncio.to_thread(pool.terminate)
            await asyncio.to_thread(pool.join)


class BoundedPrefetch:
    """Reader may run ahead by capacity items, including the current prefetch."""
    def __init__(self, items, reader, cancel_event=None, capacity=2):
        self.items, self.reader, self.cancel_event = items, reader, cancel_event
        self.queue = asyncio.Queue(maxsize=capacity)
        self.slots = asyncio.Semaphore(capacity)
        self.task = None

    async def __aenter__(self):
        self.task = asyncio.create_task(self._produce())
        return self

    async def _produce(self):
        try:
            for item in self.items:
                await self.slots.acquire()
                if self.cancel_event and self.cancel_event.is_set():
                    raise PipelineCancelled()
                value = await self.reader(item)
                await self.queue.put(("item", (item, value)))
        except Exception as exc:
            await self.queue.put(("error", exc))
        else:
            await self.queue.put(("end", None))

    async def __aiter__(self):
        while True:
            if self.cancel_event and self.cancel_event.is_set():
                raise PipelineCancelled()
            try:
                kind, value = await asyncio.wait_for(self.queue.get(), timeout=.1)
            except asyncio.TimeoutError:
                continue
            if kind == "error":
                raise value
            if kind == "end":
                return
            self.slots.release()
            yield value

    async def __aexit__(self, *args):
        self.task.cancel()
        await asyncio.gather(self.task, return_exceptions=True)
