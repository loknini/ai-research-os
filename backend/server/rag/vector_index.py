"""Cosine helpers for relevance checks and bounded fallback retrieval."""
from __future__ import annotations
import math
from typing import List, Optional, Tuple


def cosine(a: List[float], b: List[float]) -> float:
    """余弦相似度（与旧 rag_service._cosine 同语义，抽到此处复用）。"""
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na == 0 or nb == 0:
        return 0.0
    return dot / (na * nb)


def topk_cosine(q_emb: List[float], vecs: List[Tuple[str, Optional[List[float]]]],
                top_k: int) -> List[Tuple[str, float]]:
    """对 (chunk_id, vec|None) 暴力打分，缺向量判 -1（与旧逻辑一致）。"""
    scored: List[Tuple[str, float]] = []
    for cid, v in vecs:
        if v:
            scored.append((cid, cosine(q_emb, v)))
        else:
            scored.append((cid, -1.0))
    scored.sort(key=lambda x: x[1], reverse=True)
    return scored[:max(1, top_k)]


def faiss_available() -> bool:
    try:
        import faiss
        return True
    except ImportError:
        return False


def backend_name() -> str:
    return "faiss" if faiss_available() else "brute"


__all__ = ["cosine", "topk_cosine", "faiss_available", "backend_name"]
