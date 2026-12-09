"""Canonical schema invariants used after migrations."""
from __future__ import annotations

from collections.abc import Sequence

import aiosqlite

REQUIRED_TABLES = frozenset(
    {
        "papers",
        "cron_jobs",
        "cron_run_history",
        "software_projects",
        "tasks",
        "code_generations",
        "notes",
        "note_links",
        "experiments",
        "experiment_runs",
        "version_history",
        "conversations",
        "chat_expert_templates",
        "chat_attachments",
        "chat_task_routes",
        "personal_skills",
        "personal_skill_versions",
        "personal_skill_change_receipts",
        "chat_messages",
        "agent_sessions",
        "agent_messages",
        "agent_generated_files",
        "agent_runs",
        "agent_run_note_deliveries",
        "development_run_steps",
        "development_artifacts",
        "agent_teams",
        "agent_role_templates",
        "agent_run_nodes",
        "agent_run_events",
        "agent_tool_approvals",
        "agent_replay_messages",
        "formula_history",
        "obsidian_vaults",
        "obsidian_files",
        "rag_sources",
        "rag_documents",
        "rag_chunks",
        "rag_embedding_profiles",
        "rag_index_jobs",
        "rag_worker_lease",
        "rag_faiss_state",
        "rag_faiss_changes",
        "global_config",
        "schema_migrations",
    }
)

REQUIRED_COLUMNS = {
    "papers": {"space_id", "arxiv_id", "bibtex"},
    "cron_jobs": {"space_id", "job_type", "payload"},
    "conversations": {"space_id", "current_leaf_id", "metadata"},
    "chat_expert_templates": {"space_id", "config", "updated_at"},
    "chat_attachments": {"space_id", "conversation_id", "file_name", "page_count"},
    "chat_task_routes": {"space_id", "conversation_id", "message_id", "task_id", "receipt"},
    "personal_skills": {"space_id", "id", "name_key", "current_version", "created_at"},
    "personal_skill_versions": {"space_id", "skill_id", "version", "name", "description",
                                "instructions", "enabled", "created_at", "restored_from"},
    "personal_skill_change_receipts": {"space_id", "source_key", "request_hash", "outcome", "skill_id", "version"},
    "chat_messages": {"space_id", "parent_id"},
    "agent_runs": {"space_id", "team_id", "run_kind", "lease_owner"},
    "agent_run_note_deliveries": {"space_id", "run_id", "status", "note_id", "error"},
    "rag_sources": {
        "space_id",
        "embedding_provider",
        "embedding_profile_id",
        "active_generation_id",
    },
    "rag_documents": {"space_id", "content_hash", "generation_id"},
    "rag_chunks": {"space_id", "embedding_profile_id", "generation_id"},
    "rag_index_jobs": {"space_id", "dedupe_key"},
    "rag_faiss_state": {"space_id", "profile_id", "revision", "snapshot_path"},
    "rag_faiss_changes": {"space_id", "profile_id", "seq"},
}


class SchemaValidationError(RuntimeError):
    """The database does not satisfy the schema contract for this build."""


async def validate_schema(
    conn: aiosqlite.Connection,
    *,
    space_tables: Sequence[str],
    require_foreign_keys: bool = True,
    check_integrity: bool = True,
    schema_version: int | None = None,
) -> None:
    """Validate structural, integrity and isolation invariants."""
    table_rows = await (
        await conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
    ).fetchall()
    tables = {str(row["name"]) for row in table_rows}
    if schema_version is None:
        version_row = await (await conn.execute("PRAGMA user_version")).fetchone()
        schema_version = int(version_row[0])
    required_tables = set(REQUIRED_TABLES)
    required_columns = dict(REQUIRED_COLUMNS)
    if schema_version < 13:
        required_tables.discard("agent_run_note_deliveries")
        required_columns.pop("agent_run_note_deliveries")
    if schema_version < 12:
        required_tables.discard("personal_skill_change_receipts")
        required_columns.pop("personal_skill_change_receipts")
    if schema_version < 11:
        for table in ("personal_skills", "personal_skill_versions"):
            required_tables.discard(table)
            required_columns.pop(table)
    if schema_version < 9:
        required_tables.discard("chat_task_routes")
        required_columns.pop("chat_task_routes")
    if schema_version < 8:
        required_tables.discard("chat_attachments")
        required_columns.pop("chat_attachments")
    if schema_version < 7:
        required_tables.discard("chat_expert_templates")
        required_columns.pop("chat_expert_templates")
    if schema_version < 6:
        required_tables.difference_update({"rag_faiss_state", "rag_faiss_changes"})
        required_tables.add("rag_vec_meta")
        required_columns.pop("rag_faiss_state")
        required_columns.pop("rag_faiss_changes")
        required_columns["rag_vec_meta"] = {"space_id", "profile_id", "ready"}
    missing_tables = sorted(required_tables - tables)
    if missing_tables:
        raise SchemaValidationError(f"missing required tables: {missing_tables}")

    for table, required in required_columns.items():
        rows = await (await conn.execute(f'PRAGMA table_info("{table}")')).fetchall()
        columns = {str(row["name"]) for row in rows}
        missing = sorted(required - columns)
        if missing:
            raise SchemaValidationError(f"table {table} is missing columns: {missing}")

    for table in space_tables:
        rows = await (await conn.execute(f'PRAGMA table_info("{table}")')).fetchall()
        if "space_id" not in {str(row["name"]) for row in rows}:
            raise SchemaValidationError(f"table {table} is missing space_id")

    if check_integrity:
        integrity = await (await conn.execute("PRAGMA integrity_check")).fetchone()
        if not integrity or str(integrity[0]).lower() != "ok":
            raise SchemaValidationError(f"integrity_check failed: {tuple(integrity or ())!r}")

    if require_foreign_keys:
        violations = await (await conn.execute("PRAGMA foreign_key_check")).fetchall()
        if violations:
            sample = [tuple(row) for row in violations[:10]]
            raise SchemaValidationError(f"foreign_key_check failed: {sample!r}")


__all__ = [
    "REQUIRED_COLUMNS",
    "REQUIRED_TABLES",
    "SchemaValidationError",
    "validate_schema",
]
