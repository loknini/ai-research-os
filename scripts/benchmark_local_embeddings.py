"""Read-only BGE v1/v1.5 trial on active chunks; never builds a live index.

Run: python -m scripts.benchmark_local_embeddings --space dream --source SOURCE_ID
"""
from __future__ import annotations

import argparse
import asyncio
import json
import random
import statistics
import time
from pathlib import Path

from scripts import database
from backend.server.rag import local_embed, service

QUERY_PAIRS = [
    ("How do images evoke emotional reactions?", "图像如何引发情绪反应？"),
    ("How can visual emotion predictions be explained in natural language?", "如何用自然语言解释视觉情绪预测？"),
    ("How do diffusion models generate images?", "扩散模型如何生成图像？"),
    ("How are vision and language aligned in multimodal models?", "多模态模型如何对齐视觉和语言？"),
    ("How does retrieval augmented generation reduce hallucinations?", "检索增强生成如何减少幻觉？"),
]


async def sample_chunks(space: str, source: str, limit: int) -> list[dict]:
    docs = await database.get_rag_documents(space, source)
    random.Random(42).shuffle(docs)
    chunks = []
    for doc in docs:
        page = await database.get_rag_document_chunks(doc["id"], space, limit=min(10, limit-len(chunks)))
        if page:
            chunks.extend({**chunk, "fileName": doc["fileName"], "docId": doc["id"]}
                          for chunk in page["chunks"])
        if len(chunks) >= limit:
            break
    return chunks


async def main(args) -> None:
    import numpy as np
    chunks = await sample_chunks(args.space, args.source, args.limit)
    if not chunks:
        raise RuntimeError("No active chunks in the selected space/source")
    spec = service._current_embedding_spec()
    if not spec or spec["provider"] != "local":
        raise RuntimeError("Configure a local embedding model first")
    probe = local_embed.probe_local_model(spec["model"], spec.get("load_revision", ""))
    if not probe.get("resolvable"):
        raise RuntimeError("Trial requires an already downloaded model; no automatic download")
    engine = local_embed.LocalEmbedder()
    started = time.perf_counter()
    if not engine.load(spec["model"], revision=spec.get("load_revision", "")):
        raise RuntimeError(engine.last_error)
    load_ms = (time.perf_counter()-started)*1000
    if engine._options["pooling"] != "cls":
        raise RuntimeError("This trial requires a BGE v1/v1.5 CLS model")
    texts = [c["content"] for c in chunks]
    lengths = [len(ids) for ids in engine._tokenizer(texts, truncation=False)["input_ids"]]
    if engine.embed(texts[:args.batch]) is None:
        raise RuntimeError(engine.last_error)
    vectors, batch_ms = [], []
    for offset in range(0, len(texts), args.batch):
        started = time.perf_counter()
        batch = engine.embed(texts[offset:offset+args.batch])
        if batch is None:
            raise RuntimeError(engine.last_error)
        batch_ms.append((time.perf_counter()-started)*1000)
        vectors.extend(batch)
    matrix = np.asarray(vectors, dtype=np.float32)
    # Compare to the publisher's CLS + L2 example, independent of engine pooling.
    import torch
    with torch.no_grad():
        inputs = engine._tokenizer(texts[:2], padding=True, truncation=True,
                                   max_length=512, return_tensors="pt").to(engine._device)
        expected = engine._model(**inputs).last_hidden_state[:, 0]
        expected = torch.nn.functional.normalize(expected, p=2, dim=1).cpu().numpy()
    reference_error = float(np.max(np.abs(matrix[:2]-expected)))
    queries = []
    for en, zh in QUERY_PAIRS:
        pair = []
        for language, question in (("en", en), ("zh", zh)):
            started = time.perf_counter()
            result = engine.embed([question], is_query=True, instruction=spec["query_instruction"])
            if result is None:
                raise RuntimeError(engine.last_error)
            query_ms = (time.perf_counter()-started)*1000
            scores = matrix @ np.asarray(result[0], dtype=np.float32)
            ranked = np.argsort(-scores)[:5]
            pair.append({"language": language, "question": question, "elapsedMs": query_ms,
                         "top5": [{"chunkId": chunks[i]["id"], "fileName": chunks[i]["fileName"],
                                   "pageStart": chunks[i]["pageStart"], "cosine": float(scores[i]),
                                   "content": texts[i][:500]} for i in ranked]})
        queries.append(pair)
    elapsed = sum(batch_ms)
    report = {
        "model": spec["model"], "embeddingSpec": spec, "device": engine.device_name,
        "cpuThreads": torch.get_num_threads(), "dimensions": engine.dims,
        "sampleChunks": len(chunks), "sampleDocuments": len({c["docId"] for c in chunks}),
        "sampleScope": "Deterministic sample of active chunks; dense-only trial, no relevance labels",
        "batchSize": args.batch, "loadMs": load_ms, "embeddingMs": elapsed,
        "chunksPerSecond": len(chunks)/(elapsed/1000),
        "batchMedianMs": statistics.median(batch_ms),
        "batchP95Ms": float(np.percentile(batch_ms, 95)),
        "estimated24353EmbeddingMinutes": 24353/(len(chunks)/(elapsed/1000))/60,
        "tokenLengths": {"median": statistics.median(lengths), "p95": float(np.percentile(lengths, 95)),
                         "max": max(lengths), "over512": sum(n>512 for n in lengths)},
        "unitNormMaxError": float(np.max(np.abs(np.linalg.norm(matrix, axis=1)-1))),
        "officialClsMaxError": reference_error,
        "queries": queries,
    }
    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k:v for k,v in report.items() if k != "queries"}, ensure_ascii=True), flush=True)
    print("Report:", out, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--space", required=True)
    parser.add_argument("--source", required=True)
    parser.add_argument("--limit", type=int, default=200)
    parser.add_argument("--batch", type=int, default=8)
    parser.add_argument("--output", default="logs/local-embedding-trial.json")
    args = parser.parse_args()
    if not 1 <= args.limit <= 1000 or not 1 <= args.batch <= 32:
        parser.error("limit must be 1..1000 and batch 1..32")
    asyncio.run(main(args))
