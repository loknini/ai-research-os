"""Shared filesystem locations for the backend and its standalone scripts."""
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DATA_DIR = PROJECT_ROOT / "data"


def resolve_data_dir(value: str | Path | None) -> Path:
    return (PROJECT_ROOT / (value or DEFAULT_DATA_DIR)).resolve()


def resolve_db_path(value: str | Path | None, data_dir: Path) -> Path:
    return (PROJECT_ROOT / (value or data_dir / "ai_research_os.db")).resolve()
