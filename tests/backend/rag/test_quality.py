from __future__ import annotations

import asyncio
from backend.server.rag import cleaning, provenance, quality, rerank, service
from backend.server.services import rag_settings
from backend.server.core import config
from backend.server.routers import settings as settings_router
from scripts import database
from scripts.db.core import get_db
from .test_preview import preview_client, seed_document


PROMO = "→_→\n配套视频教程：https://www.bilibili.com/video/BV1Mh411e7VU\n←_←\n\n→_→\n欢迎去各大电商平台选购纸质版南瓜书《机器学习公式详解第2版》\n←_←"
OPTIONS = rag_settings.RagQualitySettings().model_dump()


def test_cleaning_removes_promotions_but_preserves_body_formula_links_and_code():
    body = "决策树通过特征划分样本。\nH(D) = -sum(p * log(p))\n论文链接：https://arxiv.org/abs/1234.5678\n```text\n配套视频教程：这是代码示例\n```\n`配套视频教程：行内示例`\n    配套视频教程：缩进示例"
    result = cleaning.clean_text(PROMO + "\n" + body)
    assert result["content"] == body
    assert len(result["removedLines"]) == 6
    assert cleaning.clean_text(body)["removedLines"] == []
    assert cleaning.clean_text("→_→\n这是真正的正文\n←_←")["removedLines"] == []
    original = "  正文开头。\r\n" + PROMO.replace("\n", "\r\n") + "\r\n正文结尾。  "
    cleaned = cleaning.clean_text(original)
    metadata = provenance.chunk_provenance(provenance.text_provenance(original, markdown=False), 0, len(original))
    remapped = provenance.remap_cleaned_provenance(metadata, cleaned["retainedRanges"])
    assert len(remapped["sourceSpans"]) == 2
    for span in remapped["sourceSpans"]:
        assert cleaned["content"][span["textStart"]:span["textEnd"]] == original[span["charStart"]:span["charEnd"]]
    assert metadata["sourceSpans"][0]["textEnd"] == len(original)


def test_page_margin_cleaning_preserves_offsets_first_label_and_equations():
    pages = [(i, f"机器学习\n第{i}章 决策树\n各页独有的正文{i}。\nH(D) = -p log p\n{i}\n") for i in range(1, 5)]
    result = cleaning.clean_pages(pages)
    assert result["removedCount"] == 7
    assert "机器学习" in result["pages"][0][1]
    for (number, original), (cleaned_number, cleaned) in zip(pages, result["pages"]):
        assert number == cleaned_number and len(original) == len(cleaned)
        assert f"第{number}章 决策树" in cleaned and "H(D) = -p log p" in cleaned
        assert [i for i, c in enumerate(original) if c == "\n"] == [i for i, c in enumerate(cleaned) if c == "\n"]


def test_all_chunk_inputs_are_cleaned_before_embedding_and_can_be_disabled(monkeypatch):
    text = PROMO + "\n决策树通过特征划分样本。"
    bounds = [(1, 0, len(text))]
    monkeypatch.setattr(service, "effective_quality_settings", lambda: OPTIONS)
    for split in (service.chunk_document, service.chunk_local_document):
        chunks = split(text, bounds)
        assert chunks and all("配套视频教程" not in c["content"] for c in chunks)
        assert any("决策树" in c["content"] for c in chunks)
        assert all(c["char_end"] <= len(text) for c in chunks)
    monkeypatch.setattr(service, "effective_quality_settings", lambda: {**OPTIONS, "cleaningEnabled": False})
    assert "配套视频教程" in service.chunk_document(text, bounds)[0]["content"]


def refine(chunks, cosine=None, options=None, question="什么是决策树？", fused=None):
    return asyncio.run(quality.refine_candidates(question, chunks, fused or {c["id"]: 1/(i+1) for i,c in enumerate(chunks)}, cosine or {}, options or OPTIONS))


def test_rule_rerank_filters_noise_and_irrelevance_deduplicates_and_ranks_evidence():
    original = PROMO + "\n决策树通过特征划分样本。"
    metadata = provenance.chunk_provenance(provenance.text_provenance(original, markdown=False), 0, len(original))
    chunks = [
        {"id": "ad", "content": PROMO},
        {"id": "weak", "content": "这是一个其它领域的概念。"},
        {"id": "semantic", "content": "A tree classifier partitions samples by features."},
        {"id": "right", "content": original, "provenance": metadata},
        {"id": "duplicate", "content": "决策树通过特征划分样本。"},
    ]
    ranked, details = refine(chunks, {"ad": .9, "weak": .1, "semantic": .6, "right": .8, "duplicate": .7})
    assert [c["id"] for c in ranked] == ["right", "semantic"]
    assert ranked[0]["keywordCoverage"] == 1 and "配套视频教程" not in ranked[0]["content"]
    spans = ranked[0]["provenance"]["sourceSpans"]
    assert spans[0]["textStart"] == 0 and spans[0]["charStart"] > 0
    assert all(ranked[0]["content"][s["textStart"]:s["textEnd"]] == original[s["charStart"]:s["charEnd"]] for s in spans)
    assert details["filteredCandidates"] == 3 and details["cleanedCandidates"] == 2
    assert details["needsReindex"]
    assert {c["reason"] for c in details["rejectedCandidates"]} == {"清洗后无正文", "重复正文", "关键词覆盖和向量相关度均未达到门槛"}


def test_cross_encoder_reorders_and_rejects_low_score(monkeypatch):
    calls = []
    def score(question, passages, path):
        calls.append((question, passages, path))
        return [.2, .95]
    monkeypatch.setattr(rerank, "score_pairs", score)
    chunks = [{"id": "first", "content": "决策树简介"}, {"id": "second", "content": "决策树详细解释"}]
    ranked, details = refine(chunks, options={**OPTIONS, "rerankMode": "local", "rerankModel": "/trained/model"})
    assert [c["id"] for c in ranked] == ["second"]
    assert ranked[0]["rerankScore"] == .95
    assert details["rerankMode"] == "local" and details["rerankEvaluated"] == 2
    assert details["filteredCandidates"] == 1 and calls[0][2] == "/trained/model"


def test_cross_encoder_missing_model_falls_back_with_reason():
    chunks = [{"id": "a", "content": "决策树简介"}]
    ranked, details = refine(chunks, options={**OPTIONS, "rerankMode": "local", "rerankModel": ""})
    assert len(ranked) == 1 and details["rerankMode"] == "rules"
    assert "模型目录不存在" in details["rerankFallback"]


def test_off_disables_gates_and_keeps_original_fusion_order():
    chunks = [{"id": "a", "content": "irrelevant text"}, {"id": "b", "content": "决策树正文"}]
    ranked, details = refine(chunks, options={**OPTIONS, "rerankMode": "off"})
    assert [c["id"] for c in ranked] == ["a", "b"] and details["filteredCandidates"] == 0


def test_no_keyword_matches_returns_empty_instead_of_filling_top_k(preview_client):
    asyncio.run(seed_document("alpha"))
    data = preview_client.post("/api/rag/retrieve", json={"question": "unmatchedwordxyz", "topK": 5}, headers={"X-Space-Key": "alpha"}).json()
    assert data["mode"] == "empty" and data["hits"] == []


def test_preview_returns_original_and_cleaned_text(preview_client):
    async def seed():
        await seed_document("alpha", count=1)
        async with get_db() as conn:
            await conn.execute("UPDATE rag_chunks SET content=? WHERE space_id=? AND id=?", (PROMO + "\n决策树正文", "alpha", "document-0"))
            await conn.commit()
    asyncio.run(seed())
    chunk = preview_client.get("/api/rag/documents/document/chunks", headers={"X-Space-Key": "alpha"}).json()["chunks"][0]
    assert "配套视频教程" in chunk["content"] and chunk["cleanedContent"] == "决策树正文"
    assert len(chunk["removedLines"]) == 6


def test_candidate_vectors_only_include_requested_profile_space_and_active_generation(preview_client):
    async def check():
        await seed_document("alpha", "live", "live-gen", count=1)
        await seed_document("alpha", "old", "old-gen", count=1)
        await seed_document("bravo", "live", count=1)
        await database.update_rag_source("source", "alpha", active_generation_id="live-gen")
        async with get_db() as conn:
            await conn.execute("UPDATE rag_chunks SET embedding_profile_id=?", ("profile",))
            await conn.commit()
        assert await database.get_rag_vectors_by_ids("alpha", ["live-0", "old-0"], "profile") == {"live-0": [1., 0.]}
        assert await database.get_rag_vectors_by_ids("alpha", ["live-0"], "other-profile") == {}
        assert await database.get_rag_vectors_by_ids("missing", ["live-0"], "profile") == {}
    asyncio.run(check())


def test_quality_settings_validate_persist_and_require_remote_admin(preview_client, monkeypatch):
    preview_client.app.include_router(settings_router.router)
    monkeypatch.setattr(config, "DB_PATH", database.DB_PATH)
    config.invalidate_llm_cache()
    updates = {}
    monkeypatch.setattr(rag_settings, "_upsert_env", updates.update)
    for _, attr in rag_settings._KEYS.values():
        monkeypatch.setattr(config.settings, attr, getattr(config.settings, attr))
    monkeypatch.setattr(config.settings, "admin_token", "quality-test-token")
    remote = {"X-Forwarded-For": "192.168.1.55"}
    assert preview_client.get("/api/settings/rag", headers=remote).status_code == 403
    allowed = {**remote, "X-Admin-Token": "quality-test-token"}
    assert preview_client.get("/api/settings/rag", headers=allowed).status_code == 200
    for bad in ({"minCosine": 1.1}, {"minKeywordCoverage": -1}, {"rerankCandidates": 101}, {"rerankMode": "unknown"}, {"rerankModel": "path\nINJECT=1"}):
        assert preview_client.post("/api/settings/rag", json=bad, headers=allowed).status_code == 422
    options = {**OPTIONS, "minCosine": .65, "rerankCandidates": 15}
    response = preview_client.post("/api/settings/rag", json=options, headers=allowed)
    assert response.status_code == 200 and response.json()["config"] == options
    assert updates["RAG_MIN_COSINE"] == "0.65"
    assert asyncio.run(database.get_global_config("RAG_MIN_COSINE")) == "0.65"
    assert preview_client.get("/api/settings/rag", headers=allowed).json()["config"] == options
    config.invalidate_llm_cache()
