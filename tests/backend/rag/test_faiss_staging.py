from __future__ import annotations

import asyncio
import threading

from backend.server.rag import service
from backend.server.rag.faiss_store import FaissStore
from scripts import database
from .test_faiss import seed
from .test_preview import preview_client


def test_staged_checkpoint_remains_invisible_until_activation(preview_client, monkeypatch):
    async def check():
        await seed(generation="old")
        await database.update_rag_source("s", "alpha", active_generation_id="old")
        await seed(doc="new", generation="new", vectors=[("new", [1., 0.])])
        store = FaissStore()
        try:
            assert await database.acquire_rag_worker_lease("writer")
            assert await store.prepare_generation("writer", "alpha", "s", "new") == 1
            state = (await database.get_rag_faiss_generation_scopes("alpha", "s", "new"))[0]
            assert state["snapshot_path"]
            hits, _ = await store.search("alpha", [1., 0.], profile_id="p")
            assert [cid for cid, _ in hits] == ["near", "far"]
            await database.update_rag_source("s", "alpha", active_generation_id="new")
            assert (await store.search("alpha", [1., 0.], profile_id="p"))[0] == [("new", 0.)]
        finally:
            store.close()
    asyncio.run(check())


def test_cancellation_after_checkpoint_preserves_active_generation(preview_client, tmp_path, monkeypatch):
    path = tmp_path / "new.txt"
    path.write_text("Relevant evidence about retrieval and provenance. " * 20, encoding="utf-8")
    event = threading.Event()
    store = FaissStore()
    from backend.server.rag import faiss_store
    monkeypatch.setattr(faiss_store, "get_store", lambda: store)
    monkeypatch.setattr(service, "_current_embedding_spec", lambda: {
        "provider": "api", "model": "test", "revision": "", "normalized": True,
        "query_instruction": ""})
    async def embed(texts, **kwargs):
        return [[1., 0.] for _ in texts]
    monkeypatch.setattr(service, "_embed_texts", embed)
    original = store.prepare_generation
    async def cancel_after(*args):
        result = await original(*args)
        event.set()
        return result
    monkeypatch.setattr(store, "prepare_generation", cancel_after)
    async def check():
        await seed(generation="old")
        await database.update_rag_source("s", "alpha", active_generation_id="old")
        assert await database.acquire_rag_worker_lease("writer")
        result = await service.index_source("s", "alpha", [str(path)], False, ["txt"],
            cancel_event=event, generation_id="new", writer_id="writer")
        assert result["status"] == "cancelled"
        assert (await database.get_rag_source("s", "alpha"))["activeGenerationId"] == "old"
        assert (await store.search("alpha", [1., 0.], profile_id="p"))[0][0][0] == "near"
    try:
        asyncio.run(check())
    finally:
        store.close()
