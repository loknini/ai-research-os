"""Record the result of applying a skill decision from a chat turn or team node."""
from __future__ import annotations

import aiosqlite

from .runner import migration_file_checksum

VERSION = 12
NAME = "personal_skill_change_receipts"


async def upgrade(conn: aiosqlite.Connection) -> None:
    await conn.execute("""
        CREATE TABLE IF NOT EXISTS personal_skill_change_receipts (
            space_id TEXT NOT NULL,
            source_key TEXT NOT NULL CHECK(length(source_key) > 0),
            request_hash TEXT NOT NULL,
            outcome TEXT NOT NULL CHECK(outcome IN ('created', 'updated', 'reused')),
            skill_id TEXT NOT NULL,
            version INTEGER NOT NULL,
            PRIMARY KEY (space_id, source_key),
            FOREIGN KEY (space_id, skill_id, version)
                REFERENCES personal_skill_versions(space_id, skill_id, version)
        )
    """)


async def validate(conn: aiosqlite.Connection) -> None:
    rows = await (await conn.execute("PRAGMA table_info(personal_skill_change_receipts)")).fetchall()
    primary_key = sorted((row["pk"], row["name"]) for row in rows if row["pk"])
    if primary_key != [(1, "space_id"), (2, "source_key")]:
        raise RuntimeError("invalid personal skill change receipt key")


CHECKSUM = migration_file_checksum(__file__)
