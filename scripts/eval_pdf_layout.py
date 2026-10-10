"""Read-only PDF layout trial: frozen pages, source checks and optional dense retrieval.

The reference uses native PDF object order with paragraph joins; it is not a
snapshot of the production index. Retrieval (dense, then optional rule scoring) is a small closed-corpus diagnostic,
not an accuracy evaluation or a production hybrid/reranker benchmark.
"""
from __future__ import annotations

import argparse
import asyncio
import copy
import json
from pathlib import Path
import time

from backend.server.rag import provenance, service
from backend.server.rag.cleaning import clean_pages
from .eval_pdf_provenance import samples, validate_document


def native_reference(records, cleaned, outline):
    """Reference paragraph reconstruction, with no layout region classification."""
    records = copy.deepcopy(records)
    anchors = provenance._outline_anchors(records, outline)
    parts, bounds, mapping, headings = [], [], [], []
    pos = 0
    for record, (number, text) in zip(records, cleaned):
        if parts:
            parts.append("\n")
            pos += 1
        page_start, previous = pos, None
        page_anchors = sorted(anchors.get(number, []), key=lambda h: h["rawStart"])
        at = 0
        for line in record["lines"]:
            start, end = line["rawStart"], line["rawEnd"]
            value = text[start:end]
            if not value.strip():
                previous = None
                continue
            while at < len(page_anchors) and page_anchors[at]["rawStart"] <= start:
                headings.append({**page_anchors[at], "start": pos})
                at += 1
                previous = None
            sep = "" if pos == page_start else " " if previous and provenance._same_heading_line(previous, line) else (
                provenance._separator(previous["text"], value) if previous and provenance._joins(previous, line) else "\n")
            parts.append(sep)
            pos += len(sep)
            mapping.append({**{k: record[k] for k in ("page", "pageLabel", "pageWidth", "pageHeight", "rotation")},
                            "start": pos, "end": pos + len(value), "charStart": start, "charEnd": end, "bbox": line["bbox"]})
            parts.append(value)
            pos += len(value)
            previous = {**line, "text": value}
        bounds.append((number, page_start, pos))
    return {"full_text": "".join(parts), "page_boundaries": bounds,
            "provenance": {"version": "native-paragraph-reference", "headings": headings, "sourceMap": mapping}}


def main():
    import pymupdf
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, required=True)
    parser.add_argument("--add-pages", action="append", default=[])
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--model", type=Path, help="Optional existing local model directory; no download.")
    args = parser.parse_args()
    all_chunks = {"nativeReference": [], "layout": []}
    documents, checks = [], []
    for doc in samples(args.directory, args.add_pages):
        rows, new, new_chunks = validate_document(doc)
        checks.extend(rows)
        with pymupdf.open(doc["path"]) as pdf:
            started = time.perf_counter()
            records = [provenance.read_pdf_page(pdf[n - 1]) for n in doc["pages"]]
            cleaned = clean_pages([(r["page"], r["raw"]) for r in records], clean_margins=False)["pages"]
            read_ms = (time.perf_counter() - started) * 1000
            started = time.perf_counter()
            old = native_reference(records, cleaned, pdf.get_toc())
            old_chunks = service.chunk_local_document(old["full_text"], old["page_boundaries"], provenance=old["provenance"])
            old_ms = (time.perf_counter() - started) * 1000
            started = time.perf_counter()
            layout_data = provenance.reconstruct_pdf(records, cleaned, pdf.get_toc())
            service.chunk_local_document(layout_data["full_text"], layout_data["page_boundaries"], provenance=layout_data["provenance"])
            new_ms = (time.perf_counter() - started) * 1000
        for variant, chunks in [("nativeReference", old_chunks), ("layout", new_chunks)]:
            all_chunks[variant].extend({"doc": doc["id"], "pages": [c["page_start"], c["page_end"]],
                "type": c["provenance"].get("chunkType", "mixed"),
                "caption": c["provenance"].get("caption"), "content": c["content"],
                "sectionPath": c["provenance"]["sectionPath"]} for c in chunks)
        documents.append({"id": doc["id"], "pages": doc["pages"], "readGeometryMs": round(read_ms, 2),
                          "referenceReconstructAndChunkMs": round(old_ms, 2),
                          "layoutReconstructAndChunkMs": round(new_ms, 2),
                          "referenceChunks": len(old_chunks), "layoutChunks": len(new_chunks)})
    keys = ("nonWhitespaceAccounted", "sourceMappingExact", "sourceLinesUnique", "chunkSourceMappingExact")
    if not all(all(row[k] for k in keys) for row in checks):
        raise SystemExit("Source validation failed")
    report = {"version": provenance.VERSION, "layoutVersion": provenance.LAYOUT_VERSION,
              "scope": __doc__, "documents": documents, "sourceChecksPassed": True, "pages": checks,
              "chunks": all_chunks, "retrieval": []}
    if args.model:
        import faiss
        import numpy as np
        from backend.server.rag.local_embed import get_local_embedder
        from backend.server.rag.quality import refine_candidates
        model = args.model.resolve()
        if not (model / "config.json").is_file():
            raise SystemExit("An existing local model directory is required")
        embedder = get_local_embedder()
        started = time.perf_counter()
        if not embedder.load(str(model)):
            raise SystemExit("Local model failed to load")
        report["modelLoadMs"] = round((time.perf_counter() - started) * 1000, 2)
        report["model"] = model.name
        faiss.omp_set_num_threads(4)
        questions = ["决策树会不会过拟合？", "信息增益如何选择决策树划分属性？",
                     "How does MasaCtrl use mutual self-attention for image editing?",
                     "How does LLM4GEN use dense prompts and a Cross-Adapter?"]
        started = time.perf_counter()
        queries = embedder.embed(questions, is_query=True, instruction=embedder._options["query_instruction"])
        if queries is None:
            raise SystemExit("Query embedding failed")
        report["queryEmbeddingMs"] = round((time.perf_counter() - started) * 1000, 2)
        for variant, chunks in all_chunks.items():
            vectors = []
            started = time.perf_counter()
            for at in range(0, len(chunks), 8):
                batch = embedder.embed([c["content"] for c in chunks[at:at + 8]])
                if batch is None:
                    raise SystemExit("Document embedding failed")
                vectors.extend(batch)
            embed_ms = (time.perf_counter() - started) * 1000
            index = faiss.IndexFlatIP(len(vectors[0]))
            index.add(np.asarray(vectors, dtype="float32"))
            for question, query in zip(questions, queries):
                started = time.perf_counter()
                scores, ids = index.search(np.asarray([query], dtype="float32"), min(5, len(chunks)))
                elapsed = (time.perf_counter() - started) * 1000
                # Run the production rule scorer on the same dense-only corpus.
                # These RRF weights represent dense ranks; there is no FTS fusion.
                all_scores = np.asarray(vectors, dtype="float32") @ np.asarray(query, dtype="float32")
                order = np.argsort(-all_scores)
                candidates = [{**c, "id": str(i), "fileName": c["doc"]} for i, c in enumerate(chunks)]
                fused = {str(int(i)): 1 / (60 + rank) for rank, i in enumerate(order, 1)}
                cosine = {str(i): float(score) for i, score in enumerate(all_scores)}
                refined, diagnostics = asyncio.run(refine_candidates(question, candidates, fused, cosine,
                    {"cleaningEnabled": True, "rerankMode": "rules", "minKeywordCoverage": .25,
                     "minCosine": .35, "minRerankScore": .5}))
                report["retrieval"].append({"variant": variant, "question": question,
                    "documentEmbeddingMs": round(embed_ms, 2), "faissSearchMs": round(elapsed, 3),
                    "top5": [{**chunks[int(i)], "cosine": round(float(score), 4)} for i, score in zip(ids[0], scores[0])],
                    "ruleTop5": refined[:5], "ruleDiagnostics": diagnostics,
                    "ruleScope": "Same corpus, production rule scorer with dense-only RRF; no FTS or local Cross-Encoder."})
            print(variant, len(chunks), "chunks embedded", round(embed_ms), "ms", flush=True)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("Validated", len(checks), "pages;", args.output)


if __name__ == "__main__":
    main()
