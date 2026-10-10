from __future__ import annotations
import asyncio
from scripts import database
from scripts.db.repos import rag as repo
from .test_preview import preview_client, seed_document


def test_keyword_pages_are_active_scoped_and_do_not_decode_vectors(preview_client, monkeypatch):
    async def check():
        for space in ("alpha", "beta"):
            await seed_document(space, "live", "active")
            await seed_document(space, "old", "old")
            await database.update_rag_source("source", space, active_generation_id="active")
        calls = []
        def invalid_json(*args, **kwargs):
            calls.append(args)
            raise AssertionError("keyword fallback must not decode vector/provenance JSON")
        monkeypatch.setattr(repo.json, "loads", invalid_json)
        first = await database.get_rag_keyword_chunks("alpha", ["source"], limit=2)
        second = await database.get_rag_keyword_chunks("alpha", ["source"], after_rowid=first[-1]["rowId"])
        assert [row["id"] for row in first + second] == ["live-0", "live-1", "live-2"]
        assert all("alpha" in row["content"] for row in first + second)
        assert calls == []
        assert await database.get_rag_keyword_chunks("alpha", []) == []
        assert await database.get_rag_keyword_chunks("alpha", ["other"]) == []
    asyncio.run(check())
