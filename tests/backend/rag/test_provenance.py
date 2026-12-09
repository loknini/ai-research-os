from __future__ import annotations

import asyncio
import json
import uuid

import pytest

from backend.server.rag import provenance, service
from scripts import database
from .test_preview import preview_client, seed_document


def record(page=1):
    texts = [
        "4 Decision trees",
        "This paragraph explains the construction of decision trees",
        "and continues on the next visual line with useful evidence.",
        "H(D) = -sum(p log p)",
        "model     FID     accuracy",
        "SDXL      24.75   80.1",
        "4.1 Information gain",
        "The next section provides an independent explanation.",
    ]
    lines, cursor = [], 0
    for i, text in enumerate(texts):
        lines.append({"text": text, "rawStart": cursor, "rawEnd": cursor + len(text),
                      "bbox": [40, 30 + 14 * i, 360, 42 + 14 * i], "size": 12,
                      "block": 0 if i < 3 else i, "blockWidth": 320, "dir": (1, 0)})
        cursor += len(text) + 1
    return {"page": page, "raw": "\n".join(texts) + "\n", "lines": lines, "pageLabel": "75",
            "pageWidth": 400, "pageHeight": 600, "rotation": 0}


def test_reconstruction_preserves_formula_table_and_exact_original_positions():
    original = record()
    data = provenance.reconstruct_pdf([original], [(1, original["raw"])],
                                      [[1, "4 Decision trees", 1], [2, "4.1 Information gain", 1]])
    text = data["full_text"]
    assert "decision trees and continues" in text
    assert "\nH(D) = -sum(p log p)\nmodel     FID     accuracy\nSDXL      24.75   80.1\n" in text
    chunks = service.chunk_local_document(text, data["page_boundaries"], provenance=data["provenance"])
    assert len(chunks) == 2
    assert chunks[0]["provenance"]["sectionPath"] == ["4 Decision trees"]
    assert chunks[1]["provenance"]["sectionPath"] == ["4 Decision trees", "4.1 Information gain"]
    for chunk in chunks:
        for span in chunk["provenance"]["sourceSpans"]:
            assert chunk["content"][span["textStart"]:span["textEnd"]] == original["raw"][span["charStart"]:span["charEnd"]]
            assert span["pageLabel"] == "75" and len(span["bbox"]) == 4


def test_no_join_across_columns_blocks_lists_or_indents():
    first = record()["lines"][1]
    continuation = {**record()["lines"][2]}
    assert provenance._joins(first, continuation)
    for changed in (
        {"block": 9},
        {"bbox": [230, 58, 390, 70]},
        {"text": "1. This numbered item must remain an independent item."},
        {"text": "long mathematical expression = sum of every value"},
        {"size": 18},
        {"text": "Long descriptive method name     FID score     accuracy measurement"},
    ):
        assert not provenance._joins(first, {**continuation, **changed})


def test_cross_page_chunks_map_both_pages_and_partial_lines_with_prefix():
    one, two = record(1), record(2)
    # Only keep the paragraph on each page; no headings to force section breaks.
    for item in (one, two):
        item["lines"] = item["lines"][1:3]
        first_offset = item["lines"][0]["rawStart"]
        item["raw"] = item["raw"][first_offset:item["lines"][-1]["rawEnd"] + 1]
        for line in item["lines"]:
            line["rawStart"] -= first_offset
            line["rawEnd"] -= first_offset
    # The first page ends mid-sentence at the bottom of a full-width column.
    for line in one["lines"]:
        line["bbox"][1] += 480
        line["bbox"][3] += 480
    last = one["lines"][-1]
    last["text"] = last["text"].rstrip(".")
    last["rawEnd"] -= 1
    one["raw"] = one["raw"][:last["rawEnd"]] + "\n"
    data = provenance.reconstruct_pdf([one, two], [(1, one["raw"]), (2, two["raw"])], [])
    chunks = service.chunk_document(data["full_text"], data["page_boundaries"], chunk_size=80,
                                    overlap=20, prefix="[body] ", provenance=data["provenance"])
    assert any(c["page_start"] == 1 and c["page_end"] == 2 for c in chunks)
    pages = {1: one["raw"], 2: two["raw"]}
    for chunk in chunks:
        for span in chunk["provenance"]["sourceSpans"]:
            assert span["textStart"] >= len("[body] ")
            assert chunk["content"][span["textStart"]:span["textEnd"]] == pages[span["page"]][span["charStart"]:span["charEnd"]]


def test_masked_noise_has_no_source_span():
    item = record()
    line = item["lines"][1]
    cleaned = item["raw"][:line["rawStart"]] + " " * len(line["text"]) + item["raw"][line["rawEnd"]:]
    data = provenance.reconstruct_pdf([item], [(1, cleaned)], [])
    assert line["text"] not in data["full_text"]
    assert not any(span["charStart"] == line["rawStart"] for span in data["provenance"]["sourceMap"])


def test_markdown_hierarchy_ignores_fenced_code_and_overlap_respects_sections():
    text = "# Chapter\nFirst prose.\n\n## Section\nSecond prose.\n\n```md\n# example, not a heading\n```\n"
    meta = provenance.text_provenance(text, markdown=True)
    chunks = service.chunk_document(text, [(1, 0, len(text))], chunk_size=50, overlap=20, provenance=meta)
    boundary = text.index("## Section")
    assert all(not (c["char_start"] < boundary < c["char_end"]) for c in chunks)
    assert [h["title"] for h in meta["headings"]] == ["Chapter", "Section"]
    assert chunks[-1]["provenance"]["sectionPath"] == ["Chapter", "Section"]


def test_real_pdf_extraction_reads_outline_labels_and_coordinate_mapping(tmp_path):
    fitz = pytest.importorskip("pymupdf")
    path = tmp_path / "provenance.pdf"
    with fitz.open() as doc:
        page = doc.new_page(width=400, height=600)
        page.insert_text((40, 40), "4 Decision trees", fontsize=16)
        page.insert_text((40, 70), "This paragraph contains a sufficiently long first line\nand continues with evidence on the next visual line.", fontsize=12)
        doc.set_toc([[1, "4 Decision trees", 1]])
        doc.set_page_labels([{"startpage": 0, "prefix": "", "style": "D", "firstpagenum": 75}])
        doc.save(path)
    data = service.extract_document(path)
    chunks = service.chunk_local_document(data["full_text"], data["page_boundaries"], provenance=data["provenance"])
    assert chunks[0]["provenance"]["sectionPath"] == ["4 Decision trees"]
    assert chunks[0]["provenance"]["sourceSpans"][0]["pageLabel"] == "75"
    assert "line and continues" in data["full_text"]
    with fitz.open(path) as doc:
        raw = doc[0].get_text("text")
    for chunk in chunks:
        for span in chunk["provenance"]["sourceSpans"]:
            assert raw[span["charStart"]:span["charEnd"]] == chunk["content"][span["textStart"]:span["textEnd"]]


def test_metadata_persists_through_preview_retrieval_citation_and_clone(preview_client, monkeypatch):
    meta = {"version": provenance.VERSION, "sectionPath": ["Chapter", "Section"],
            "sectionSource": "pdf-outline", "offsetBasis": "original-page-text",
            "sourceSpans": [{"page": 1, "pageLabel": "75", "charStart": 0, "charEnd": 5,
                            "textStart": 0, "textEnd": 5, "bbox": [1, 2, 3, 4]}],
            "chunkType": "figure", "regionId": "figure:1:0", "caption": "Figure 1 Example",
            "layoutStatus": "confirmed", "regionBoxes": [{"page": 1, "pageLabel": "75", "bbox": [1, 2, 30, 40]}]}
    async def seed():
        await database.ensure_rag_source("source", "alpha", "source", kind="local")
        assert await database.store_rag_document_chunks({
            "id": "document", "source_id": "source", "file_path": "/test.pdf",
            "file_name": "test.pdf", "file_type": "pdf"
        }, [{"id": "chunk", "doc_id": "document", "source_id": "source",
             "content": "apple retrieval evidence", "page_start": 1, "page_end": 1,
             "char_start": 0, "char_end": 24, "provenance": meta}], "alpha")
    asyncio.run(seed())
    headers = {"X-Space-Key": "alpha"}
    data = preview_client.get("/api/rag/documents/document/chunks", headers=headers).json()
    assert data["chunks"][0]["provenance"] == meta
    hits = preview_client.post("/api/rag/retrieve", headers=headers, json={"question": "apple"}).json()["hits"]
    assert hits[0]["provenance"] == meta
    monkeypatch.setattr(service.llm_client, "call_llm", lambda messages: "Evidence [1]")
    assert asyncio.run(service.answer_with_context("apple", hits, "keyword"))["sources"][0]["provenance"] == meta
    monkeypatch.setattr(service.llm_client, "stream_llm", lambda *args, **kwargs: iter(["Evidence [1]"]))
    response = preview_client.post("/api/chat/completions/stream", headers=headers,
        json={"messages": [{"role": "user", "content": "apple"}], "rag_enabled": True})
    events = [json.loads(line[5:]) for line in response.text.splitlines()
              if line.startswith("data:") and line[5:].strip() != "[DONE]"]
    sources = next(e["sources"] for e in events if e["type"] == "rag_sources")
    assert sources[0]["docId"] == "document" and sources[0]["provenance"] == meta
    async def clone():
        assert await database.clone_rag_document_generation("source", "alpha", "document", "next", preserve_embeddings=False)
        await database.update_rag_source("source", "alpha", active_generation_id="next")
        return await database.get_rag_chunks_by_ids("alpha", [
            str(uuid.uuid5(uuid.NAMESPACE_URL,
                    str(uuid.uuid5(uuid.NAMESPACE_URL, "alpha\0source\0next\0document")) + "\0" + "0"))])
    cloned = asyncio.run(clone())
    assert cloned[0]["provenance"] == meta
    assert asyncio.run(database.get_rag_chunks_for_retrieval("alpha"))[0]["provenance"] == meta


def test_pdf_original_endpoint_is_scoped_and_rejects_changed_files(preview_client, tmp_path):
    path = tmp_path / "original.pdf"
    path.write_bytes(b"%PDF-1.4\nfixture")
    async def seed():
        await seed_document("alpha", count=1)
        async with database.get_db() as conn:
            await conn.execute("UPDATE rag_documents SET file_path=?, file_type='pdf', file_mtime_ns=? WHERE id='document' AND space_id='alpha'",
                               (str(path), path.stat().st_mtime_ns))
    asyncio.run(seed())
    headers = {"X-Space-Key": "alpha"}
    endpoint = "/api/rag/documents/document/file"
    response = preview_client.get(endpoint, headers=headers)
    assert response.status_code == 200 and response.content == path.read_bytes()
    assert response.headers["content-type"] == "application/pdf"
    assert preview_client.get(endpoint, headers={"X-Space-Key": "other"}).status_code == 404
    assert preview_client.get(endpoint).status_code == 400
    assert preview_client.get("/api/rag/documents/missing/file", headers=headers).status_code == 404
    import os
    stat = path.stat()
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1000000000))
    assert preview_client.get(endpoint, headers=headers).status_code == 409


def test_v3_upgrade_keeps_old_chunks_and_history(tmp_path, monkeypatch):
    original = database.DATA_DIR, database.DB_PATH
    database.configure_paths(data_dir=tmp_path, db_path=tmp_path / "upgrade.db")
    registry = database.build_migrations
    expected_history = []

    def migrations_to_v3(*args, **kwargs):
        migrations = registry(*args, **kwargs)
        expected_history.extend((m.version, m.checksum) for m in migrations)
        return migrations[:3]

    async def check():
        monkeypatch.setattr(database, "build_migrations", migrations_to_v3)
        await database.init_db()
        async with database.get_db() as conn:
            await conn.execute("INSERT INTO rag_chunks(id,space_id,source_id,doc_id,chunk_index,content) VALUES('old','alpha','s','d',0,'old evidence')")
            before = await (await conn.execute("SELECT version, checksum FROM schema_migrations ORDER BY version")).fetchall()
        monkeypatch.setattr(database, "build_migrations", registry)
        await database.init_db()
        await database.init_db()
        async with database.get_db() as conn:
            after = await (await conn.execute("SELECT version, checksum FROM schema_migrations ORDER BY version")).fetchall()
            row = await (await conn.execute("SELECT content,provenance FROM rag_chunks WHERE id='old'")).fetchone()
        assert [tuple(r) for r in before] == [tuple(r) for r in after[:3]]
        assert [tuple(r) for r in after] == expected_history
        assert row["content"] == "old evidence" and row["provenance"] is None
    try:
        asyncio.run(check())
    finally:
        database.configure_paths(data_dir=original[0], db_path=original[1])


def test_plain_text_only_formula_glyphs_are_not_lost(monkeypatch):
    from types import SimpleNamespace
    raw = "z\u0bcd\nLong prose remains available as original evidence.\n"
    textpage = SimpleNamespace(
        extractText=lambda: raw,
        extractDICT=lambda: {"blocks": [{"type": 0, "lines": [
            {"bbox": [10, 10, 30, 20], "spans": [{"text": "z", "size": 12}]},
            {"bbox": [10, 30, 300, 40], "spans": [{"text": raw.splitlines()[1], "size": 12}]},
        ]}]})
    page = SimpleNamespace(number=0, rotation=0, cropbox=SimpleNamespace(width=400, height=600),
                           get_label=lambda: "", get_textpage=lambda **kw: textpage)
    item = provenance.read_pdf_page(page)
    result = provenance.reconstruct_pdf([item], [(1, raw)], [])
    assert "z\u0bcd" in result["full_text"]
    for span in result["provenance"]["sourceMap"]:
        assert result["full_text"][span["start"]:span["end"]] == raw[span["charStart"]:span["charEnd"]]


def test_local_indexing_wires_metadata_into_stored_chunks(preview_client, tmp_path):
    path = tmp_path / "sample.md"
    path.write_text("# Chapter\n\n## Section\nUseful apple evidence for retrieval.\n", encoding="utf-8")
    async def check():
        await database.ensure_rag_source("source", "alpha", "source", kind="local")
        result = await service.index_source("source", "alpha", [str(path)], False, ["md"])
        assert result["status"] == "ready"
        docs = await database.get_rag_documents("alpha", "source")
        chunks = await database.get_rag_document_chunks(docs[0]["id"], "alpha")
        body = next(c for c in chunks["chunks"] if "apple" in c["content"])
        assert body["provenance"]["sectionPath"] == ["Chapter", "Section"]
        assert body["provenance"]["sourceSpans"]
    asyncio.run(check())


def test_same_prose_with_new_page_labels_refreshes_provenance(preview_client, tmp_path):
    import os
    fitz = pytest.importorskip("pymupdf")
    path = tmp_path / "labels.pdf"
    def write(label):
        with fitz.open() as pdf:
            page = pdf.new_page()
            page.insert_text((40, 50), "Identical apple retrieval evidence.")
            pdf.set_page_labels([{"startpage": 0, "prefix": "", "style": "D", "firstpagenum": label}])
            pdf.save(path)
    async def check():
        write(75)
        await database.ensure_rag_source("source", "alpha", "source", kind="local")
        assert (await service.index_source("source", "alpha", [str(path)], False, ["pdf"]))["status"] == "ready"
        docs = await database.get_rag_documents("alpha", "source")
        first = await database.get_rag_document_chunks(docs[0]["id"], "alpha")
        before = first["chunks"][0]
        stamp = path.stat().st_mtime_ns
        write(76)
        os.utime(path, ns=(stamp + 1000000000, stamp + 1000000000))
        result = await service.index_source("source", "alpha", [str(path)], False, ["pdf"])
        assert result["status"] == "ready" and result["reused_files"] == 0
        docs = await database.get_rag_documents("alpha", "source")
        second = await database.get_rag_document_chunks(docs[0]["id"], "alpha")
        after = second["chunks"][0]
        assert before["content"] == after["content"]
        assert before["provenance"]["sourceSpans"][0]["pageLabel"] == "75"
        assert after["provenance"]["sourceSpans"][0]["pageLabel"] == "76"
    asyncio.run(check())


def split_block_page():
    from types import SimpleNamespace
    texts = [
        "过拟合是由于模型的学习能力相对于数据来说过于强大，学习能力相",
        "对于数据来说过于低下，这里继续解释正文并保持原文对应关系。",
        "这段解释到此结束，下一段另起一行。",
        "下一段没有首行缩进，也仍然必须与前一个短末行保持段落分隔。",
        "这是下一段继续的正文内容，应该连接相邻的视觉行。",
        "H(D) = -sum(p log p)",
        "model     FID     accuracy",
    ]
    boxes = [[77, 100, 539, 112], [56, 117, 539, 129], [56, 134, 270, 146],
             [56, 151, 539, 163], [56, 168, 360, 180],
             [190, 200, 330, 212], [56, 230, 400, 242]]
    raw = "\n".join(texts) + "\n"
    blocks = [{"type": 0, "lines": [{"bbox": box, "dir": (0.9999995, 0.0010143),
               "spans": [{"text": text, "size": 10.5}]}]} for text, box in zip(texts, boxes)]
    textpage = SimpleNamespace(extractText=lambda: raw, extractDICT=lambda: {"blocks": blocks})
    return SimpleNamespace(number=0, rotation=0, cropbox=SimpleNamespace(width=595, height=842),
                           get_label=lambda: "5", get_textpage=lambda **kw: textpage)


def test_split_drawing_blocks_join_prose_with_ocr_rotation_and_keep_paragraphs():
    item = provenance.read_pdf_page(split_block_page())
    assert len({line["block"] for line in item["lines"]}) == 7
    data = provenance.reconstruct_pdf([item], [(1, item["raw"])], [])
    text = data["full_text"]
    assert "学习能力相对于数据" in text
    assert "对应关系。这段解释" in text
    assert "另起一行。\n下一段" in text
    assert "段落分隔。这是下一段" in text
    assert "\nH(D) = -sum(p log p)\nmodel     FID     accuracy" in text
    assert "".join(text.split()) == "".join(item["raw"].split())
    chunks = service.chunk_local_document(text, data["page_boundaries"], provenance=data["provenance"])
    for chunk in chunks:
        for span in chunk["provenance"]["sourceSpans"]:
            assert chunk["content"][span["textStart"]:span["textEnd"]] == item["raw"][span["charStart"]:span["charEnd"]]
            assert span["page"] == 1 and span["pageLabel"] == "5" and len(span["bbox"]) == 4


def test_geometric_prose_join_rejects_columns_new_indents_gaps_and_vertical_text():
    item = provenance.read_pdf_page(split_block_page())
    first, second = item["lines"][:2]
    assert provenance._joins(first, second)
    # Returning from the first-line indent is a continuation. Moving into a
    # positive two-character indent is a new paragraph even after a full line.
    body = {**first, "bbox": [56, 100, 539, 112]}
    for changed in (
        {"bbox": [350, 117, 595, 129]},
        {"bbox": [77, 117, 539, 129]},
        {"bbox": [56, 150, 539, 162]},
        {"dir": (0, 1)},
        {"dir": (.9, .435)},
        {"size": 16},
        {"heading": True},
        {"text": "1. This numbered list item is intentionally kept separate."},
    ):
        assert not provenance._joins(body, {**second, **changed}), changed
    assert not provenance._joins({**body, "bbox": [56, 100, 270, 112]}, second)
    # Unknown-layout fallbacks cannot gain permission to cross text blocks.
    assert not provenance._joins({**first, "flowRight": None}, second)


def test_inline_chinese_inequality_is_prose_but_standalone_formula_is_not():
    item = provenance.read_pdf_page(split_block_page())
    first = {**item["lines"][0], "text": "其中正则化参数 A > 0，下面继续解释为什么能够缓解过拟合。"}
    assert provenance._prose(first)
    assert not provenance._prose({**first, "text": "A > 0"})
    assert not provenance._prose({**first, "text": "H(D) = -sum(p log p)"})


def test_short_terminal_prose_joins_but_short_heading_stays_separate():
    item = provenance.read_pdf_page(split_block_page())
    first, second = item["lines"][:2]
    short = {**second, "text": "本章便会轻松许多。", "bbox": [56, 117, 170, 129]}
    assert not provenance._prose(short)
    assert provenance._joins(first, short)
    assert provenance._joins(first, {**short, "text": "is available."})
    assert not provenance._joins(first, {**short, "text": "References"})
    assert not provenance._joins(first, {**short, "text": "评估方法"})


def test_wide_caption_does_not_break_existing_native_block_continuation():
    first = {**record()["lines"][1], "flowRight": 595}
    second = {**record()["lines"][2], "flowRight": 595}
    assert provenance._joins(first, second)


def test_old_active_chunk_signature_is_reparsed_in_a_new_build(preview_client, tmp_path, monkeypatch):
    path = tmp_path / "unchanged.md"
    path.write_text("# Chapter\n\nUseful research evidence with source mappings.", encoding="utf-8")
    extract = service.extract_document
    calls = []
    def count(path, **kwargs):
        calls.append(path)
        return extract(path, **kwargs)
    async def check():
        await database.ensure_rag_source("source", "alpha", "source", kind="local")
        assert (await service.index_source("source", "alpha", [str(path)], False, ["md"],
            generation_id="old"))["status"] == "ready"
        async with database.get_db() as conn:
            await conn.execute("UPDATE rag_documents SET index_signature=? WHERE space_id=? AND source_id=?",
                (service._LOCAL_INDEX_SIGNATURE.replace(provenance.VERSION, "paragraph-source-v2"),
                 "alpha", "source"))
        monkeypatch.setattr(service, "extract_document", count)
        result = await service.index_source("source", "alpha", [str(path)], False, ["md"],
            generation_id="new")
        assert result["status"] == "ready" and result["reused_files"] == 0
        assert calls == [path]
        docs = await database.get_rag_documents("alpha", "source")
        chunks = await database.get_rag_document_chunks(docs[0]["id"], "alpha")
        assert docs[0]["indexSignature"] == service._LOCAL_INDEX_SIGNATURE
        assert chunks["chunks"][0]["provenance"]["version"] == provenance.VERSION
    asyncio.run(check())


def test_resume_rejects_staging_from_old_chunk_rules(preview_client):
    async def check():
        await seed_document("alpha", "active", "old-active")
        await seed_document("alpha", "staged", "staging")
        await database.update_rag_source("source", "alpha", active_generation_id="old-active")
        async with database.get_db() as conn:
            await conn.execute("UPDATE rag_documents SET index_signature='old-paragraph-rules' "
                               "WHERE space_id='alpha' AND generation_id='staging'")
        result = await service.index_source("source", "alpha", ["/missing"], False, ["pdf"],
            generation_id="staging")
        assert result["status"] == "failed" and "切片规则已更新" in result["error"]
        source = await database.get_rag_source("source", "alpha")
        assert source["status"] == "failed" and source["activeGenerationId"] == "old-active"
        state = await database.get_rag_generation_state("source", "alpha", "staging")
        assert state["indexSignatures"] == ["old-paragraph-rules"]
        assert state["chunkCount"] == 3
    asyncio.run(check())


def test_split_section_number_stays_with_its_heading_not_previous_chunk():
    item = record()
    number, title = item["lines"][6], item["lines"][7]
    number.update(text="4.1", rawEnd=number["rawStart"] + 3, block=10, bbox=[40, 114, 60, 126])
    title.update(text="Information gain", block=10, bbox=[72, 114, 168, 126])
    # Rebuild native offsets as the two adjacent PDF objects occur on one visual line.
    item["raw"] = ""
    for line in item["lines"]:
        line["rawStart"] = len(item["raw"])
        item["raw"] += line["text"] + "\n"
        line["rawEnd"] = len(item["raw"]) - 1
    data = provenance.reconstruct_pdf([item], [(1, item["raw"])],
                                      [[1, "4 Decision trees", 1], [2, "Information gain", 1]])
    assert "4.1 Information gain" in data["full_text"]
    chunks = service.chunk_local_document(data["full_text"], data["page_boundaries"],
                                         provenance=data["provenance"])
    assert not chunks[0]["content"].rstrip().endswith("4.1")
    assert chunks[-1]["content"].lstrip().startswith("4.1 Information gain")
    assert chunks[-1]["provenance"]["sectionPath"] == ["4 Decision trees", "Information gain"]
    for chunk in chunks:
        for span in chunk["provenance"]["sourceSpans"]:
            assert chunk["content"][span["textStart"]:span["textEnd"]] == item["raw"][span["charStart"]:span["charEnd"]]


def test_layout_failure_fallback_does_not_map_masked_noise():
    item = record()
    item["lines"] = []
    line = item["raw"].splitlines(keepends=True)[0]
    cleaned = " " * (len(line) - 1) + "\n" + item["raw"][len(line):]
    result = provenance.reconstruct_pdf([item], [(1, cleaned)], [])
    for span in result["provenance"]["sourceMap"]:
        assert span["charStart"] >= len(line)
        assert result["full_text"][span["start"]:span["end"]] == item["raw"][span["charStart"]:span["charEnd"]]
