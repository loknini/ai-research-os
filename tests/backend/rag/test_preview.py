from __future__ import annotations

import asyncio
import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from scripts import database
from backend.server.rag import service
from backend.server.routers import rag, chat


@pytest.fixture
def preview_client(tmp_path, monkeypatch):
    original = database.DATA_DIR, database.DB_PATH
    database.configure_paths(data_dir=tmp_path, db_path=tmp_path / "preview.db")
    asyncio.run(database.init_db())
    monkeypatch.setattr(service, "_current_embedding_spec", lambda: None)
    app = FastAPI()
    app.include_router(rag.router)
    app.include_router(chat.router)
    try:
        with TestClient(app) as client:
            yield client
    finally:
        database.configure_paths(data_dir=original[0], db_path=original[1])


async def seed_document(space, doc_id="document", generation=None, count=3, source="source"):
    await database.ensure_rag_source(source, space, "test", kind="local")
    assert await database.create_rag_document(
        doc_id, space, source, "/test.txt", doc_id + ".txt", "txt",
        100, 2, 100, count, generation_id=generation)
    assert await database.insert_rag_chunks([
        {"id": f"{doc_id}-{i}", "source_id": source, "doc_id": doc_id,
         "chunk_index": i, "content": f"apple retrieval evidence {space} {i}",
         "page_start": 1, "page_end": 2, "char_start": i * 20, "char_end": (i + 1) * 20,
         "embedding": [1.0, 0.0] if i == 0 else None,
         "generation_id": generation, "token_count": 5}
        for i in range(count)
    ], space) == count


def test_preview_pagination_isolation_and_no_vectors(preview_client):
    asyncio.run(seed_document("alpha"))
    asyncio.run(seed_document("bravo"))
    headers = {"X-Space-Key": "alpha"}
    page = preview_client.get("/api/rag/documents/document/chunks?limit=1&offset=1", headers=headers)
    assert page.status_code == 200
    data = page.json()
    assert data["total"] == 3 and data["embeddedCount"] == 1
    assert len(data["chunks"]) == 1 and data["chunks"][0]["chunkIndex"] == 1
    assert "alpha" in data["chunks"][0]["content"]
    assert "embedding" not in data["chunks"][0]
    assert data["chunks"][0]["embedded"] is False
    assert preview_client.get("/api/rag/documents/document/chunks", headers={"X-Space-Key": "other"}).status_code == 404
    assert preview_client.get("/api/rag/documents/document/chunks?limit=101", headers=headers).status_code == 422
    assert preview_client.get("/api/rag/documents/document/chunks").status_code == 400
    for parameter in ("sourceId", "source_id"):
        docs = preview_client.get(f"/api/rag/documents?{parameter}=missing&limit=20", headers=headers).json()
        assert docs["total"] == 0
    assert preview_client.get("/api/rag/documents?limit=1", headers=headers).json()["total"] == 1


def test_only_active_or_running_generation_is_previewable(preview_client):
    async def seed():
        await seed_document("alpha", "active", "active-gen")
        await database.update_rag_source("source", "alpha", active_generation_id="active-gen")
        job = await database.enqueue_rag_index("alpha", "source", ["/test.txt"], False, ["txt"])
        claimed = await database.claim_rag_index_job("test")
        assert claimed["id"] == job
        await database.mark_rag_job_running(job, "alpha")
        generation = await database.ensure_rag_job_generation(job, "alpha")
        await seed_document("alpha", "building", generation)
        await seed_document("alpha", "obsolete", "obsolete-gen")
        return job
    job = asyncio.run(seed())
    headers = {"X-Space-Key": "alpha"}
    active = preview_client.get("/api/rag/documents?sourceId=source&limit=20", headers=headers).json()
    assert [doc["id"] for doc in active["documents"]] == ["active"]
    building = preview_client.get("/api/rag/documents?sourceId=source&limit=20&building=true", headers=headers).json()
    assert [doc["id"] for doc in building["documents"]] == ["building"]
    assert preview_client.get("/api/rag/documents/building/chunks", headers=headers).status_code == 404
    assert preview_client.get("/api/rag/documents/building/chunks?building=true", headers=headers).status_code == 200
    assert preview_client.get("/api/rag/documents/obsolete/chunks?building=true", headers=headers).status_code == 404
    queue = preview_client.get("/api/rag/sources", headers=headers).json()["sources"][0]["queue"]
    assert queue["running"] == 1 and queue["latestJob"]["id"] == job
    assert preview_client.get("/api/rag/sources", headers={"X-Space-Key": "bravo"}).json()["sources"] == []
    asyncio.run(database.finish_rag_index_job(job, "alpha", "cancelled"))
    assert preview_client.get("/api/rag/documents/building/chunks?building=true", headers=headers).status_code == 404


def test_manual_work_bypasses_automatic_backlog_and_promotes_dedupe(preview_client):
    async def check():
        background = await database.enqueue_rag_job(
            "alpha", "papers", "paper_index", {"paper_id": "p1"}, dedupe_key="paper:p1")
        second = await database.enqueue_rag_job(
            "alpha", "papers", "paper_index", {"paper_id": "p2"}, dedupe_key="paper:p2")
        manual = await database.enqueue_rag_index("alpha", "local", ["/test.txt"], False, ["txt"])
        claimed = await database.claim_rag_index_job("test")
        assert claimed["id"] == manual
        await database.finish_rag_index_job(manual, "alpha", "done")
        promoted = await database.enqueue_rag_job(
            "alpha", "papers", "paper_index", {"paper_id": "p2", "priority": "foreground"},
            dedupe_key="paper:p2")
        assert promoted == second
        claimed = await database.claim_rag_index_job("test")
        assert claimed["id"] == second
        assert claimed["payload"]["paper_id"] == "p2"
        await database.finish_rag_index_job(second, "alpha", "done")
        assert (await database.claim_rag_index_job("test"))["id"] == background
    asyncio.run(check())


def test_retrieve_does_not_generate_answer_and_keeps_uncited_hits(preview_client, monkeypatch):
    asyncio.run(seed_document("alpha"))
    monkeypatch.setattr(service.llm_client, "call_llm", lambda *a, **k: pytest.fail("retrieval must not call answer LLM"))
    headers = {"X-Space-Key": "alpha"}
    data = preview_client.post("/api/rag/retrieve", json={
        "question": "apple", "topK": 2, "sourceIds": ["source"]}, headers=headers).json()
    assert data["success"] and len(data["hits"]) == 2
    assert data["mode"] == "keyword" and data["elapsedMs"] >= 0
    assert data["sparseCandidates"] >= 2 and data["hits"][0]["fusionScore"] > 0
    assert "reason" in data and "alpha" in data["hits"][0]["content"]
    empty = preview_client.post("/api/rag/retrieve", json={
        "question": "apple", "sourceIds": []}, headers=headers).json()
    assert empty["hits"] == [] and empty["mode"] == "empty"
    monkeypatch.setattr(service.llm_client, "stream_llm", lambda *a, **k: iter(["answer without a citation"]))
    response = preview_client.post("/api/chat/completions/stream", json={
        "messages": [{"role": "user", "content": "apple"}],
        "rag_enabled": True, "rag_source_ids": ["source"]}, headers=headers)
    events = [json.loads(line[5:].strip()) for line in response.text.splitlines()
              if line.startswith("data:") and line[5:].strip() != "[DONE]"]
    retrieval = next(e for e in events if e["type"] == "rag_retrieval")
    assert len(retrieval["retrieval"]["hits"]) == 3
    citations = next(e for e in events if e["type"] == "rag_sources")
    assert citations["sources"] == []
    assert next(i for i, e in enumerate(events) if e["type"] == "rag_retrieval") < next(
        i for i, e in enumerate(events) if e["type"] == "text")


@pytest.mark.parametrize("backend", ["faiss", "brute", "none"])
def test_retrieval_timings_separate_embedding_and_search(monkeypatch, backend):
    clock = [0.0]
    profile = {"id": "profile", "provider": "local", "model": "test",
               "revision": "fixed", "query_instruction": "", "dims": 2}
    spec = {key: value for key, value in profile.items() if key not in ("id", "dims")}
    chunk = {"id": "c1", "sourceId": "s1", "docId": "d1", "content": "apple",
             "fileName": "test.txt", "filePath": "/test.txt", "fileType": "txt",
             "pageStart": 1, "pageEnd": 1}

    async def get_profile(*args):
        clock[0] += 0.002
        return profile

    async def embed(*args, **kwargs):
        assert kwargs["is_query"] is True
        clock[0] += 0.007
        return [[1.0, 0.0]]

    async def dense(*args, **kwargs):
        clock[0] += 0.011
        return (["c1"], {"c1": 0.9}) if backend == "faiss" else None

    async def sparse(*args, **kwargs):
        clock[0] += 0.013
        return ["c1"]

    async def page(*args, **kwargs):
        if kwargs["after_rowid"] == 0:
            clock[0] += 0.019
            return [{**chunk, "rowId": 1, "embedding": [1.0, 0.0],
                     "embeddingProfileId": "profile"}]
        clock[0] += 0.003
        return []

    async def get_chunks(space, ids):
        assert ids == ["c1"]
        clock[0] += 0.017
        return [chunk]

    monkeypatch.setattr(service.time, "perf_counter", lambda: clock[0])
    monkeypatch.setattr(service, "_current_embedding_spec", lambda: spec if backend != "none" else None)
    monkeypatch.setattr(service, "_embed_texts", embed)
    monkeypatch.setattr(service, "_faiss_dense_candidates", dense)
    monkeypatch.setattr(database, "get_rag_retrieval_profile", get_profile)
    monkeypatch.setattr(database, "fts_search_chunk_ids", sparse)
    monkeypatch.setattr(database, "get_rag_chunks_for_retrieval", page)
    monkeypatch.setattr(database, "get_rag_chunks_by_ids", get_chunks)
    async def vectors(*args):
        return {"c1": [1.0, 0.0]}
    monkeypatch.setattr(database, "get_rag_vectors_by_ids", vectors)

    data = asyncio.run(service.retrieve_details("alpha", "apple"))
    assert data["denseBackend"] == backend
    assert [hit["chunkId"] for hit in data["hits"]] == ["c1"]
    assert data["timingsMs"] == {
        "configurationMs": 2.0,
        "queryEmbeddingMs": 0.0 if backend == "none" else 7.0,
        "vectorSearchMs": 0.0 if backend == "none" else 11.0,
        "keywordSearchMs": 13.0,
        "fallbackScanMs": 22.0 if backend == "brute" else 0.0,
        "fusionMs": 17.0,
        "rerankMs": 0.0,
    }
    assert data["elapsedMs"] == round(sum(data["timingsMs"].values()))
    empty = asyncio.run(service.retrieve_details("alpha", "apple", source_ids=[]))
    assert empty["hits"] == [] and empty["elapsedMs"] == 0
    assert all(value == 0 for value in empty["timingsMs"].values())
