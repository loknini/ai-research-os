"""Index pending chunks without rewriting content or any applied migration."""
from __future__ import annotations

import aiosqlite

from .runner import migration_file_checksum

VERSION = 5
NAME = "rag_index_io"


async def upgrade(conn: aiosqlite.Connection | None) -> None:
    if conn is None:
        raise RuntimeError("v5 requires a transactional connection")
    await conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_rag_chunks_pending "
        "ON rag_chunks(space_id, source_id, generation_id) WHERE embedding IS NULL")


async def validate(conn: aiosqlite.Connection) -> None:
    row = await (await conn.execute(
        "SELECT sql FROM sqlite_master WHERE name = 'idx_rag_chunks_pending'"
    )).fetchone()
    if not row or "WHERE embedding IS NULL" not in row[0]:
        raise RuntimeError("missing pending-chunk partial index")


CHECKSUM = migration_file_checksum(__file__)
