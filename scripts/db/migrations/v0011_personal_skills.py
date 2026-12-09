"""Space-owned instruction skills with immutable content revisions."""
from __future__ import annotations

import aiosqlite

from .runner import migration_file_checksum

VERSION = 11
NAME = "personal_skills"


async def upgrade(conn: aiosqlite.Connection) -> None:
    await conn.execute("""
        CREATE TABLE IF NOT EXISTS personal_skills (
            space_id TEXT NOT NULL,
            id TEXT NOT NULL,
            name_key TEXT NOT NULL,
            current_version INTEGER NOT NULL CHECK(current_version >= 1),
            created_at INTEGER NOT NULL,
            PRIMARY KEY (space_id, id),
            UNIQUE (space_id, name_key),
            FOREIGN KEY (space_id, id, current_version)
                REFERENCES personal_skill_versions(space_id, skill_id, version)
                DEFERRABLE INITIALLY DEFERRED
        )
    """)
    await conn.execute("""
        CREATE TABLE IF NOT EXISTS personal_skill_versions (
            space_id TEXT NOT NULL,
            skill_id TEXT NOT NULL,
            version INTEGER NOT NULL CHECK(version >= 1),
            name TEXT NOT NULL,
            description TEXT NOT NULL,
            instructions TEXT NOT NULL,
            enabled INTEGER NOT NULL CHECK(enabled IN (0, 1)),
            created_at INTEGER NOT NULL,
            restored_from INTEGER CHECK(restored_from > 0 AND restored_from < version),
            PRIMARY KEY (space_id, skill_id, version),
            FOREIGN KEY (space_id, skill_id) REFERENCES personal_skills(space_id, id),
            FOREIGN KEY (space_id, skill_id, restored_from)
                REFERENCES personal_skill_versions(space_id, skill_id, version)
        )
    """)


async def validate(conn: aiosqlite.Connection) -> None:
    for table, expected in (
        ("personal_skills", ["space_id", "id"]),
        ("personal_skill_versions", ["space_id", "skill_id", "version"]),
    ):
        rows = await (await conn.execute(f"PRAGMA table_info({table})")).fetchall()
        primary_key = sorted((row["pk"], row["name"]) for row in rows if row["pk"])
        if [name for _, name in primary_key] != expected:
            raise RuntimeError(f"invalid primary key for {table}")


CHECKSUM = migration_file_checksum(__file__)
