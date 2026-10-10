"""Build FAISS checkpoints from stored embeddings; no extraction or model load.

Run: python -m scripts.build_faiss_index [--space SPACE]
"""
from __future__ import annotations
import argparse
import asyncio
import uuid
import sys
if __package__ in (None, ""):
    print("Run from project root: python -m scripts.build_faiss_index [--space SPACE]", file=sys.stderr)
    raise SystemExit(2)

from scripts import database
from backend.server.rag.faiss_store import FaissStore


async def build(space=None):
    await database.init_db()
    owner = "faiss-cli-" + uuid.uuid4().hex
    if not await database.acquire_rag_worker_lease(owner):
        raise RuntimeError("RAG writer is busy; wait for indexing to finish")
    store = FaissStore()
    try:
        task = asyncio.create_task(store.checkpoint(owner, space_id=space))
        while not task.done():
            try:
                await asyncio.wait_for(asyncio.shield(task), timeout=5)
            except asyncio.TimeoutError:
                if not await database.acquire_rag_worker_lease(owner):
                    raise RuntimeError("RAG writer lease lost")
        print("FAISS checkpoints published:", await task)
    finally:
        await database.release_rag_worker_lease(owner)
        await asyncio.to_thread(store.close)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--space")
    asyncio.run(build(parser.parse_args().space))
