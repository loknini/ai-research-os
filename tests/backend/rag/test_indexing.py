import asyncio
import sqlite3
from contextlib import closing

import pytest

from scripts import database
from scripts.db.repos import rag
from .test_preview import seed_document


@pytest.mark.parametrize(
    "case_module",
    [
        pytest.param(
            "tests.backend._cases.rag.case_rag_v21",
            marks=pytest.mark.core,
            id="generation-and-security",
        ),
        pytest.param("tests.backend._cases.rag.case_rag", id="full-indexing"),
    ],
)
def test_rag_indexing(case_module: str, run_isolated_case) -> None:
    run_isolated_case(case_module)


@pytest.mark.parametrize("scope", ["source", "generation", "document"])
def test_chunk_cleanup_reserves_writer_before_selecting_batch(tmp_path, monkeypatch, scope):
    original_paths = database.DATA_DIR, database.DB_PATH
    db_path = tmp_path / "cleanup.db"
    database.configure_paths(data_dir=tmp_path, db_path=db_path)

    async def exercise():
        await database.init_db()
        await seed_document("alpha", "obsolete", "old", count=2)
        await seed_document("alpha", "current", "new", count=1)
        await seed_document("alpha", "unrelated", count=1, source="another-source")
        select_rows = rag._fetchall
        batch_sizes = []

        with closing(sqlite3.connect(db_path, timeout=0)) as other_writer:
            async def select_then_contend(conn, query, params=()):
                rows = await select_rows(conn, query, params)
                if rows and "FROM rag_chunks" in query:
                    batch_sizes.append(len(rows))
                    with pytest.raises(sqlite3.OperationalError, match="database is locked"):
                        other_writer.execute("BEGIN IMMEDIATE")
                return rows

            monkeypatch.setattr(rag, "_fetchall", select_then_contend)
            remaining = {"unrelated-0"}
            if scope == "source":
                assert await database.clear_rag_chunks("source", "alpha", batch_size=1) == 3
                assert batch_sizes == [1, 1, 1]
            else:
                remaining.add("current-0")
                if scope == "generation":
                    assert await database.clear_rag_generation("source", "alpha", "old", batch_size=1) == 2
                    assert batch_sizes == [1, 1]
                else:
                    assert await database.delete_rag_document("obsolete", "alpha")
                    assert batch_sizes == [2]
            assert {r[0] for r in other_writer.execute("SELECT id FROM rag_chunks")} == remaining
            assert {r[0] for r in other_writer.execute("SELECT chunk_id FROM rag_chunks_fts")} == remaining

    try:
        asyncio.run(exercise())
    finally:
        database.configure_paths(data_dir=original_paths[0], db_path=original_paths[1])
