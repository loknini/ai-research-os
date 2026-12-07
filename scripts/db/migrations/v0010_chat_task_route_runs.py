"""Look up the task attached to a dispatched run within its space."""
from __future__ import annotations

import aiosqlite

from .runner import migration_file_checksum

VERSION = 10
NAME = "chat_task_route_runs"


async def upgrade(conn: aiosqlite.Connection) -> None:
    await conn.execute("""
        CREATE INDEX IF NOT EXISTS idx_chat_task_routes_run
        ON chat_task_routes(space_id, CAST(json_extract(receipt, '$.runId') AS TEXT))
        WHERE task_id IS NOT NULL AND json_valid(receipt)
          AND json_type(receipt, '$.runId') = 'text'
    """)


async def validate(conn: aiosqlite.Connection) -> None:
    indexes = await (await conn.execute("PRAGMA index_list(chat_task_routes)")).fetchall()
    if not any(row["name"] == "idx_chat_task_routes_run" and row["partial"] for row in indexes):
        raise RuntimeError("missing dispatched run index for chat_task_routes")


CHECKSUM = migration_file_checksum(__file__)
