"""Replace the derived vector projection with revisioned FAISS checkpoints.

Applied historical migrations remain immutable. Old vec0 tables must be removed
with the old environment before this migration (see OPERATIONS.md).
"""
from __future__ import annotations

import aiosqlite
from .runner import migration_file_checksum

VERSION = 6
NAME = "rag_faiss"
RETIRED_TABLES = ("rag_vec_meta",)


async def upgrade(conn: aiosqlite.Connection | None) -> None:
    if conn is None:
        raise RuntimeError("v6 requires a transactional connection")
    legacy = await (await conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='rag_vec'"
    )).fetchone()
    if legacy:
        raise RuntimeError(
            "Legacy rag_vec must be dropped using the old sqlite-vec environment "
            "before upgrading. See docs/OPERATIONS.md FAISS migration.")
    await conn.execute("DROP TABLE IF EXISTS rag_vec_meta")
    await conn.execute("""
        CREATE TABLE IF NOT EXISTS rag_faiss_state (
            space_id TEXT NOT NULL, source_id TEXT NOT NULL,
            generation_key TEXT NOT NULL, profile_id TEXT NOT NULL,
            revision INTEGER NOT NULL DEFAULT 0,
            log_floor INTEGER NOT NULL DEFAULT 0,
            snapshot_revision INTEGER NOT NULL DEFAULT -1,
            snapshot_path TEXT, updated_at INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY(space_id,source_id,generation_key,profile_id)
        )
    """)
    await conn.execute("""
        CREATE TABLE IF NOT EXISTS rag_faiss_changes (
            seq INTEGER PRIMARY KEY AUTOINCREMENT,
            space_id TEXT NOT NULL, source_id TEXT NOT NULL,
            generation_key TEXT NOT NULL, profile_id TEXT NOT NULL,
            chunk_id TEXT NOT NULL
        )
    """)
    await conn.execute("""
        CREATE INDEX IF NOT EXISTS idx_rag_faiss_changes_scope
        ON rag_faiss_changes(space_id,source_id,generation_key,profile_id,seq)
    """)
    await conn.execute("""
        CREATE INDEX IF NOT EXISTS idx_rag_chunks_faiss_scope
        ON rag_chunks(space_id,source_id,generation_id,embedding_profile_id)
        WHERE embedding IS NOT NULL
    """)
    await conn.execute("""
        INSERT OR IGNORE INTO rag_faiss_state
            (space_id,source_id,generation_key,profile_id)
        SELECT space_id,source_id,COALESCE(generation_id,''),embedding_profile_id
        FROM rag_chunks WHERE embedding IS NOT NULL AND embedding_profile_id IS NOT NULL
        GROUP BY space_id,source_id,generation_id,embedding_profile_id
    """)
    # Both sides of an UPDATE are recorded: profile/generation changes invalidate
    # the old scope and populate the new one in exactly the main-table transaction.
    def record(alias: str) -> str:
        return f"""
            INSERT INTO rag_faiss_changes
                (space_id,source_id,generation_key,profile_id,chunk_id)
            SELECT {alias}.space_id,{alias}.source_id,COALESCE({alias}.generation_id,''),
                   {alias}.embedding_profile_id,{alias}.id
            WHERE {alias}.embedding IS NOT NULL AND {alias}.embedding_profile_id IS NOT NULL;
            INSERT INTO rag_faiss_state
                (space_id,source_id,generation_key,profile_id,revision,updated_at)
            SELECT {alias}.space_id,{alias}.source_id,COALESCE({alias}.generation_id,''),
                   {alias}.embedding_profile_id,last_insert_rowid(),
                   CAST(strftime('%s','now') AS INTEGER)*1000
            WHERE {alias}.embedding IS NOT NULL AND {alias}.embedding_profile_id IS NOT NULL
            ON CONFLICT(space_id,source_id,generation_key,profile_id)
            DO UPDATE SET revision=excluded.revision,updated_at=excluded.updated_at;
        """
    for name, event, body in (
        ("insert", "INSERT", record("NEW")),
        ("delete", "DELETE", record("OLD")),
        ("update", "UPDATE OF embedding,embedding_profile_id,generation_id,source_id,space_id,id",
         record("OLD") + record("NEW")),
    ):
        await conn.execute(f"""
            CREATE TRIGGER IF NOT EXISTS rag_faiss_{name} AFTER {event} ON rag_chunks
            BEGIN {body} END
        """)


async def validate(conn: aiosqlite.Connection) -> None:
    for table in ("rag_faiss_state", "rag_faiss_changes"):
        rows = await (await conn.execute(f"PRAGMA table_info({table})")).fetchall()
        if "space_id" not in {row[1] for row in rows}:
            raise RuntimeError(f"missing FAISS table: {table}")
    rows = await (await conn.execute(
        "SELECT name FROM sqlite_master WHERE type='trigger' AND name LIKE 'rag_faiss_%'"
    )).fetchall()
    if len(rows) != 3:
        raise RuntimeError("missing FAISS revision triggers")


CHECKSUM = migration_file_checksum(__file__)
