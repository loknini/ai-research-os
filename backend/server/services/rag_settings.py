"""Admin-managed RAG quality controls, using the existing config repository."""
from __future__ import annotations

from typing import Literal
from pydantic import BaseModel, Field, field_validator

from ..core import config
from .. import db
from .settings import _upsert_env


class RagQualitySettings(BaseModel):
    cleaningEnabled: bool = True
    rerankMode: Literal["rules", "local", "off"] = "rules"
    rerankModel: str = ""
    rerankCandidates: int = Field(30, ge=5, le=100)
    minCosine: float = Field(0.35, ge=-1, le=1)
    minKeywordCoverage: float = Field(0.25, ge=0, le=1)
    minRerankScore: float = Field(0.5, ge=0, le=1)

    @field_validator("rerankModel")
    @classmethod
    def valid_path(cls, value):
        if "\n" in value or "\r" in value:
            raise ValueError("模型目录必须是单行路径")
        return value.strip()


_KEYS = {
    "cleaningEnabled": ("RAG_CLEANING_ENABLED", "rag_cleaning_enabled"),
    "rerankMode": ("RAG_RERANK_MODE", "rag_rerank_mode"),
    "rerankModel": ("RAG_RERANK_MODEL", "rag_rerank_model"),
    "rerankCandidates": ("RAG_RERANK_CANDIDATES", "rag_rerank_candidates"),
    "minCosine": ("RAG_MIN_COSINE", "rag_min_cosine"),
    "minKeywordCoverage": ("RAG_MIN_KEYWORD_COVERAGE", "rag_min_keyword_coverage"),
    "minRerankScore": ("RAG_MIN_RERANK_SCORE", "rag_min_rerank_score"),
}


def effective_quality_settings() -> dict:
    values = config.get_effective_llm_settings()
    raw = {name: values.get(name, getattr(config.settings, attr))
           for name, (_, attr) in _KEYS.items()}
    try:
        return RagQualitySettings.model_validate(raw).model_dump()
    except ValueError:
        return RagQualitySettings().model_dump()


async def get_rag_settings():
    return {"success": True, "config": effective_quality_settings()}


async def save_rag_settings(req: RagQualitySettings):
    values = req.model_dump()
    updates = {}
    for name, (key, attr) in _KEYS.items():
        value = values[name]
        updates[key] = str(value).lower() if isinstance(value, bool) else str(value)
    await db.database.set_global_configs(updates)
    for name, (_, attr) in _KEYS.items():
        setattr(config.settings, attr, values[name])
    _upsert_env(updates)
    config.invalidate_llm_cache()
    return {"success": True, "config": values}
