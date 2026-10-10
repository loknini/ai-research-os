from __future__ import annotations

import asyncio
import multiprocessing
import threading
import time
from pathlib import Path

import pytest

from backend.server.rag import pipeline, service
from scripts import database
from .test_preview import preview_client, seed_document

SPEC = {"provider": "api", "model": "pipeline-test", "revision": "v1",
        "normalized": True, "query_instruction": ""}


def test_prefetch_applies_backpressure_and_closes_when_consumer_stops():
    async def check():
        read = []
        third = asyncio.Event()
        async def reader(item):
            read.append(item)
            if len(read) == 3:
                third.set()
            return item
        async with pipeline.BoundedPrefetch(range(100), reader, capacity=2) as prefetch:
            iterator = prefetch.__aiter__()
            assert await anext(iterator) == (0, 0)
            await asyncio.wait_for(third.wait(), 2)
            await asyncio.sleep(.02)
            assert read == [0, 1, 2]
            assert prefetch.queue.qsize() == 2
        assert prefetch.task.done()
    asyncio.run(check())


def test_prefetch_reader_failure_reaches_consumer():
    async def check():
        async def reader(item):
            raise ValueError("parser failed")
        with pytest.raises(ValueError, match="parser failed"):
            async with pipeline.BoundedPrefetch([1], reader) as prefetch:
                async for _ in prefetch:
                    pytest.fail("unexpected item")
        assert prefetch.task.done()
    asyncio.run(check())


def test_real_pdf_extraction_overlaps_embedding_and_keeps_one_writer(
        preview_client, tmp_path, monkeypatch):
    fitz = pytest.importorskip("pymupdf")
    paths = []
    for i in range(2):
        path = tmp_path / f"{i}.pdf"
        with fitz.open() as doc:
            page = doc.new_page()
            page.insert_text((72, 72), f"Document {i} contains research evidence about emotional images.")
            doc.save(path)
        paths.append(path)
    first_embedded, second_started = threading.Event(), threading.Event()
    second_finished = threading.Event()
    checkpoints, writer_threads = [], []
    coordinator_thread = threading.get_ident()
    parse = pipeline.PdfExtractor.parse
    async def blocked_second(self, path, cleaning_enabled):
        if path == paths[1]:
            second_started.set()
            assert await asyncio.to_thread(first_embedded.wait, 5), "embedding waited for all PDFs"
        result = await parse(self, path, cleaning_enabled)
        if path == paths[1]:
            second_finished.set()
        return result
    calls = []
    async def embed(texts, **kwargs):
        assert threading.get_ident() != coordinator_thread
        if not calls:
            assert second_started.wait(5), "parser did not run during inference"
            assert not second_finished.is_set()
            first_embedded.set()
        calls.extend(texts)
        return [[1., 0.] for _ in texts]
    async def save_checkpoint(job, space, **kwargs):
        checkpoints.append((kwargs["phase"], dict(kwargs["checkpoint"])))
        return True
    store = database.store_rag_document_chunks
    update = database.update_rag_chunk_embeddings
    async def store_on_coordinator(*args, **kwargs):
        writer_threads.append(threading.get_ident())
        return await store(*args, **kwargs)
    async def embed_on_coordinator(*args, **kwargs):
        writer_threads.append(threading.get_ident())
        return await update(*args, **kwargs)
    monkeypatch.setattr(pipeline.PdfExtractor, "parse", blocked_second)
    monkeypatch.setattr(service, "_current_embedding_spec", lambda: SPEC)
    monkeypatch.setattr(service, "_embed_texts", embed)
    monkeypatch.setattr(database, "update_rag_job_checkpoint", save_checkpoint)
    monkeypatch.setattr(database, "store_rag_document_chunks", store_on_coordinator)
    monkeypatch.setattr(database, "update_rag_chunk_embeddings", embed_on_coordinator)
    children = {p.pid for p in multiprocessing.active_children()}
    async def check():
        await seed_document("alpha", "old", "old")
        await database.update_rag_source("source", "alpha", active_generation_id="old")
        result = await service.index_source("source", "alpha", [str(p) for p in paths],
            False, ["pdf"], generation_id="new", job_id="trial")
        assert result["status"] == "ready", result
        state = await database.get_rag_generation_state("source", "alpha", "new")
        assert state["documentCount"] == 2
        assert state["embeddedCount"] == state["chunkCount"] == 2
        documents = await database.get_rag_documents("alpha", "source")
        chunks = await database.get_rag_document_chunks(documents[0]["id"], "alpha")
        assert chunks["chunks"][0]["provenance"]
    asyncio.run(check())
    assert writer_threads and set(writer_threads) == {coordinator_thread}
    assert any(phase == "pipeline" and c["embeddedChunks"] > 0 and c["processedFiles"] < 2
               for phase, c in checkpoints)
    assert not ({p.pid for p in multiprocessing.active_children()} - children)


def test_pdf_cancel_reaps_parser_and_preserves_old_index(preview_client, tmp_path, monkeypatch):
    fitz = pytest.importorskip("pymupdf")
    path = tmp_path / "one.pdf"
    with fitz.open() as doc:
        doc.new_page().insert_text((72, 72), "A document with retrieval evidence.")
        doc.save(path)
    event = threading.Event()
    async def embed(texts, **kwargs):
        event.set()
        return [[1., 0.] for _ in texts]
    monkeypatch.setattr(service, "_current_embedding_spec", lambda: SPEC)
    monkeypatch.setattr(service, "_embed_texts", embed)
    children = {p.pid for p in multiprocessing.active_children()}
    async def check():
        await seed_document("alpha", "old", "old")
        await database.update_rag_source("source", "alpha", active_generation_id="old")
        result = await service.index_source("source", "alpha", [str(path)], False, ["pdf"],
            generation_id="new", cancel_event=event)
        assert result["status"] == "cancelled"
        assert (await database.get_rag_source("source", "alpha"))["activeGenerationId"] == "old"
        state = await database.get_rag_generation_state("source", "alpha", "new")
        assert state["chunkCount"] == 1 and state["embeddedCount"] == 0
        assert result["cleanup_deferred"]
        assert all(chunk["generationId"] == "old"
                   for chunk in await database.get_rag_chunks_for_retrieval("alpha"))
        monkeypatch.setattr(service, "_current_embedding_spec", lambda: None)
        result = await service.index_source("source", "alpha", [str(path)], False, ["pdf"],
            generation_id="next")
        assert result["status"] == "ready", result
        assert (await database.get_rag_generation_state("source", "alpha", "new"))["chunkCount"] == 0
    asyncio.run(check())
    assert not ({p.pid for p in multiprocessing.active_children()} - children)


def test_pipeline_failure_stops_prefetch_and_resume_finishes(
        preview_client, tmp_path, monkeypatch):
    paths = []
    for i in range(8):
        path = tmp_path / f"{i}.txt"
        path.write_text(f"Document {i} has retrieval evidence. " * 100, encoding="utf-8")
        paths.append(str(path))
    calls = []
    async def interrupted(texts, **kwargs):
        calls.extend(texts)
        return [[1., 0.]] if len(calls) == 1 else None
    async def recovered(texts, **kwargs):
        return [[1., 0.] for _ in texts]
    monkeypatch.setattr(service, "_current_embedding_spec", lambda: SPEC)
    monkeypatch.setattr(service, "_EMBED_BATCH_API", 1)
    monkeypatch.setattr(service, "_embed_texts", interrupted)
    async def check():
        await seed_document("alpha", "old", "old")
        await database.update_rag_source("source", "alpha", active_generation_id="old")
        result = await asyncio.wait_for(service.index_source("source", "alpha", paths,
            False, ["txt"], generation_id="new"), 5)
        assert result["status"] == "failed", result
        assert (await database.get_rag_source("source", "alpha"))["activeGenerationId"] == "old"
        state = await database.get_rag_generation_state("source", "alpha", "new")
        assert state["embeddedCount"] == 1 < state["chunkCount"]
        monkeypatch.setattr(service, "_embed_texts", recovered)
        result = await service.index_source("source", "alpha", paths, False, ["txt"],
            generation_id="new")
        assert result["status"] == "ready", result
        state = await database.get_rag_generation_state("source", "alpha", "new")
        assert state["documentCount"] == 8 and state["embeddedCount"] == state["chunkCount"]
    asyncio.run(check())


def test_vector_write_failure_keeps_staging_invisible(preview_client, tmp_path, monkeypatch):
    path = tmp_path / "one.txt"
    path.write_text("Evidence for retrieval.", encoding="utf-8")
    async def embed(texts, **kwargs): return [[1., 0.] for _ in texts]
    async def fail(*args, **kwargs): return 0
    monkeypatch.setattr(service, "_current_embedding_spec", lambda: SPEC)
    monkeypatch.setattr(service, "_embed_texts", embed)
    monkeypatch.setattr(database, "update_rag_chunk_embeddings", fail)
    async def check():
        await seed_document("alpha", "old", "old")
        await database.update_rag_source("source", "alpha", active_generation_id="old")
        result = await service.index_source("source", "alpha", [str(path)], False, ["txt"],
            generation_id="new")
        assert result["status"] == "failed" and result["error"] == "向量断点落库失败"
        source = await database.get_rag_source("source", "alpha")
        assert source["activeGenerationId"] == "old"
        assert source["status"] == "failed" and source["error"] == result["error"]
    asyncio.run(check())


@pytest.mark.parametrize("configured", [False, True], ids=["no-model", "initial-embedding-failure"])
def test_keyword_fallback_reports_parse_progress(preview_client, tmp_path, monkeypatch, configured):
    paths = []
    for i in range(3):
        path = tmp_path / f"{i}.txt"
        path.write_text(f"Document {i} contains useful retrieval evidence.", encoding="utf-8")
        paths.append(str(path))
    progress, checkpoints, calls = [], [], []
    update = database.update_rag_source
    async def record_progress(*args, **kwargs):
        if "progress" in kwargs:
            progress.append(kwargs["progress"])
        return await update(*args, **kwargs)
    async def checkpoint(job, space, **kwargs):
        checkpoints.append((kwargs["phase"], dict(kwargs["checkpoint"])))
        return True
    async def unavailable(texts, **kwargs):
        calls.append(texts)
        return None
    monkeypatch.setattr(service, "_current_embedding_spec", lambda: SPEC if configured else None)
    monkeypatch.setattr(service, "_embed_texts", unavailable)
    monkeypatch.setattr(database, "update_rag_source", record_progress)
    monkeypatch.setattr(database, "update_rag_job_checkpoint", checkpoint)
    async def check():
        await database.create_rag_source("source", "alpha", "test", paths, False, ["txt"])
        result = await service.index_source("source", "alpha", paths, False, ["txt"],
            generation_id="new", job_id="trial")
        assert result["status"] == "ready" and result["embed_mode"] == "keyword"
        assert result["doc_count"] == 3
    asyncio.run(check())
    assert any(5 < value < 95 for value in progress)
    assert progress == sorted(progress)
    assert any(phase == "extracting" and c.get("processedFiles") == 3 for phase, c in checkpoints)
    assert len(calls) == int(configured)


def test_invalid_pdf_is_skipped_while_other_pdf_is_embedded(preview_client, tmp_path, monkeypatch):
    fitz = pytest.importorskip("pymupdf")
    invalid, valid = tmp_path / "invalid.pdf", tmp_path / "valid.pdf"
    invalid.write_bytes(b"not a PDF")
    with fitz.open() as doc:
        doc.new_page().insert_text((72, 72), "Valid research evidence survives a corrupt neighbouring PDF.")
        doc.save(valid)
    async def embed(texts, **kwargs): return [[1., 0.] for _ in texts]
    monkeypatch.setattr(service, "_current_embedding_spec", lambda: SPEC)
    monkeypatch.setattr(service, "_embed_texts", embed)
    async def check():
        paths = [str(invalid), str(valid)]
        await database.create_rag_source("source", "alpha", "test", paths, False, ["pdf"])
        result = await service.index_source("source", "alpha", paths, False, ["pdf"],
            generation_id="new")
        assert result["status"] == "partial" and result["skipped"] == 1
        assert result["doc_count"] == result["chunk_count"] == 1
        state = await database.get_rag_generation_state("source", "alpha", "new")
        assert state["embeddedCount"] == 1
    asyncio.run(check())


def _slow_pdf_worker(marker, cleaning_enabled):
    # A real spawned worker, held mid-parse so cleanup cannot pass by merely closing an idle pool.
    Path(marker).write_text("started", encoding="utf-8")
    time.sleep(30)


@pytest.mark.parametrize("cancel_task", [False, True], ids=["cancel-event", "cancel-coroutine"])
def test_inflight_pdf_worker_is_terminated(tmp_path, monkeypatch, cancel_task):
    marker = tmp_path / "parser-started"
    event = threading.Event()
    children = {p.pid for p in multiprocessing.active_children()}
    monkeypatch.setattr(pipeline, "extract_and_chunk", _slow_pdf_worker)
    async def parse():
        async with pipeline.PdfExtractor(event) as reader:
            await reader.parse(marker, True)
    async def check():
        task = asyncio.create_task(parse())
        try:
            async with asyncio.timeout(10):
                while not marker.exists():
                    await asyncio.sleep(.02)
            if cancel_task:
                task.cancel()
                expected = asyncio.CancelledError
            else:
                event.set()
                expected = pipeline.PipelineCancelled
            with pytest.raises(expected):
                await asyncio.wait_for(task, 5)
        finally:
            if not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
    asyncio.run(check())
    assert not ({p.pid for p in multiprocessing.active_children()} - children)
