"""Conversation-local PDF attachments, independent of global RAG indexes."""
from __future__ import annotations

import aiosqlite
from .runner import migration_file_checksum

VERSION = 8
NAME = "chat_attachments"


async def upgrade(conn: aiosqlite.Connection | None) -> None:
    if conn is None:
        raise RuntimeError("v8 requires a transactional connection")
    await conn.execute("""
        CREATE TABLE IF NOT EXISTS chat_attachments (
            id TEXT PRIMARY KEY, space_id TEXT NOT NULL,
            conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
            file_name TEXT NOT NULL, file_size INTEGER NOT NULL,
            page_count INTEGER NOT NULL, char_count INTEGER NOT NULL,
            created_at INTEGER NOT NULL
        )
    """)
    await conn.execute("CREATE INDEX IF NOT EXISTS idx_chat_attachments_scope ON chat_attachments(space_id, conversation_id)")


async def validate(conn: aiosqlite.Connection) -> None:
    rows = await (await conn.execute("PRAGMA table_info(chat_attachments)")).fetchall()
    if not {"id", "space_id", "conversation_id", "file_name", "page_count"} <= {row[1] for row in rows}:
        raise RuntimeError("missing Chat attachment columns")


CHECKSUM = migration_file_checksum(__file__)
