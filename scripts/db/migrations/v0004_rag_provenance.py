"""Store chunk provenance without changing any applied migration history."""
from __future__ import annotations

import aiosqlite

from .runner import migration_file_checksum

VERSION = 4
NAME = "rag_chunk_provenance"


async def upgrade(conn: aiosqlite.Connection | None) -> None:
    if conn is None:
        raise RuntimeError("v4 requires a transactional connection")
    columns = await (await conn.execute("PRAGMA table_info(rag_chunks)")).fetchall()
    if "provenance" not in {row["name"] for row in columns}:
        await conn.execute("ALTER TABLE rag_chunks ADD COLUMN provenance TEXT")


async def validate(conn: aiosqlite.Connection) -> None:
    columns = await (await conn.execute("PRAGMA table_info(rag_chunks)")).fetchall()
    if "provenance" not in {row["name"] for row in columns}:
        raise RuntimeError("rag_chunks missing provenance")


CHECKSUM = migration_file_checksum(__file__)
