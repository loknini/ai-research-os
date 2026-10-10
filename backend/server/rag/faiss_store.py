"""Resident exact FAISS indexes with transactional SQLite change journals.

Only the RAG writer lease holder publishes immutable checkpoints. Other workers
refresh their own caches from a consistent DB snapshot before every search.
"""
from __future__ import annotations

import asyncio
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
import hashlib
import json
import logging
import math
import os
import re
import shutil
from pathlib import Path
import threading
import time
import uuid

import faiss
import numpy as np

from scripts import database
from scripts.db.repos import rag as repo
from ..core.config import settings

logger = logging.getLogger(__name__)
FORMAT_VERSION = 1


def available():
    return True  # Required dependency: native import errors are startup errors.


def vector_id(space_id, chunk_id):
    return int.from_bytes(hashlib.sha256(
        (space_id + "\0" + chunk_id).encode("utf-8")).digest()[:8], "big") & ((1 << 63) - 1)


def _digest(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


@dataclass
class Bundle:
    scope: tuple
    dims: int
    index: object
    ids: dict = field(default_factory=dict)
    revision: int = -1
    dirty: bool = True

    @property
    def size(self):
        # Conservative budget includes the native ID maps and Python strings.
        return int(self.index.ntotal) * (self.dims * 4 + 256)


class FaissStore:
    def __init__(self, *, directory=None, cache_mb=None, threads=None, concurrency=None):
        self.directory = directory
        self.budget = (cache_mb or settings.rag_faiss_cache_mb) * 1024 * 1024
        self.threads = threads or settings.rag_faiss_threads
        self.executor = ThreadPoolExecutor(
            max_workers=concurrency or settings.rag_faiss_search_concurrency,
            thread_name_prefix="rag-faiss")
        self.cache = OrderedDict()
        # Also serializes refresh/search with checkpointing. FAISS mutation is
        # never concurrent with a read, even across unrelated request loops.
        self.lock = threading.RLock()

    @property
    def root(self):
        return Path(self.directory or settings.rag_faiss_dir or
                    (database.DATA_DIR / "rag" / "faiss")).resolve()

    def _key(self, scope):
        return (str(database.DB_PATH.resolve()), *scope)

    def _empty(self, scope, dims):
        return Bundle(scope, dims, faiss.IndexIDMap2(faiss.IndexFlatL2(dims)))

    def _load(self, scope, dims, state):
        raw = state.get("snapshot_path")
        if not raw:
            return None
        try:
            directory = (self.root / raw).resolve()
            if self.root not in directory.parents:
                raise ValueError("checkpoint path escapes FAISS directory")
            manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
            if (manifest["format"] != FORMAT_VERSION or tuple(manifest["scope"]) != scope
                    or manifest["dims"] != dims
                    or manifest["revision"] != state["snapshot_revision"]):
                raise ValueError("checkpoint metadata mismatch")
            for name in ("index.faiss", "ids.json"):
                if _digest(directory / name) != manifest["sha256"][name]:
                    raise ValueError("checkpoint checksum mismatch")
            ids = {int(k): str(v) for k, v in json.loads(
                (directory / "ids.json").read_text(encoding="utf-8")).items()}
            # Verify hashes before passing any bytes to the native parser.
            index = faiss.read_index(str(directory / "index.faiss"))
            if (index.d != dims or index.ntotal != len(ids)
                    or set(map(int, faiss.vector_to_array(index.id_map))) != set(ids)
                    or any(vector_id(scope[0], cid) != key for key, cid in ids.items())):
                raise ValueError("checkpoint ID mapping mismatch")
            return Bundle(scope, dims, index, ids, manifest["revision"], False)
        except Exception as exc:
            logger.warning("rag.faiss_checkpoint_rebuild scope=%s error=%s", scope, exc)
            return None

    def _refresh(self, scope, dims):
        key = self._key(scope)
        bundle = self.cache.get(key)
        if bundle is not None and bundle.dims != dims:
            del self.cache[key]
            bundle = None
        # Read metadata first to select a disk checkpoint. The following scoped
        # read captures both the latest revision and all required deltas.
        with repo.read_rag_faiss_scope(database.DB_PATH, scope) as (state, _, _):
            if bundle is None or bundle.revision < state["log_floor"]:
                bundle = self._load(scope, dims, state) or self._empty(scope, dims)
        with repo.read_rag_faiss_scope(
                database.DB_PATH, scope, bundle.revision) as (state, full, batches):
            if full:
                bundle = self._empty(scope, dims)
            if bundle.revision != state["revision"]:
                # Apply on a clone: a malformed delta cannot poison cached state.
                # Full builds are already detached from the cache.
                if not full:
                    bundle = Bundle(scope, dims, faiss.clone_index(bundle.index),
                                    dict(bundle.ids), bundle.revision, True)
                for batch in batches:
                    keys, vectors, removed = [], [], []
                    for cid, vector in batch:
                        vid = vector_id(scope[0], cid)
                        if vid in bundle.ids and bundle.ids[vid] != cid:
                            raise ValueError("FAISS vector ID collision")
                        removed.append(vid)
                        bundle.ids.pop(vid, None)
                        if vector is not None:
                            row = np.asarray(vector, dtype=np.float32)
                            if row.shape != (dims,) or not np.isfinite(row).all():
                                raise ValueError("invalid stored vector shape/value")
                            keys.append(vid)
                            vectors.append(row)
                            bundle.ids[vid] = cid
                    if not full and removed:
                        bundle.index.remove_ids(np.asarray(removed, dtype=np.int64))
                    if keys:
                        bundle.index.add_with_ids(np.asarray(vectors, dtype=np.float32),
                                                  np.asarray(keys, dtype=np.int64))
                bundle.revision = state["revision"]
                bundle.dirty = True
        self.cache[key] = bundle
        self.cache.move_to_end(key)
        self._evict(keep=key)
        return bundle

    def _evict(self, keep=None):
        while len(self.cache) > 1 and sum(b.size for b in self.cache.values()) > self.budget:
            victim = next(k for k in self.cache if k != keep)
            del self.cache[victim]

    def _search(self, scopes, query, k):
        faiss.omp_set_num_threads(self.threads)
        query = np.asarray([query], dtype=np.float32)
        if query.ndim != 2 or not np.isfinite(query).all():
            raise ValueError("invalid query vector")
        started = time.perf_counter()
        with self.lock:
            hits, refresh_ms = [], 0.0
            for state in scopes:
                scope = tuple(state[name] for name in
                              ("space_id", "source_id", "generation_key", "profile_id"))
                t = time.perf_counter()
                bundle = self._refresh(scope, query.shape[1])
                refresh_ms += (time.perf_counter() - t) * 1000
                if not bundle.index.ntotal:
                    continue
                distances, ids = bundle.index.search(query, min(k, bundle.index.ntotal))
                hits.extend((bundle.ids[int(vid)], math.sqrt(max(0.0, float(distance))))
                            for vid, distance in zip(ids[0], distances[0]) if vid >= 0)
            hits.sort(key=lambda item: (item[1], item[0]))
            hits = hits[:k]
            # One index larger than budget is searched transiently, never pinned.
            for key in [key for key, b in self.cache.items() if b.size > self.budget]:
                del self.cache[key]
        return hits, {"indexRefreshMs": round(refresh_ms, 3),
                      "faissTotalMs": round((time.perf_counter() - started) * 1000, 3)}

    async def search(self, space_id, query, *, source_ids=None, profile_id=None, k=200):
        scopes = await database.get_rag_faiss_scopes(space_id, source_ids, profile_id)
        return await asyncio.get_running_loop().run_in_executor(
            self.executor, self._search, scopes, query, k)

    def _checkpoint(self, state, dims):
        faiss.omp_set_num_threads(self.threads)
        scope = tuple(state[name] for name in
                      ("space_id", "source_id", "generation_key", "profile_id"))
        with self.lock:
            bundle = self._refresh(scope, dims)
            if not bundle.dirty and state["snapshot_revision"] == bundle.revision:
                return None
            scope_hash = hashlib.sha256(json.dumps(scope).encode()).hexdigest()[:24]
            relative = Path(scope_hash) / (str(bundle.revision) + "-" + uuid.uuid4().hex)
            final = self.root / relative
            staging = final.with_name(final.name + ".tmp")
            staging.mkdir(parents=True)
            faiss.write_index(bundle.index, str(staging / "index.faiss"))
            (staging / "ids.json").write_text(json.dumps(bundle.ids), encoding="utf-8")
            manifest = {"format": FORMAT_VERSION, "scope": scope, "dims": dims,
                        "revision": bundle.revision, "count": bundle.index.ntotal,
                        "sha256": {name: _digest(staging / name)
                                   for name in ("index.faiss", "ids.json")}}
            (staging / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
            for name in ("index.faiss", "ids.json", "manifest.json"):
                with (staging / name).open("r+b") as stream:
                    os.fsync(stream.fileno())
            staging.rename(final)
            if bundle.size > self.budget:
                self.cache.pop(self._key(scope), None)
            return scope, bundle.revision, relative.as_posix(), bundle

    async def checkpoint(self, worker_id, *, space_id=None, scopes=None):
        published = 0
        for state in (scopes if scopes is not None else await database.get_rag_faiss_scopes(space_id)):
            scope = tuple(state[name] for name in
                          ("space_id", "source_id", "generation_key", "profile_id"))
            with self.lock:
                cached = self.cache.get(self._key(scope))
                dirty = cached is not None and cached.dirty
            if (state["snapshot_path"] and state["snapshot_revision"] == state["revision"]
                    and not dirty):
                continue
            profile = await database.get_rag_embedding_profile(state["profile_id"])
            if not profile:
                continue
            # Only the durable lease holder writes disk checkpoints.
            if not await database.acquire_rag_worker_lease(worker_id, lease_sec=300):
                raise RuntimeError("FAISS writer lease lost")
            result = await asyncio.get_running_loop().run_in_executor(
                self.executor, self._checkpoint, state, int(profile["dims"]))
            if result:
                scope, revision, path, bundle = result
                if await database.publish_rag_faiss_snapshot(scope, revision, path, worker_id):
                    with self.lock:
                        bundle.dirty = False
                    published += 1
        return published

    async def prepare_generation(self, worker_id, space_id, source_id, generation_id):
        scopes = await database.get_rag_faiss_generation_scopes(
            space_id, source_id, generation_id)
        return await self.checkpoint(worker_id, scopes=scopes)

    def _collect_files(self, referenced):
        if not self.root.exists():
            return
        cutoff = time.time() - 86400
        for parent in self.root.iterdir():
            if not parent.is_dir() or not re.fullmatch(r"[0-9a-f]{24}", parent.name):
                continue
            for child in parent.iterdir():
                resolved = child.resolve()
                if (self.root not in resolved.parents or child.is_symlink()
                        or not child.is_dir()
                        or not re.fullmatch(r"[0-9]+-[0-9a-f]{32}(?:\.tmp)?", child.name)):
                    continue
                relative = child.relative_to(self.root).as_posix()
                if relative not in referenced and child.stat().st_mtime < cutoff:
                    shutil.rmtree(resolved)

    async def collect_garbage(self, worker_id):
        if not await database.acquire_rag_worker_lease(worker_id):
            return
        paths = await database.get_rag_faiss_snapshot_paths()
        await asyncio.get_running_loop().run_in_executor(self.executor, self._collect_files, paths)

    def close(self):
        self.executor.shutdown(wait=True, cancel_futures=True)
        with self.lock:
            self.cache.clear()


_store = None
_store_lock = threading.Lock()


def get_store():
    global _store
    with _store_lock:
        if _store is None:
            _store = FaissStore()
        return _store


def close():
    global _store
    with _store_lock:
        if _store is not None:
            _store.close()
            _store = None
