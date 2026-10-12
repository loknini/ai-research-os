"""Space-scoped reusable Chat expert templates; sessions store independent snapshots."""
from __future__ import annotations

import aiosqlite
from .runner import migration_file_checksum

VERSION = 7
NAME = "chat_experts"


async def upgrade(conn: aiosqlite.Connection | None) -> None:
    if conn is None:
        raise RuntimeError("v7 requires a transactional connection")
    await conn.execute("""
        CREATE TABLE IF NOT EXISTS chat_expert_templates (
            id TEXT PRIMARY KEY, space_id TEXT NOT NULL,
            config TEXT NOT NULL, created_at INTEGER NOT NULL,
            updated_at INTEGER NOT NULL
        )
    """)
    await conn.execute("CREATE INDEX IF NOT EXISTS idx_chat_expert_templates_space ON chat_expert_templates(space_id, updated_at)")


async def validate(conn: aiosqlite.Connection) -> None:
    rows = await (await conn.execute("PRAGMA table_info(chat_expert_templates)")).fetchall()
    if not {"id", "space_id", "config", "created_at", "updated_at"} <= {row[1] for row in rows}:
        raise RuntimeError("missing Chat expert template columns")


CHECKSUM = migration_file_checksum(__file__)
