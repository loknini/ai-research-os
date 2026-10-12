import asyncio
import sqlite3
from contextlib import asynccontextmanager

import pytest


pytestmark = pytest.mark.core


def test_rag_job_queue(run_isolated_case) -> None:
    run_isolated_case("tests.backend._cases.rag.case_rag_queue")


@pytest.mark.fast
@pytest.mark.parametrize('message', ['database is locked', 'database is busy', 'disk I/O error'])
def test_rag_claim_database_errors_do_not_mask_original_with_nameerror(monkeypatch, capsys, message):
    from scripts.db.repos import rag

    @asynccontextmanager
    async def failing_db(**kwargs):
        raise sqlite3.OperationalError(message)
        yield

    monkeypatch.setattr(rag, 'get_db', failing_db)
    assert asyncio.run(rag.claim_rag_index_job('worker')) is None
    assert ('disk I/O error' in capsys.readouterr().out) == (message == 'disk I/O error')
