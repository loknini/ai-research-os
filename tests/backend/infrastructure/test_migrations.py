import pytest

from tests.backend._cases import PROJECT_ROOT


@pytest.mark.core
def test_baseline_matches_original_applied_history() -> None:
    from scripts.db.migrations.runner import migration_file_checksum

    # Pin the checksum recorded by existing databases when v1 was first released.
    # Even a comment-only edit breaks startup for those databases.
    baseline = PROJECT_ROOT / "scripts/db/migrations/v0001_baseline.py"
    assert migration_file_checksum(baseline) == (
        "63b3908ade93a79028be4bcaedf7196c24431ee9dde3ecf6dcbc323b2699a119"
    )


@pytest.mark.parametrize(
    "case_module",
    [
        pytest.param(
            "tests.backend._cases.infrastructure.case_migrations",
            marks=pytest.mark.core,
            id="schema-migrations",
        ),
        pytest.param(
            "tests.backend._cases.infrastructure.case_init_race",
            id="multi-process-init",
        ),
        pytest.param(
            "tests.backend._cases.infrastructure.case_correctness",
            id="correctness-regressions",
        ),
    ],
)
def test_database_and_correctness(case_module: str, run_isolated_case) -> None:
    run_isolated_case(case_module)
