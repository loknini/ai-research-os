import json
import os
from pathlib import Path
import subprocess
import sys

import pytest


@pytest.mark.fast
def test_data_paths_are_independent_of_working_directory(tmp_path, project_root, monkeypatch):
    from scripts.storage_paths import resolve_data_dir, resolve_db_path

    monkeypatch.chdir(tmp_path)
    assert resolve_data_dir(None) == project_root / "data"
    assert resolve_data_dir("custom") == project_root / "custom"
    assert resolve_db_path(None, tmp_path) == tmp_path / "ai_research_os.db"
    assert resolve_db_path("custom.db", tmp_path) == project_root / "custom.db"

    env = dict(os.environ, PYTHONPATH=str(project_root))
    env.pop("DATA_DIR", None)
    result = subprocess.run(
        [sys.executable, "-c", "from scripts.swanlab_integration import DATA_DIR; print(DATA_DIR)"],
        cwd=tmp_path, env=env, text=True, capture_output=True, check=True,
    )
    assert Path(result.stdout.strip()) == project_root / "data"


@pytest.mark.fast
def test_swanlab_reads_and_writes_use_one_directory(isolated_runtime, project_root):
    root = isolated_runtime.root
    storage = root / "configured data"
    env = dict(os.environ, DATA_DIR=str(storage), PYTHONPATH=str(project_root))

    def run(*args):
        return subprocess.run(
            [sys.executable, *args], cwd=root, env=env, text=True, encoding="utf-8",
            capture_output=True, check=True, timeout=15,
        ).stdout

    module = ("-m", "scripts.swanlab_api")
    status = json.loads(run(*module, "check_status"))
    assert status["status"]["connection"] == "not_configured"
    assert json.loads(run(str(project_root / "scripts/swanlab_api.py"), "get_config"))["config"] is None
    assert json.loads(run(*module, "get_cached_data"))["success"] is False
    assert not storage.exists()

    result = json.loads(run(*module, "save_config", json.dumps({"apiKey": "test-key"})))
    assert result["success"]
    assert (storage / ".swanlab/config.json").is_file()
    assert json.loads(run(*module, "get_config"))["config"]["api_key_configured"]

    # A cache write must also work before any configuration file exists.
    env["DATA_DIR"] = str(root / "fresh data")
    run("-c", "from scripts.swanlab_integration import SwanLabIntegration; "
              "SwanLabIntegration()._cache_data({'experiments': []})")
    assert (root / "fresh data/.swanlab/cache.json").is_file()
    assert json.loads(run(*module, "get_cached_data"))["data"] == {"experiments": []}
