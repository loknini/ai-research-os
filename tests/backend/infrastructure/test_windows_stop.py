import json
from unittest.mock import Mock

import pytest

from backend.server.core.log_maintenance import prepare_layout
from scripts import stop_windows as stop


@pytest.mark.parametrize("requested_port", [None, 5173, 5174])
def test_recorded_service_can_stop_before_listening_and_again_after_exit(tmp_path, monkeypatch, requested_port):
    layout = prepare_layout(tmp_path)
    pid_path = layout.state / "frontend.pid"
    record = layout.state / "frontend.json"
    pid_path.write_text("456")
    record.write_text(json.dumps({"pid": 456, "port": 5174, "requestedPort": 5173, "startedAt": 100.0}))
    running = {456: 100.0}
    monkeypatch.setattr(stop.log_maintenance, "_windows_process_started_at", running.get)
    monkeypatch.setattr(stop, "pid_is_running", running.__contains__)
    monkeypatch.setattr(stop.launcher, "listener", lambda port: None)

    def end_tree(pid, started_at):
        assert running.pop(pid) == started_at

    kill = Mock(side_effect=end_tree)
    monkeypatch.setattr(stop, "stop_recorded_tree", kill)
    stop.stop_service("frontend", layout, requested_port)
    stop.stop_service("frontend", layout, None)
    kill.assert_called_once_with(456, 100.0)
    assert not pid_path.exists() and not record.exists()


def test_explicit_other_port_leaves_recorded_service_running(tmp_path, monkeypatch):
    layout = prepare_layout(tmp_path)
    (layout.state / "backend.pid").write_text("456")
    record = layout.state / "backend.json"
    record.write_text(json.dumps({"pid": 456, "port": 8100, "startedAt": 100.0}))
    monkeypatch.setattr(stop.log_maintenance, "_windows_process_started_at", lambda pid: 100.0)
    monkeypatch.setattr(stop, "pid_is_running", lambda pid: True)
    listener = Mock(return_value=None)
    monkeypatch.setattr(stop.launcher, "listener", listener)
    kill = Mock()
    monkeypatch.setattr(stop, "stop_recorded_tree", kill)
    stop.stop_service("backend", layout, 8300)
    listener.assert_not_called()
    kill.assert_not_called()
    assert record.exists()


@pytest.mark.parametrize("legacy_root", [True, False])
def test_legacy_pid_stops_verified_service_tree(tmp_path, monkeypatch, legacy_root):
    layout = prepare_layout(tmp_path)
    folder = layout.root if legacy_root else layout.state
    (folder / "backend.pid").write_text("456")
    monkeypatch.setattr(stop.log_maintenance, "_windows_process_started_at", lambda pid: 100.0)
    monkeypatch.setattr(stop, "pid_is_running", lambda pid: True)
    monkeypatch.setattr(stop.launcher, "listener", lambda port: 789)
    monkeypatch.setattr(stop.launcher, "backend_health", lambda port: {"instanceId": "789@100000"})
    monkeypatch.setattr(stop.launcher, "process_tree_contains", lambda root, child: root == child or (root, child) == (456, 789))
    kill = Mock()
    monkeypatch.setattr(stop.launcher, "stop_listener", kill)
    stop.stop_service("backend", layout, 8400)
    kill.assert_called_once_with(8400, 789, 456)


def test_recycled_pid_and_unrelated_listener_are_left_running(tmp_path, monkeypatch):
    layout = prepare_layout(tmp_path)
    (layout.state / "frontend.pid").write_text("456")
    record = layout.state / "frontend.json"
    record.write_text(json.dumps({"pid": 456, "port": 5173, "startedAt": 100.0}))
    monkeypatch.setattr(stop.log_maintenance, "_windows_process_started_at", lambda pid: 200.0)
    monkeypatch.setattr(stop, "pid_is_running", lambda pid: True)
    monkeypatch.setattr(stop.launcher, "listener", lambda port: 456)
    monkeypatch.setattr(stop.launcher, "read_local", lambda port, path: b"unrelated web service")
    kill = Mock()
    monkeypatch.setattr(stop, "stop_recorded_tree", kill)
    monkeypatch.setattr(stop.launcher, "stop_listener", kill)
    stop.stop_service("frontend", layout, None)
    kill.assert_not_called()
    assert not record.exists()


@pytest.mark.parametrize("same_deployment,same_tree", [(False, True), (True, False), (True, True)])
def test_backend_fallback_confirms_worker_ownership_and_log_directory(tmp_path, monkeypatch, same_deployment, same_tree):
    layout = prepare_layout(tmp_path)
    monkeypatch.setattr(stop.launcher, "listener", lambda port: 789)
    monkeypatch.setattr(stop.launcher, "backend_health", lambda port: {"instanceId": "101@100000"})
    monkeypatch.setattr(stop.launcher, "process_tree_contains", lambda root, child: same_tree)
    monkeypatch.setattr(stop.log_maintenance, "_windows_process_started_at", lambda pid: 100.0)
    if same_deployment:
        (layout.kind_dir("app") / "app.101.log").touch()
    kill = Mock()
    monkeypatch.setattr(stop.launcher, "stop_listener", kill)
    stop.stop_service("backend", layout, 8400)
    if same_deployment and same_tree:
        kill.assert_called_once_with(8400, 789, 789)
    else:
        kill.assert_not_called()
