"""Read-only counts for the current workspace."""
from ..core import _fetchone, get_db


async def get_workspace_counts(space_id: str) -> dict[str, int]:
    """Count records in one SQLite snapshot, using the dashboard's open-task definition."""
    async with get_db() as conn:
        counts = await _fetchone(conn, """
            SELECT (SELECT COUNT(*) FROM papers WHERE space_id = ?) AS papers,
                   (SELECT COUNT(*) FROM notes WHERE space_id = ?) AS notes,
                   (SELECT COUNT(*) FROM software_projects WHERE space_id = ?) AS projects,
                   COUNT(*) AS tasks,
                   COUNT(CASE WHEN COALESCE(status, 'todo') NOT IN ('done', 'archived') THEN 1 END) AS openTasks
            FROM tasks WHERE space_id = ?
        """, (space_id, space_id, space_id, space_id))
        return dict(counts)
