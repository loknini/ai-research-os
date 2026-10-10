"""Read-only data fingerprint and resident FAISS acceptance benchmark.

Run --capture-before before migration, --verify-after and --benchmark after it.
Does not load an embedding model or write document/vector data.
"""
from __future__ import annotations
import argparse
import asyncio
import hashlib
import importlib.metadata
import json
from pathlib import Path
import sqlite3
import time
import numpy as np
import faiss
import sys
if __package__ in (None, ""):
    print("Run from project root: python -m scripts.verify_faiss_migration --help", file=sys.stderr)
    raise SystemExit(2)

from scripts import database
from backend.server.rag.faiss_store import FaissStore


def fingerprint():
    result = {}
    with sqlite3.connect(database.DB_PATH.resolve().as_uri() + "?mode=ro", uri=True) as conn:
        conn.execute("BEGIN")
        for table in ("rag_documents", "rag_chunks", "rag_embedding_profiles"):
            digest, count = hashlib.sha256(), 0
            cursor = conn.execute(f"SELECT * FROM {table} ORDER BY " +
                                  ("id" if table == "rag_embedding_profiles" else "space_id,id"))
            while rows := cursor.fetchmany(256):
                for row in rows:
                    for value in row:
                        encoded = json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()
                        digest.update(len(encoded).to_bytes(8, "big"))
                        digest.update(encoded)
                    count += 1
            result[table] = {"count": count, "sha256": digest.hexdigest()}
        result["activeGenerations"] = conn.execute(
            "SELECT space_id,id,active_generation_id FROM rag_sources ORDER BY space_id,id").fetchall()
    return result


async def benchmark():
    scopes = await database.get_rag_faiss_scopes()
    store = FaissStore()
    report = {"versions": {name: importlib.metadata.version(name)
                          for name in ("faiss-cpu", "numpy")}, "scopes": []}
    try:
        for state in scopes:
            scope = tuple(state[k] for k in
                ("space_id", "source_id", "generation_key", "profile_id"))
            profile = await database.get_rag_embedding_profile(state["profile_id"])
            if not profile:
                report["scopes"].append({"scope": list(scope), "skipped": "Embedding profile is missing"})
                continue
            dims = int(profile["dims"])
            query = np.zeros(dims, dtype=np.float32);query[0] = 1
            started = time.perf_counter()
            hits, details = await store.search(
                state["space_id"], query.tolist(), source_ids=[state["source_id"]],
                profile_id=state["profile_id"])
            cold_ms = (time.perf_counter() - started) * 1000
            bundle = next((b for b in store.cache.values() if b.scope == scope), None)
            if bundle is None or not bundle.index.ntotal:
                report["scopes"].append({"scope": list(scope), "skipped": (
                    "Scope exceeds cache budget; raise RAG_FAISS_CACHE_MB for this benchmark"
                    if bundle is None else "Empty scope"), "coldMs": round(cold_ms, 3)})
                continue
            matrix = faiss.downcast_index(bundle.index.index).reconstruct_n(0, bundle.index.ntotal)
            keys = faiss.vector_to_array(bundle.index.id_map)
            rng = np.random.default_rng(20261009)
            latencies, overlaps, max_error = [], [], 0.0
            for position in rng.choice(len(matrix), min(16, len(matrix)), replace=False):
                query = matrix[position].copy()
                query += rng.normal(0, 0.001, dims).astype(np.float32)
                # Independent NumPy exact L2 oracle, not another FAISS search.
                squared = np.sum((matrix - query) ** 2, axis=1)
                expected = np.argsort(squared)[:min(200, len(matrix))]
                expected_ids = {bundle.ids[int(keys[i])] for i in expected}
                for repeat in range(3):
                    started = time.perf_counter()
                    hits, _ = await store.search(
                        state["space_id"], query.tolist(), source_ids=[state["source_id"]],
                        profile_id=state["profile_id"])
                    latencies.append((time.perf_counter() - started) * 1000)
                    if repeat == 0:
                        overlaps.append(len(expected_ids & {cid for cid, _ in hits}) / len(expected_ids))
                        distance_by_id = {bundle.ids[int(keys[i])]: float(np.sqrt(squared[i]))
                                          for i in expected}
                        max_error = max(max_error, max(abs(distance - distance_by_id[cid])
                            for cid, distance in hits if cid in distance_by_id))
            report["scopes"].append({
                "scope": list(bundle.scope), "count": len(matrix), "dims": dims,
                "coldMs": round(cold_ms, 3), "coldDetails": details,
                "residentEstimateMiB": round(bundle.size / 1024**2, 3),
                "warmMedianMs": round(float(np.median(latencies)), 3),
                "warmP95Ms": round(float(np.percentile(latencies, 95)), 3),
                "minTop200Overlap": min(overlaps), "maxL2Error": max_error,
                "queries": len(overlaps), "repeats": 3,
                "scopeSelectionAndRefreshIncluded": True,
                "embeddingAndFusionIncluded": False})
            if min(overlaps) < 0.99 or max_error > 1e-4:
                raise AssertionError("FAISS exact recall check failed")
    finally:
        await asyncio.to_thread(store.close)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("data/evals/faiss-migration-2026-10-09"))
    parser.add_argument("--capture-before", action="store_true")
    parser.add_argument("--verify-after", action="store_true")
    parser.add_argument("--benchmark", action="store_true")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    if args.capture_before:
        value = fingerprint()
        (args.output / "before.json").write_text(json.dumps(value, indent=2), encoding="utf-8")
        print("Before:", value)
    if args.verify_after:
        value = fingerprint()
        expected = json.loads((args.output / "before.json").read_text(encoding="utf-8"))
        # SQLite tuples serialize as lists; normalize the live structure.
        assert json.loads(json.dumps(value)) == expected, "canonical document/vector data changed"
        (args.output / "after.json").write_text(json.dumps(value, indent=2), encoding="utf-8")
        print("After: all canonical fingerprints unchanged")
    if args.benchmark:
        report = asyncio.run(benchmark())
        (args.output / "benchmark.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
