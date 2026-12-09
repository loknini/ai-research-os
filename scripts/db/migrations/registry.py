"""Ordered migration registry for the application schema."""
from __future__ import annotations

import aiosqlite

from .runner import Migration
from .v0001_baseline import BaselineContext
from . import v0001_baseline
from . import v0002_rag_resume
from . import v0003_rag_incremental
from . import v0004_rag_provenance
from . import v0005_rag_index_io
from . import v0006_rag_faiss
from . import v0007_chat_experts
from . import v0008_chat_attachments
from . import v0009_chat_task_routes
from . import v0010_chat_task_route_runs
from . import v0011_personal_skills
from . import v0012_personal_skill_change_receipts
from . import v0013_agent_run_note_deliveries
from ..schema import validate_schema


def build_migrations(
    context: BaselineContext,
    *,
    baseline_retries: int = 8,
) -> tuple[Migration, ...]:
    """Return every supported migration in strict version order."""

    async def apply_baseline(_conn: aiosqlite.Connection | None) -> None:
        await v0001_baseline.upgrade(context, max_retries=baseline_retries)

    async def validate_baseline(conn: aiosqlite.Connection) -> None:
        await validate_schema(
            conn,
            space_tables=context.space_tables,
            schema_version=1,
            require_foreign_keys=False,
        )

    return (
        Migration(
            version=v0001_baseline.VERSION,
            name=v0001_baseline.NAME,
            checksum=v0001_baseline.CHECKSUM,
            upgrade=apply_baseline,
            transactional=False,
            validate=validate_baseline,
        ),
        Migration(
            version=v0002_rag_resume.VERSION,
            name=v0002_rag_resume.NAME,
            checksum=v0002_rag_resume.CHECKSUM,
            upgrade=v0002_rag_resume.upgrade,
            validate=v0002_rag_resume.validate,
        ),
        Migration(
            version=v0003_rag_incremental.VERSION,
            name=v0003_rag_incremental.NAME,
            checksum=v0003_rag_incremental.CHECKSUM,
            upgrade=v0003_rag_incremental.upgrade,
            validate=v0003_rag_incremental.validate,
        ),
        Migration(
            version=v0004_rag_provenance.VERSION,
            name=v0004_rag_provenance.NAME,
            checksum=v0004_rag_provenance.CHECKSUM,
            upgrade=v0004_rag_provenance.upgrade,
            validate=v0004_rag_provenance.validate,
        ),
        Migration(
            version=v0005_rag_index_io.VERSION,
            name=v0005_rag_index_io.NAME,
            checksum=v0005_rag_index_io.CHECKSUM,
            upgrade=v0005_rag_index_io.upgrade,
            validate=v0005_rag_index_io.validate,
        ),
        Migration(
            version=v0006_rag_faiss.VERSION,
            name=v0006_rag_faiss.NAME,
            checksum=v0006_rag_faiss.CHECKSUM,
            upgrade=v0006_rag_faiss.upgrade,
            validate=v0006_rag_faiss.validate,
        ),
        Migration(
            version=v0007_chat_experts.VERSION,
            name=v0007_chat_experts.NAME,
            checksum=v0007_chat_experts.CHECKSUM,
            upgrade=v0007_chat_experts.upgrade,
            validate=v0007_chat_experts.validate,
        ),
        Migration(
            version=v0008_chat_attachments.VERSION,
            name=v0008_chat_attachments.NAME,
            checksum=v0008_chat_attachments.CHECKSUM,
            upgrade=v0008_chat_attachments.upgrade,
            validate=v0008_chat_attachments.validate,
        ),
        Migration(
            version=v0009_chat_task_routes.VERSION,
            name=v0009_chat_task_routes.NAME,
            checksum=v0009_chat_task_routes.CHECKSUM,
            upgrade=v0009_chat_task_routes.upgrade,
            validate=v0009_chat_task_routes.validate,
        ),
        Migration(
            version=v0010_chat_task_route_runs.VERSION,
            name=v0010_chat_task_route_runs.NAME,
            checksum=v0010_chat_task_route_runs.CHECKSUM,
            upgrade=v0010_chat_task_route_runs.upgrade,
            validate=v0010_chat_task_route_runs.validate,
        ),
        Migration(
            version=v0011_personal_skills.VERSION,
            name=v0011_personal_skills.NAME,
            checksum=v0011_personal_skills.CHECKSUM,
            upgrade=v0011_personal_skills.upgrade,
            validate=v0011_personal_skills.validate,
        ),
        Migration(
            version=v0012_personal_skill_change_receipts.VERSION,
            name=v0012_personal_skill_change_receipts.NAME,
            checksum=v0012_personal_skill_change_receipts.CHECKSUM,
            upgrade=v0012_personal_skill_change_receipts.upgrade,
            validate=v0012_personal_skill_change_receipts.validate,
        ),
        Migration(
            version=v0013_agent_run_note_deliveries.VERSION,
            name=v0013_agent_run_note_deliveries.NAME,
            checksum=v0013_agent_run_note_deliveries.CHECKSUM,
            upgrade=v0013_agent_run_note_deliveries.upgrade,
            validate=v0013_agent_run_note_deliveries.validate,
        ),
    )


__all__ = ["build_migrations"]
