"""Idempotent, branch-local receipts for task routing from Chat."""
from __future__ import annotations

import aiosqlite

from .runner import migration_file_checksum

VERSION = 9
NAME = "chat_task_routes"


async def upgrade(conn: aiosqlite.Connection | None) -> None:
    if conn is None:
        raise RuntimeError("v9 requires a transactional connection")
    await conn.execute("""
        CREATE TABLE IF NOT EXISTS chat_task_routes (
            space_id TEXT NOT NULL,
            conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
            message_id TEXT NOT NULL REFERENCES chat_messages(id) ON DELETE CASCADE,
            task_id TEXT REFERENCES tasks(id) ON DELETE SET NULL,
            receipt TEXT NOT NULL,
            PRIMARY KEY (space_id, conversation_id, message_id)
        )
    """)
    await conn.execute("CREATE INDEX IF NOT EXISTS idx_chat_task_routes_task ON chat_task_routes(task_id)")


async def validate(conn: aiosqlite.Connection) -> None:
    rows = await (await conn.execute("PRAGMA table_info(chat_task_routes)")).fetchall()
    columns = {row[1] for row in rows}
    primary_key = {row[1]: row[5] for row in rows if row[5]}
    if not {"task_id", "receipt"} <= columns or primary_key != {
        "space_id": 1, "conversation_id": 2, "message_id": 3,
    }:
        raise RuntimeError("invalid chat routing receipt schema")


CHECKSUM = migration_file_checksum(__file__)
