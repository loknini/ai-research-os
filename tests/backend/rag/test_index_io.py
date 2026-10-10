from __future__ import annotations

import asyncio
import sqlite3
import threading
from types import SimpleNamespace

import aiosqlite

from backend.server.rag import local_embed, service
from scripts import database
from scripts.db.migrations import v0005_rag_index_io
from scripts.db.repos import rag as repo
from .test_preview import preview_client, seed_document


def test_v5_preserves_old_fts_rows_and_indexes_pending_chunks(tmp_path):
    async def check():
        async with aiosqlite.connect(tmp_path / "legacy.db") as conn:
            await conn.execute("CREATE TABLE rag_chunks(id TEXT, space_id TEXT, source_id TEXT, generation_id TEXT, embedding TEXT)")
            await conn.execute("CREATE VIRTUAL TABLE rag_chunks_fts USING fts5(content,chunk_id UNINDEXED,space_id UNINDEXED)")
            await conn.executemany(
                "INSERT INTO rag_chunks_fts(rowid,content,chunk_id,space_id) VALUES(?,?,?,?)",
                [(7, "alpha evidence", "same", "alpha"),
                 (9, "duplicate evidence", "same", "alpha"),
                 (12, "beta evidence", "same", "beta")])
            await v0005_rag_index_io.upgrade(conn)
            await v0005_rag_index_io.validate(conn)
            await conn.commit()
            await conn.execute("VACUUM")
            conn.row_factory = aiosqlite.Row
            unchanged = await (await conn.execute("SELECT rowid,space_id,chunk_id FROM rag_chunks_fts ORDER BY rowid")).fetchall()
            assert [tuple(row) for row in unchanged] == [(7, "alpha", "same"), (9, "alpha", "same"), (12, "beta", "same")]
            await repo._fts_delete_by_chunk_ids(conn, "alpha", ["same"])
            rows = await (await conn.execute("SELECT rowid,space_id FROM rag_chunks_fts")).fetchall()
            assert [tuple(row) for row in rows] == [(12, "beta")]
            await repo._fts_insert_batch(conn, [("new evidence", "new", "alpha")])
            row = await (await conn.execute("SELECT rowid FROM rag_chunks_fts WHERE chunk_id='new'")).fetchone()
            assert row[0] > 12
            plan = await (await conn.execute("EXPLAIN QUERY PLAN DELETE FROM rag_chunks_fts WHERE rowid=13")).fetchall()
            assert any("INDEX 0:=" in row[3] for row in plan)
    asyncio.run(check())


def test_cleanup_preserves_other_space_and_active_generation(preview_client):
    async def check():
        for space in ("alpha", "beta"):
            await seed_document(space, "active", "g1")
            await seed_document(space, "staged", "g2")
            await database.update_rag_source("source", space, active_generation_id="g1")
        assert await database.clear_rag_generation("source", "alpha", "g2", batch_size=2) == 3
        async with database.get_db() as conn:
            rows = await (await conn.execute("SELECT space_id,chunk_id FROM rag_chunks_fts")).fetchall()
            assert len(rows) == 9
            assert not any(row["space_id"] == "alpha" and row["chunk_id"].startswith("staged") for row in rows)
        assert len(await database.get_rag_chunks_for_retrieval("alpha")) == 3
        assert len(await database.get_rag_chunks_for_retrieval("beta")) == 3
        assert await database.clear_rag_chunks("source", "alpha", batch_size=2) == 3
        assert len(await database.get_rag_chunks_for_retrieval("beta")) == 3
    asyncio.run(check())


def test_chunk_cache_batch_rolls_back_together_and_skips_foreign_ids(preview_client, monkeypatch):
    async def check():
        await seed_document("alpha")
        await seed_document("beta")
        batch = [
            {"id": "document-1", "source_id": "source", "chunk_hash": "h1", "embedding": [0.5, 0.5]},
            {"id": "missing", "source_id": "source", "chunk_hash": "foreign", "embedding": [0.2, 0.8]},
        ]
        async def fail(*args):
            raise sqlite3.OperationalError("injected cache failure")
        original = repo._upsert_cached_embeddings_for_conn
        monkeypatch.setattr(repo, "_upsert_cached_embeddings_for_conn", fail)
        assert await database.update_rag_chunk_embeddings("alpha", batch, "profile", cache_vectors=True) == 0
        async with database.get_db() as conn:
            row = await (await conn.execute("SELECT embedding FROM rag_chunks WHERE space_id='alpha' AND id='document-1'")).fetchone()
            assert row[0] is None
        monkeypatch.setattr(repo, "_upsert_cached_embeddings_for_conn", original)
        assert await database.update_rag_chunk_embeddings("alpha", batch, "profile", cache_vectors=True) == 1
        cached = await database.get_cached_rag_embeddings("alpha", "profile", ["h1", "foreign"])
        assert cached == {"h1": [0.5, 0.5]}
        async with database.get_db() as conn:
            foreign = await (await conn.execute("SELECT embedding FROM rag_chunks WHERE space_id='beta' AND id='document-1'")).fetchone()
            assert foreign[0] is None
    asyncio.run(check())


def test_index_progress_does_not_rescan_generation_each_batch(preview_client, tmp_path, monkeypatch):
    path = tmp_path / "many.txt"
    path.write_text("\n\n".join(f"Paragraph {i} about retrieval and document evidence. " * 20 for i in range(6)), encoding="utf-8")
    monkeypatch.setattr(service, "_current_embedding_spec", lambda: {
        "provider": "api", "model": "test", "revision": "", "normalized": True, "query_instruction": ""})
    monkeypatch.setattr(service, "_EMBED_BATCH_API", 1)
    calls = {"state": 0, "embed": 0}
    get_state = database.get_rag_generation_state
    async def counted(*args):
        calls["state"] += 1
        return await get_state(*args)
    async def embed(texts, **kwargs):
        calls["embed"] += 1
        return [[1.0, 0.0] for _ in texts]
    monkeypatch.setattr(database, "get_rag_generation_state", counted)
    monkeypatch.setattr(service, "_embed_texts", embed)
    async def check():
        await database.create_rag_source("s", "alpha", "test", [str(path)], False, ["txt"])
        result = await service.index_source("s", "alpha", [str(path)], False, ["txt"], generation_id="g")
        assert result["status"] == "ready", result
        state = await get_state("s", "alpha", "g")
        assert state["chunkCount"] == state["embeddedCount"] > 3
    asyncio.run(check())
    assert calls["embed"] > 3
    assert calls["state"] == 3


def test_pending_lookup_uses_partial_index(preview_client):
    async def check():
        await seed_document("alpha", generation="g")
        async with database.get_db() as conn:
            plan = await (await conn.execute(
                "EXPLAIN QUERY PLAN SELECT id FROM rag_chunks "
                "WHERE source_id=? AND space_id=? AND generation_id=? "
                "AND embedding IS NULL ORDER BY rowid LIMIT 8",
                ("source", "alpha", "g"))).fetchall()
        assert any("idx_rag_chunks_pending" in row[3] for row in plan)
        pending = await database.get_pending_rag_chunks("source", "alpha", "g", 8)
        assert [row["id"] for row in pending] == ["document-1", "document-2"]
    asyncio.run(check())


def test_benchmark_export_is_readonly_and_scoped_to_active_profile(preview_client):
    async def seed():
        for space in ("alpha", "beta"):
            for doc, generation in (("active", "g1"), ("staged", "g2")):
                await seed_document(space, doc, generation)
                assert await database.update_rag_chunk_embeddings(space, [{
                    "id": f"{doc}-1", "source_id": "source", "embedding": [1.0, 0.0]
                }], "profile") == 1
            await database.update_rag_source("source", space, active_generation_id="g1")
    asyncio.run(seed())
    rows = repo.read_rag_benchmark_vectors(database.DB_PATH, "alpha", "profile")
    assert [row["id"] for row in rows] == ["active-1"]
    assert repo.read_rag_benchmark_vectors(database.DB_PATH, "alpha", "other") == []


def test_cleanup_can_stop_between_batches_without_deleting_remaining_documents(preview_client, monkeypatch):
    event = threading.Event()
    async def yield_and_cancel(_):
        event.set()
    monkeypatch.setattr(repo.asyncio, "sleep", yield_and_cancel)
    async def check():
        await seed_document("alpha", generation="g")
        removed = await database.clear_rag_generation(
            "source", "alpha", "g", batch_size=1, cancel_event=event)
        assert removed == 1
        state = await database.get_rag_generation_state("source", "alpha", "g")
        assert state["chunkCount"] == 2 and state["documentCount"] == 1
    asyncio.run(check())


def test_cpu_thread_limit_configured_before_model_import(monkeypatch):
    import sys
    calls = []
    monkeypatch.setattr(local_embed, "_torch", None)
    monkeypatch.setattr(local_embed, "_transformers", None)
    monkeypatch.setattr(local_embed.os, "cpu_count", lambda: 8)
    monkeypatch.setenv("RAG_CPU_THREADS", "2")
    monkeypatch.setitem(sys.modules, "torch", SimpleNamespace(
        set_num_threads=lambda n: calls.append(("intra", n)),
        set_num_interop_threads=lambda n: calls.append(("inter", n)),
        get_num_threads=lambda: 2))
    monkeypatch.setitem(sys.modules, "transformers", SimpleNamespace())
    local_embed._ensure_imports()
    local_embed._ensure_imports()
    assert calls == [("intra", 2), ("inter", 1)]
    for value, expected in (("bad", 4), ("0", 1), ("999", 8)):
        monkeypatch.setenv("RAG_CPU_THREADS", value)
        assert local_embed._cpu_thread_limit() == expected
