"""Read the same bounded paper evidence for Chat and team inputs."""
from __future__ import annotations

import logging
import sqlite3

from scripts import database

logger = logging.getLogger(__name__)
_PAPER_TEXT_LIMIT = 4000


async def read_paper_evidence(paper_id: str, space_id: str, limit: int, offset: int = 0, *,
                              focus: str = "") -> tuple[dict | None, int]:
    row = await database.get_library_paper_row(paper_id, space_id, _PAPER_TEXT_LIMIT + 1)
    if row is None:
        return None, 0
    abstract, summary = row.get("abstract") or "", row.get("summary") or ""
    paper = {**row, "abstract": abstract[:_PAPER_TEXT_LIMIT], "summary": summary[:_PAPER_TEXT_LIMIT],
             "abstractTruncated": len(abstract) > _PAPER_TEXT_LIMIT,
             "summaryTruncated": len(summary) > _PAPER_TEXT_LIMIT,
             "evidence": [], "evidenceSource": "metadata_only"}
    if abstract or summary:
        paper["evidenceSource"] = "abstract" if abstract else "summary"
    doc_id = f"{row['id']}#pdf"
    matched = []
    try:
        if focus:
            matched = await database.fts_search_chunk_ids(space_id, focus, limit=limit, doc_id=doc_id)
        index = await database.get_rag_document_chunks(
            doc_id, space_id, limit=limit, offset=offset, preferred_ids=matched)
    except (OSError, sqlite3.Error):
        logger.warning("library.paper_index_unavailable", exc_info=True)
        index = None
    total = 0
    if index and index["document"]["section"] == "fulltext" and index["total"]:
        total = index["total"]
        for chunk in index["chunks"]:
            content = chunk["content"]
            if not content.strip():
                continue
            sections = (chunk.get("provenance") or {}).get("sectionPath") or []
            paper["evidence"].append({
                "chunkId": chunk["id"], "pageStart": chunk["pageStart"], "pageEnd": chunk["pageEnd"],
                "sectionPath": [str(s)[:180] for s in sections[:8]],
                "text": content[:1600], "truncated": len(content) > 1600,
            })
        if paper["evidence"]:
            paper["evidenceSource"] = "indexed_pdf"
            if focus:
                paper["focusMatchChunkIds"] = [item["chunkId"] for item in paper["evidence"] if item["chunkId"] in matched]
                paper["evidenceSelection"] = "focus_first" if paper["focusMatchChunkIds"] else "document_order"
    return paper, total
