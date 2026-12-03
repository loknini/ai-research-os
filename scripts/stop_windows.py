"""Stop the local Windows services launched by start.bat."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from backend.server.core import log_maintenance
from scripts import start_windows as launcher
from scripts.process_utils import pid_is_running


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="stop.bat", description="停止 AI-Research-OS 后端和前端")
    parser.add_argument("-ApiPort", type=int, help="指定后端端口（缺少 PID 记录时默认为 8000）")
    parser.add_argument("-FrontendPort", type=int, help="指定前端端口（缺少 PID 记录时默认为 5173）")
    parser.add_argument("-LogDir", default="logs", help="启动时使用的日志目录")
    options = {flag.lower(): flag for action in parser._actions for flag in action.option_strings}
    args = parser.parse_args([options.get(arg.lower(), arg) for arg in argv])
    if any(port is not None and not 1 <= port <= 65535 for port in (args.ApiPort, args.FrontendPort)):
        parser.error("端口应在 1–65535 之间")
    return args


def read_record(path: Path) -> dict:
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return {}
    return record if isinstance(record, dict) else {}


def stop_recorded_tree(pid: int, started_at: float) -> None:
    # A PID can be reassigned after either service exits. Recheck its creation
    # time immediately before taskkill and while waiting for the old tree.
    created = log_maintenance._windows_process_started_at
    if created(pid) != started_at:
        return
    result = subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True)
    for _ in range(30):
        if not pid_is_running(pid) or created(pid) != started_at:
            return
        if result.returncode:
            break
        time.sleep(0.2)
    raise RuntimeError(f"无法停止 PID {pid}，请检查进程状态和权限。")


def stop_by_port(name: str, layout: log_maintenance.LogLayout, port: int, legacy_pid: int | None) -> None:
    owner = launcher.listener(port)
    if owner is None:
        print(f"{name} 端口 {port} 空闲。")
        return

    has_root = bool(legacy_pid and launcher.process_tree_contains(legacy_pid, owner))
    if name == "backend":
        # Vite also proxies /api/healthz. Bind the returned worker to the
        # listener and, absent a recorded launcher, to this deployment's logs.
        instance = str(launcher.backend_health(port).get("instanceId", "")).split("@", 1)[0]
        worker = int(instance) if instance.isascii() and instance.isdigit() else 0
        created = log_maintenance._windows_process_started_at(worker) if worker else None
        log = layout.kind_dir("app") / f"app.{worker}.log"
        local_log = created is not None and log.is_file() and log.stat().st_mtime >= created
        identified = bool(worker and launcher.process_tree_contains(owner, worker) and (has_root or local_log))
    else:
        page = launcher.read_local(port, "/") if has_root else b""
        identified = b"<title>AI Research OS</title>" in page and b"/@vite/client" in page
    if not identified:
        print(f"端口 {port} 无法确认为此日志目录启动的 {name}，已跳过（PID {owner}）。")
        return
    launcher.stop_listener(port, owner, legacy_pid if has_root else owner)
    print(f"{name} 已停止（端口 {port}）。")


def stop_service(name: str, layout: log_maintenance.LogLayout, requested_port: int | None) -> None:
    pid_path = layout.state / f"{name}.pid"
    if not pid_path.exists():
        pid_path = layout.root / f"{name}.pid"
    try:
        pid_stat = pid_path.stat()
        pid = int(pid_path.read_text(encoding="utf-8-sig").strip())
    except (FileNotFoundError, ValueError):
        pid_stat, pid = None, 0

    record_path = layout.state / f"{name}.json"
    record = read_record(record_path)
    recorded_port = record.get("port")
    created = log_maintenance._windows_process_started_at(pid) if pid > 0 else None
    matched = (
        created is not None and record.get("pid") == pid and record.get("startedAt") == created
        and isinstance(recorded_port, int) and 1 <= recorded_port <= 65535
    )
    if record and not matched and record.get("pid") == pid and read_record(record_path) == record:
        record_path.unlink(missing_ok=True)
    if matched:
        if requested_port not in (None, recorded_port, record.get("requestedPort")):
            print(f"{name} 记录端口为 {recorded_port}，已跳过所指定的端口 {requested_port}。")
            return
        stop_recorded_tree(pid, created)
        print(f"{name} 已停止（PID {pid}）。")
        if read_record(record_path) == record:
            record_path.unlink(missing_ok=True)
    else:
        legacy_pid = pid if not record and pid_stat and created is not None and created <= pid_stat.st_mtime else None
        port = requested_port or (8000 if name == "backend" else 5173)
        stop_by_port(name, layout, port, legacy_pid)

    if pid_stat and not pid_is_running(pid):
        try:
            if pid_path.stat().st_mtime_ns == pid_stat.st_mtime_ns:
                pid_path.unlink()
        except FileNotFoundError:
            pass


def main(argv: list[str]) -> int:
    args = parse_args(argv)
    if os.name != "nt":
        raise RuntimeError("请在 Windows 使用 stop.bat。")
    layout = log_maintenance.prepare_layout((launcher.ROOT / args.LogDir).resolve())
    with launcher.startup_lock(layout):
        return stop_all(args, layout)


def stop_all(args: argparse.Namespace, layout: log_maintenance.LogLayout) -> int:
    ok = True
    for name, port in (("backend", args.ApiPort), ("frontend", args.FrontendPort)):
        try:
            stop_service(name, layout, port)
        except (OSError, RuntimeError, subprocess.CalledProcessError) as exc:
            ok = False
            print(f"{name} 停止失败：{exc}", file=sys.stderr)
    result = subprocess.run(
        [sys.executable, "-m", "backend.server.core.log_maintenance", "prepare", "--log-dir", layout.root],
        cwd=launcher.ROOT, stdout=subprocess.DEVNULL,
    )
    if result.returncode:
        print("日志归档失败。", file=sys.stderr)
    return 0 if ok and result.returncode == 0 else 1


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except (OSError, RuntimeError) as exc:
        print(f"停止失败：{exc}", file=sys.stderr)
        sys.exit(1)
