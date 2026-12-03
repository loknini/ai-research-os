import json
import os
import sqlite3
import subprocess
import sys

import pytest


@pytest.mark.core
def test_formula_history_cli_preserves_results_and_space_scope(isolated_runtime, project_root):
    db_path = isolated_runtime.data_dir / "formulas.db"
    env = {**os.environ, "DB_PATH": str(db_path)}
    subprocess.run([sys.executable, "-m", "scripts.database"], cwd=project_root, env=env, check=True)
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "INSERT INTO formula_history (id, space_id, latex_code, created_at) VALUES (?, ?, ?, ?)",
            ("sample", "alpha", "x", 1),
        )

    def run(action, *values, space="alpha"):
        result = subprocess.run(
            [sys.executable, "-m", "scripts.formula_service", action, "sample", *values],
            cwd=project_root, env={**env, "AIROS_DB_ALREADY_INITIALIZED": "1", "SPACE_ID": space},
            capture_output=True, text=True, encoding="utf-8", check=True,
        )
        return json.loads(result.stdout)

    updates = json.dumps({"latexCode": "y", "is_favorite": True, "tags": ["公式"], "note": "revised"})
    assert run("history_update", updates, space="bravo") == {
        "success": False, "updated": False, "notFound": True,
    }
    assert run("history_delete", space="bravo") == {"success": False, "deleted": False, "notFound": True}
    assert run("history_update", updates) == {"success": True, "updated": True}
    with sqlite3.connect(db_path) as conn:
        latex, favorite, tags, note = conn.execute(
            "SELECT latex_code, is_favorite, tags, note FROM formula_history WHERE id = 'sample'"
        ).fetchone()
    assert (latex, favorite, json.loads(tags), note) == ("y", 1, ["公式"], "revised")
    assert run("history_delete") == {"success": True, "deleted": True}

    # Point the same CLI at an empty database to distinguish storage failures from missing records.
    env["DB_PATH"] = str(isolated_runtime.data_dir / "empty.db")
    assert run("history_update", updates) == {"success": False, "updated": False, "error": "UPDATE_FAILED"}
    assert run("history_delete") == {"success": False, "deleted": False, "error": "DELETE_FAILED"}
