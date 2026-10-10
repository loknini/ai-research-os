from __future__ import annotations

import asyncio
import math
import os
import time

import pytest

from backend.server.rag.faiss_store import FaissStore
from scripts import database
from .test_preview import preview_client


async def seed(space="alpha", source="s", doc="d", generation=None, profile="p", vectors=None):
    vectors = vectors or [("near", [1., 0.]), ("far", [0., 1.])]
    await database.ensure_rag_source(source, space, source)
    assert await database.upsert_rag_embedding_profile({
        "id": profile, "provider": "api", "model": profile, "dims": len(vectors[0][1]),
        "normalized": True, "query_instruction": ""})
    assert await database.create_rag_document(
        doc, space, source, "/test.pdf", "test.pdf", "pdf", 100, 4, 100, len(vectors),
        generation_id=generation)
    assert await database.insert_rag_chunks([
        {"id": cid, "source_id": source, "doc_id": doc, "content": cid,
         "chunk_index": i, "embedding": vector, "embedding_profile_id": profile,
         "generation_id": generation, "page_start": 3, "page_end": 4,
         "provenance": {"pages": [{"page": 3}], "section": "Evidence"}}
        for i, (cid, vector) in enumerate(vectors)], space) == len(vectors)


def run_with_stores(fn, **kwargs):
    stores = [FaissStore(**kwargs), FaissStore(**kwargs)]
    try:
        asyncio.run(fn(*stores))
    finally:
        for store in stores:
            store.close()


def test_exact_l2_space_source_profile_and_generation(preview_client):
    async def check(a, b):
        await seed()
        await seed("beta", vectors=[("near", [0., 1.]), ("far", [1., 0.])])
        await seed(source="other", doc="other", vectors=[("excluded", [1., 0.])])
        await seed(source="dim", doc="dim", profile="p3", vectors=[("dim3", [1., 0., 0.])])
        await seed(doc="staged", generation="g2", vectors=[("unpublished", [1., 0.])])
        hits, _ = await a.search("alpha", [1., 0.], source_ids=["s"], profile_id="p")
        assert hits == [("near", 0.0), ("far", pytest.approx(math.sqrt(2)))]
        assert (await b.search("beta", [1., 0.], profile_id="p"))[0][0][0] == "far"
        assert (await a.search("alpha", [1., 0.], source_ids=[], profile_id="p"))[0] == []
        assert (await a.search("alpha", [1., 0., 0.], profile_id="p3"))[0] == [("dim3", 0.)]
        await database.update_rag_source("s", "alpha", active_generation_id="g2")
        assert (await a.search("alpha", [1., 0.], source_ids=["s"], profile_id="p"))[0] == [("unpublished", 0.)]
        chunk = (await database.get_rag_chunks_by_ids("alpha", ["unpublished"]))[0]
        assert chunk["pageStart"] == 3 and chunk["provenance"]["section"] == "Evidence"
    run_with_stores(check)


def test_incremental_add_delete_both_workers_and_profile_change(preview_client):
    async def check(a, b):
        await seed()
        for store in (a, b):
            await store.search("alpha", [1., 0.], profile_id="p")
        await seed(doc="new", vectors=[("new", [0.8, 0.2])])
        for store in (a, b):
            assert len((await store.search("alpha", [1., 0.], profile_id="p"))[0]) == 3
        async with database.get_db() as conn:
            await conn.execute("UPDATE rag_chunks SET embedding_profile_id='p2' "
                               "WHERE id='near' AND space_id='alpha'")
        assert [cid for cid, _ in (await b.search("alpha", [1., 0.], profile_id="p"))[0]] == ["new", "far"]
        assert await database.delete_rag_document("new", "alpha")
        for store in (a, b):
            assert (await store.search("alpha", [1., 0.], profile_id="p"))[0][0][0] == "far"
    run_with_stores(check)


def test_snapshot_restart_pruned_delta_and_corruption_repair(preview_client, tmp_path):
    async def check(a, b):
        await seed()
        await b.search("alpha", [1., 0.], profile_id="p")
        assert await database.acquire_rag_worker_lease("writer")
        assert await a.checkpoint("writer") == 1
        states = await database.get_rag_faiss_scopes("alpha")
        path = a.root / states[0]["snapshot_path"]
        assert path.exists()
        # Another worker's outdated cache has fallen behind the journal floor.
        await seed(doc="new", vectors=[("new", [1., 0.])])
        assert await a.checkpoint("writer") == 1
        assert len((await b.search("alpha", [1., 0.], profile_id="p"))[0]) == 3
        b.cache.clear()
        assert len((await b.search("alpha", [1., 0.], profile_id="p"))[0]) == 3
        state = (await database.get_rag_faiss_scopes("alpha"))[0]
        (a.root / state["snapshot_path"] / "index.faiss").write_bytes(b"broken")
        b.cache.clear()
        # Checksum rejects bad native input; stored embeddings rebuild all hits.
        assert len((await b.search("alpha", [1., 0.], profile_id="p"))[0]) == 3
        assert await b.checkpoint("writer") == 1
        newest = (await database.get_rag_faiss_scopes("alpha"))[0]
        assert newest["snapshot_path"] != state["snapshot_path"]
        b.cache.clear()
        assert len((await b.search("alpha", [1., 0.], profile_id="p"))[0]) == 3
        # Garbage collection preserves the published snapshot and unrelated files,
        # but reclaims both obsolete checkpoints and abandoned .tmp directories.
        current = a.root / newest["snapshot_path"]
        abandoned = path.parent / ("999-" + "a" * 32 + ".tmp")
        unrelated = path.parent / "user-files"
        abandoned.mkdir()
        unrelated.mkdir()
        old = time.time() - 90000
        for directory in (path, abandoned, unrelated, current):
            os.utime(directory, (old, old))
        await b.collect_garbage("writer")
        assert current.is_dir() and unrelated.is_dir()
        assert not path.exists() and not abandoned.exists()
    run_with_stores(check, directory=tmp_path / "faiss")


def test_publish_failure_keeps_previous_pointer_and_log(preview_client, monkeypatch):
    async def check(a, b):
        await seed()
        assert await database.acquire_rag_worker_lease("writer")
        async def fail(*args):
            return False
        monkeypatch.setattr(database, "publish_rag_faiss_snapshot", fail)
        assert await a.checkpoint("writer") == 0
        state = (await database.get_rag_faiss_scopes("alpha"))[0]
        assert state["snapshot_path"] is None and state["log_floor"] == 0
        assert len((await b.search("alpha", [1., 0.], profile_id="p"))[0]) == 2
    run_with_stores(check)


def test_transaction_rollback_does_not_publish_changes(preview_client):
    async def check(a, b):
        await seed()
        state = (await database.get_rag_faiss_scopes("alpha"))[0]
        with pytest.raises(RuntimeError):
            async with database.get_db() as conn:
                await conn.execute("DELETE FROM rag_chunks WHERE space_id='alpha'")
                raise RuntimeError("rollback")
        after = (await database.get_rag_faiss_scopes("alpha"))[0]
        assert after["revision"] == state["revision"]
        assert len((await a.search("alpha", [1., 0.], profile_id="p"))[0]) == 2
    run_with_stores(check)


def test_invalid_vector_does_not_poison_cache(preview_client):
    async def check(a, b):
        await seed()
        await a.search("alpha", [1., 0.], profile_id="p")
        async with database.get_db() as conn:
            await conn.execute("UPDATE rag_chunks SET embedding='[1,0,0]' "
                               "WHERE space_id='alpha' AND id='near'")
        with pytest.raises(ValueError, match="invalid stored vector"):
            await a.search("alpha", [1., 0.], profile_id="p")
        async with database.get_db() as conn:
            await conn.execute("UPDATE rag_chunks SET embedding='[1,0]' "
                               "WHERE space_id='alpha' AND id='near'")
        assert len((await a.search("alpha", [1., 0.], profile_id="p"))[0]) == 2
    run_with_stores(check)


def test_concurrent_queries_during_deletion(preview_client):
    async def check(a, b):
        await seed()
        tasks = [a.search("alpha", [1., 0.], profile_id="p") for _ in range(8)]
        results = await asyncio.gather(*tasks, database.delete_rag_source("s", "alpha"))
        assert results[-1]
        expected = [("near", 0.), ("far", pytest.approx(math.sqrt(2)))]
        assert all(result[0] == [] or result[0] == expected for result in results[:-1])
        assert (await a.search("alpha", [1., 0.], profile_id="p"))[0] == []
        assert (await b.search("alpha", [1., 0.], profile_id="p"))[0] == []
    run_with_stores(check)
