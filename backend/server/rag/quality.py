"""Explainable local precision pass and optional Cross-Encoder reranking."""
from __future__ import annotations

import asyncio
import hashlib
import math
import re

from .cleaning import clean_text
from .provenance import remap_cleaned_provenance
from . import rerank

_STOP = set("a an the is are was were what how why when where which of to in on for and or please explain describe does do it this that".split())
_CJK_FILLER = re.compile(r"请问|请解释|解释一下|介绍一下|什么是|是什么|如何|怎么|为什么|是否|一下|吗|呢")


def query_terms(question: str) -> list[str]:
    latin = [term for term in re.findall(r"[a-z0-9_]{2,}", question.lower()) if term not in _STOP]
    chinese = _CJK_FILLER.sub("", question)
    terms = list(latin)
    for run in re.findall(r"[\u3400-\u9fff]+", chinese):
        if len(run) <= 3:
            terms.append(run)
        else:
            terms.extend(run[i:i + 3] for i in range(len(run) - 2))
    return list(dict.fromkeys(terms))[:32]


async def refine_candidates(question: str, chunks: list[dict], fused: dict,
                            cosine: dict, options: dict) -> tuple[list[dict], dict]:
    terms = query_terms(question)
    prepared, rejected, seen = [], [], set()
    cleaned_count = 0
    max_fused = max(fused.values(), default=1.0) or 1.0
    for chunk in chunks:
        clean = clean_text(chunk["content"]) if options["cleaningEnabled"] else {
            "content": chunk["content"], "removedLines": []}
        body = clean["content"]
        cleaned_count += bool(clean["removedLines"])
        cid = chunk["id"]
        coverage = sum(term in body.lower() for term in terms) / len(terms) if terms else 0.0
        similarity = cosine.get(cid)
        reason = ""
        digest = hashlib.sha256(body.strip().encode("utf-8")).hexdigest()
        if not body.strip():
            reason = "清洗后无正文"
        elif digest in seen:
            reason = "重复正文"
        elif options["rerankMode"] != "off" and (
            coverage < options["minKeywordCoverage"]
            and (similarity is None or similarity < options["minCosine"])
        ):
            reason = "关键词覆盖和向量相关度均未达到门槛"
        if reason:
            rejected.append({"chunkId": cid, "fileName": chunk.get("fileName", ""),
                             "reason": reason, "keywordCoverage": round(coverage, 4),
                             "cosineScore": round(similarity, 4) if similarity is not None else None})
            continue
        seen.add(digest)
        score = (0.5 * max(0.0, similarity or 0.0) + 0.4 * coverage
                 + 0.1 * fused.get(cid, 0.0) / max_fused)
        metadata = (remap_cleaned_provenance(chunk.get("provenance"), clean["retainedRanges"])
                    if clean["removedLines"] else chunk.get("provenance"))
        pages = [span["page"] for span in (metadata or {}).get("sourceSpans", [])]
        prepared.append({**chunk, "content": body, "provenance": metadata,
                         **({"pageStart": min(pages), "pageEnd": max(pages)} if pages else {}),
                         "keywordCoverage": round(coverage, 4),
                         "cosineScore": round(similarity, 4) if similarity is not None else None,
                         "rerankScore": score, "removedLines": clean["removedLines"][:10]})
    mode = options["rerankMode"]
    fallback = ""
    evaluated = 0
    if mode == "local" and prepared:
        prepared.sort(key=lambda chunk: chunk["rerankScore"], reverse=True)
        candidates = prepared[:options["rerankCandidates"]]
        try:
            scores = await asyncio.to_thread(
                rerank.score_pairs, question, [chunk["content"] for chunk in candidates],
                options["rerankModel"])
            if len(scores) != len(candidates) or any(
                not math.isfinite(score) or not 0 <= score <= 1 for score in scores
            ):
                raise ValueError("精排分数无效")
            evaluated = len(candidates)
            prepared = []
            for chunk, score in zip(candidates, scores):
                if score < options["minRerankScore"]:
                    rejected.append({"chunkId": chunk["id"], "fileName": chunk.get("fileName", ""),
                                     "reason": "Cross-Encoder 分数未达到门槛",
                                     "rerankScore": round(score, 4)})
                else:
                    prepared.append({**chunk, "rerankScore": score})
        except Exception as exc:
            mode = "rules"
            fallback = str(exc)[:200]
    if mode == "off":
        prepared.sort(key=lambda chunk: fused.get(chunk["id"], 0), reverse=True)
    else:
        prepared.sort(key=lambda chunk: (chunk["rerankScore"], fused.get(chunk["id"], 0)), reverse=True)
    diagnostics = {
        "rerankMode": mode, "rerankFallback": fallback, "rerankEvaluated": evaluated,
        "cleanedCandidates": cleaned_count, "filteredCandidates": len(rejected),
        "rejectedCandidates": rejected[:10],
        "thresholds": {key: options[key] for key in
                       ("minCosine", "minKeywordCoverage", "minRerankScore")},
        "needsReindex": cleaned_count > 0,
    }
    return prepared, diagnostics
