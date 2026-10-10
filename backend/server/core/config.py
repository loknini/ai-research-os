"""AI-Research-OS FastAPI 后端配置。

从环境变量和 ``.env`` 文件读取配置，并暴露唯一的 ``settings`` 实例及解析后的
数据库路径。

关键约束：必须在导入 ``scripts/database.py`` 前设置
``os.environ['DATA_DIR']``，因为脚本会在导入时读取该变量；这样后端与脚本使用的
SQLite 路径才能保持一致。
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import List, Optional

from dotenv import load_dotenv
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

# 项目根目录是 ``backend/`` 的父目录，即 ai-research-os 目录。
PROJECT_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_DATA_DIR = PROJECT_ROOT / "data"

# 若存在项目根目录的 .env 或 backend/.env，则依次载入环境变量，供
# pydantic-settings 读取。显式载入可以兼容运维人员选择其中任一配置文件。
for _env_candidate in (PROJECT_ROOT / ".env", PROJECT_ROOT / "backend" / ".env"):
    if _env_candidate.exists():
        load_dotenv(dotenv_path=str(_env_candidate), override=False)


# 兼容性补丁：旧配置把 /v1 同时写在 BASE_URL 和 HTTP_PATH 里，会导致路径重复。
# 检测到这种冲突时，自动将 HTTP_PATH 降级为 /chat/completions（仅影响本次运行时的内存配置）。
_old_base = (os.environ.get("LLM_BASE_URL") or "").rstrip("/")
_old_path = os.environ.get("LLM_HTTP_PATH") or ""
if _old_base.endswith("/v1") and _old_path.startswith("/v1/"):
    os.environ["LLM_HTTP_PATH"] = _old_path[len("/v1"):]


class Settings(BaseSettings):
    """从环境变量加载的运行时配置。"""

    model_config = SettingsConfigDict(
        env_prefix="",
        extra="ignore",
        case_sensitive=False,
    )

    # ---- LLM（OpenAI 兼容） ----
    # 默认留空：启动后请在「设置 → LLM API 配置」中填写（硅基流动 / 智谱 / Ollama 等）。
    llm_base_url: str = ""
    llm_api_key: str = ""
    llm_model: str = ""
    llm_temperature: float = 0.7
    llm_max_tokens: int = 4000
    llm_timeout: int = 120
    # 默认 path 不包含 /v1：Base URL 本身应包含 /v1（OpenAI SDK 风格）。
    # 示例：Base URL = https://api.siliconflow.cn/v1，最终 endpoint = .../v1/chat/completions。
    llm_http_path: str = "/chat/completions"
    # 嵌入模型（RAG 向量检索用）。留空时回退到 llm_model；多数服务二者不同
    # （如 SiliconFlow 用 BAAI/bge-m3，OpenAI 用 text-embedding-3-small）。
    llm_embed_model: str = ""

    # ---- 本地嵌入（RAG 向量检索，可选） ----
    # 嵌入提供者："" / "api"（走 LLM /v1/embeddings） / "local"（本地 transformers）
    embed_provider: str = ""
    # 本地嵌入模型：ModelScope 模型 ID（如 Qwen/Qwen3-Embedding-0.6B）或本地目录路径
    embed_local_model: str = ""
    # Hub 模型必须固定到不可变 commit/tag；空值仅兼容既有本地目录。
    embed_local_revision: str = ""
    # Qwen3 Embedding 官方建议给 query 加任务指令，文档保持原文。
    embed_query_instruction: str = (
        "Given a research question, retrieve relevant passages that answer it"
    )
    # 向量维度：0 = 自动检测（Qwen3-Embedding-0.6B 为 1024）
    embed_local_dims: int = 0

    # ---- RAG quality: no extra model required by default ----
    rag_cleaning_enabled: bool = True
    rag_rerank_mode: str = "rules"
    rag_rerank_model: str = ""
    rag_rerank_candidates: int = 30
    rag_min_cosine: float = 0.35
    rag_min_keyword_coverage: float = 0.25
    rag_min_rerank_score: float = 0.5

    # Per worker: resident FAISS cache and bounded native CPU execution.
    rag_faiss_threads: int = Field(default=4, ge=1, le=64)
    rag_faiss_search_concurrency: int = Field(default=2, ge=1, le=16)
    rag_faiss_cache_mb: int = Field(default=512, ge=16, le=65536)
    rag_faiss_dir: Optional[str] = None

    # ---- 数据库 ----
    db_path: Optional[str] = None
    data_dir: Optional[str] = None

    # ---- 服务端 ----
    app_host: str = "0.0.0.0"
    app_port: int = 8000
    cors_origins: str = "*"
    # 部署级系统管理令牌：远程备份、设置、SwanLab、Skills 管理必须携带。
    # 本机 loopback 请求保持免登录；space-key 不是管理凭证。
    admin_token: str = ""

    @property
    def resolved_data_dir(self) -> Path:
        if self.data_dir:
            return Path(self.data_dir)
        return DEFAULT_DATA_DIR

    @property
    def resolved_db_path(self) -> Path:
        if self.db_path:
            return Path(self.db_path)
        return self.resolved_data_dir / "ai_research_os.db"


# 创建配置单例。
settings = Settings()

# 在导入任何脚本（尤其是 ``scripts/database.py``）之前创建数据目录，
# 并把最终路径写入环境变量。
_RESOLVED_DIR = settings.resolved_data_dir
_RESOLVED_DIR.mkdir(parents=True, exist_ok=True)
os.environ["DATA_DIR"] = str(_RESOLVED_DIR)
if settings.db_path:
    os.environ["DB_PATH"] = str(settings.resolved_db_path)

# 为应用内高频配置提供便捷导出。
DATA_DIR: Path = _RESOLVED_DIR
DB_PATH: Path = settings.resolved_db_path
SCRIPTS_DIR: Path = PROJECT_ROOT / "scripts"


def get_cors_origins() -> List[str]:
    """解析 CORS 来源；开发默认值 ``*`` 表示允许全部来源。"""
    if not settings.cors_origins or settings.cors_origins.strip() == "*":
        return ["*"]
    return [o.strip() for o in settings.cors_origins.split(",") if o.strip()]


# ---- 热更新：DB 为准的 LLM 配置（多 worker 可见） ----
import sqlite3 as _sqlite3
import time as _time

_LLM_CACHE: dict = {}
_LLM_CACHE_EXPIRES: float = 0
_LLM_CACHE_TTL: int = 5  # 秒，多 worker 最多 5s 延迟可见


def _read_global_config_sync(key: str) -> Optional[str]:
    try:
        db_path = str(DB_PATH)
        if not Path(db_path).exists():
            return None
        conn = _sqlite3.connect(db_path, timeout=2)
        try:
            cur = conn.execute("SELECT value FROM global_config WHERE key = ?", (key,))
            row = cur.fetchone()
            return row[0] if row else None
        finally:
            conn.close()
    except Exception:
        return None


def _read_all_global_configs_sync() -> dict:
    try:
        db_path = str(DB_PATH)
        if not Path(db_path).exists():
            return {}
        conn = _sqlite3.connect(db_path, timeout=2)
        try:
            cur = conn.execute("SELECT key, value FROM global_config")
            return {r[0]: r[1] for r in cur.fetchall()}
        finally:
            conn.close()
    except Exception:
        return {}


MODEL_CONTEXT = {
    "agnes-2.5-flash": 512_000,
    "agnes-2.0-flash": 256_000,
    "agnes-1.5-flash": 256_000,
}


def _context_for_model(model: str) -> int:
    return MODEL_CONTEXT.get((model or "").strip(), 512_000)


def get_effective_llm_settings() -> dict:
    """返回当前生效的 LLM 配置（DB 优先，TTL 缓存，多 worker 可见）。"""
    global _LLM_CACHE, _LLM_CACHE_EXPIRES
    now = _time.monotonic()
    if now < _LLM_CACHE_EXPIRES and _LLM_CACHE:
        return _LLM_CACHE
    db_vals = _read_all_global_configs_sync()
    # DB 为准，未写入时回落到 env/单例
    def _pick(key: str, attr: str) -> str:
        if key in db_vals:
            return db_vals[key]
        return getattr(settings, attr) or ""

    model = _pick("LLM_MODEL", "llm_model")
    cfg = {
        "baseUrl": _pick("LLM_BASE_URL", "llm_base_url"),
        "apiKey": _pick("LLM_API_KEY", "llm_api_key"),
        "model": model,
        "temperature": db_vals.get("LLM_TEMPERATURE", str(settings.llm_temperature)),
        "maxTokens": db_vals.get("LLM_MAX_TOKENS", str(settings.llm_max_tokens)),
        "timeout": db_vals.get("LLM_TIMEOUT", str(settings.llm_timeout)),
        "httpPath": _pick("LLM_HTTP_PATH", "llm_http_path"),
        "embedModel": _pick("LLM_EMBED_MODEL", "llm_embed_model"),
        "embedProvider": _pick("EMBED_PROVIDER", "embed_provider"),
        "embedLocalModel": _pick("EMBED_LOCAL_MODEL", "embed_local_model"),
        "embedLocalRevision": _pick("EMBED_LOCAL_REVISION", "embed_local_revision"),
        "embedQueryInstruction": _pick("EMBED_QUERY_INSTRUCTION", "embed_query_instruction"),
        "embedLocalDims": db_vals.get("EMBED_LOCAL_DIMS", str(getattr(settings, "embed_local_dims", 0))),
        "cleaningEnabled": db_vals.get("RAG_CLEANING_ENABLED", str(settings.rag_cleaning_enabled).lower()),
        "rerankMode": db_vals.get("RAG_RERANK_MODE", settings.rag_rerank_mode),
        "rerankModel": db_vals.get("RAG_RERANK_MODEL", settings.rag_rerank_model),
        "rerankCandidates": db_vals.get("RAG_RERANK_CANDIDATES", settings.rag_rerank_candidates),
        "minCosine": db_vals.get("RAG_MIN_COSINE", settings.rag_min_cosine),
        "minKeywordCoverage": db_vals.get("RAG_MIN_KEYWORD_COVERAGE", settings.rag_min_keyword_coverage),
        "minRerankScore": db_vals.get("RAG_MIN_RERANK_SCORE", settings.rag_min_rerank_score),
        "contextWindow": _context_for_model(model),
    }
    # 类型归一
    try:
        cfg["temperature"] = float(cfg["temperature"])
    except Exception:
        cfg["temperature"] = settings.llm_temperature
    try:
        cfg["maxTokens"] = int(float(cfg["maxTokens"]))
    except Exception:
        cfg["maxTokens"] = settings.llm_max_tokens
    try:
        cfg["timeout"] = int(float(cfg["timeout"]))
    except Exception:
        cfg["timeout"] = settings.llm_timeout
    try:
        cfg["embedLocalDims"] = int(float(cfg["embedLocalDims"]))
    except Exception:
        cfg["embedLocalDims"] = 0
    _LLM_CACHE = cfg
    _LLM_CACHE_EXPIRES = now + _LLM_CACHE_TTL
    return cfg


def invalidate_llm_cache() -> None:
    global _LLM_CACHE_EXPIRES
    _LLM_CACHE_EXPIRES = 0


__all__ = [
    "settings",
    "DATA_DIR",
    "DB_PATH",
    "SCRIPTS_DIR",
    "PROJECT_ROOT",
    "get_cors_origins",
    "get_effective_llm_settings",
    "invalidate_llm_cache",
]
