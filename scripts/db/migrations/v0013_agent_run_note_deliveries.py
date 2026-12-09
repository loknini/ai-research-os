"""Track the single requested note for each run, including deleted notes."""
import aiosqlite

from .runner import migration_file_checksum

VERSION = 13
NAME = "agent_run_note_deliveries"


async def upgrade(conn: aiosqlite.Connection) -> None:
    await conn.execute("""
        CREATE TABLE IF NOT EXISTS agent_run_note_deliveries (
            space_id TEXT NOT NULL,
            run_id TEXT NOT NULL REFERENCES agent_runs(id) ON DELETE CASCADE,
            status TEXT NOT NULL CHECK(status IN ('pending', 'saved', 'failed')),
            note_id TEXT,
            error TEXT,
            PRIMARY KEY (space_id, run_id),
            CHECK ((status = 'saved') = (note_id IS NOT NULL))
        )
    """)
    await conn.execute("""CREATE INDEX IF NOT EXISTS idx_run_notes_pending
        ON agent_run_note_deliveries(run_id) WHERE status = 'pending'""")


async def validate(conn: aiosqlite.Connection) -> None:
    columns = await (await conn.execute("PRAGMA table_info(agent_run_note_deliveries)")).fetchall()
    if sorted((c["pk"], c["name"]) for c in columns if c["pk"]) != [(1, "space_id"), (2, "run_id")]:
        raise RuntimeError("invalid run note delivery key")


CHECKSUM = migration_file_checksum(__file__)
