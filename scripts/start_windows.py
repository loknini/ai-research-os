"""Windows service launcher used by start.bat."""
from __future__ import annotations

import argparse
import ctypes
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from contextlib import contextmanager
from http.client import HTTPException
from pathlib import Path
from urllib.request import ProxyHandler, build_opener

from backend.server.core.log_maintenance import (
    LogLayout, _windows_process_started_at, cleanup_stale_state_files, prepare_layout,
)
from scripts.process_utils import pid_is_running
from scripts.storage_paths import resolve_data_dir

ROOT = Path(__file__).resolve().parents[1]
FRONTEND = ROOT / "frontend"
VENV = ROOT / ".venv"
PYTHON = VENV / "Scripts" / "python.exe"
LOCAL_HTTP = build_opener(ProxyHandler({}))
BACKEND_PROBE = """
import aiosqlite, dotenv, fastapi, faiss, jsonschema, multipart, numpy
import pydantic, pydantic_settings, pymupdf, requests, uvicorn

index = faiss.IndexFlatL2(2)
vectors = numpy.array([[1., 0.]], dtype=numpy.float32)
index.add(vectors)
assert index.search(vectors, 1)[0][0, 0] == 0
"""


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="start.bat", description="启动 AI-Research-OS")
    parser.add_argument("-SkipBackend", action="store_true", help="仅启动前端")
    parser.add_argument("-SkipFrontend", action="store_true", help="仅启动后端")
    parser.add_argument("-SkipLLM", action="store_true", help="兼容选项，启动只检查本机健康接口")
    parser.add_argument("-ReuseBackend", action="store_true", help="复用已运行的健康后端")
    parser.add_argument("-Restart", action="store_true", help="重启指定端口上的本项目服务")
    parser.add_argument("-FrontendPort", type=int, default=5173, metavar="PORT")
    parser.add_argument("-ApiPort", type=int, default=8000, metavar="PORT")
    parser.add_argument("-ApiWorkers", type=int, default=0, metavar="N", help="交互模式的后端进程数")
    parser.add_argument("-DataDir", metavar="PATH", help="数据目录")
    parser.add_argument("-LogDir", metavar="PATH", help="日志及 PID 目录")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("-Background", action="store_true", help="后台运行（默认）")
    mode.add_argument("-ShowTerminals", action="store_true", help="打开服务终端")
    # PowerShell parameter names were case insensitive.
    options = {flag.lower(): flag for action in parser._actions for flag in action.option_strings}
    args = parser.parse_args([options.get(arg.lower(), arg) for arg in argv])
    if not all(1 <= port <= 65535 for port in (args.ApiPort, args.FrontendPort)):
        parser.error("端口应在 1–65535 之间")
    if args.ApiWorkers < 0:
        parser.error("-ApiWorkers 应为非负整数")
    return args


def data_directory(value: str | None) -> Path:
    setting = ROOT / ".airos-data-dir"
    if not value and setting.is_file():
        with setting.open(encoding="utf-8-sig") as handle:
            value = handle.readline().strip()
    return resolve_data_dir(value or os.getenv("DATA_DIR"))


def sync_backend_dependencies() -> None:
    if not PYTHON.is_file():
        subprocess.run([sys.executable, "-m", "venv", VENV], check=True)
    requirements = ROOT / "backend" / "requirements.txt"
    stamp = VENV / ".airos-requirements.sha256"
    digest = hashlib.sha256(requirements.read_bytes()).hexdigest()
    if stamp.is_file() and stamp.read_text(encoding="ascii").strip() == digest:
        probe = subprocess.run([PYTHON, "-c", BACKEND_PROBE], stderr=subprocess.DEVNULL)
        if probe.returncode == 0:
            return
    subprocess.run([PYTHON, "-m", "pip", "install", "-r", requirements], check=True)
    subprocess.run([PYTHON, "-c", BACKEND_PROBE], check=True)
    stamp.write_text(digest, encoding="ascii")


def listener(port: int) -> int | None:
    result = subprocess.check_output(["netstat", "-ano"])
    for line in result.splitlines():
        fields = line.split()
        # A listening socket has a wildcard peer on port zero, in every locale.
        if len(fields) == 5 and fields[0] == b"TCP" and fields[2].endswith(b":0"):
            if fields[1].rsplit(b":", 1)[-1] == str(port).encode("ascii"):
                return int(fields[4])
    return None


def read_local(port: int, path: str) -> bytes:
    try:
        with LOCAL_HTTP.open(f"http://127.0.0.1:{port}{path}", timeout=2) as response:
            return response.read(128 * 1024)
    except (OSError, ValueError, HTTPException):
        return b""


def backend_health(port: int) -> dict:
    try:
        status = json.loads(read_local(port, "/api/healthz"))
    except (ValueError, UnicodeError):
        return {}
    if (isinstance(status, dict) and status.get("status") == "ok"
            and "instanceId" in status and "siblingInstances" in status):
        return status
    return {}


def process_tree_contains(root_pid: int, pid: int) -> bool:
    """Walk the Windows parent chain, including venv and npm launcher processes."""
    kernel = ctypes.windll.kernel32
    kernel.OpenProcess.restype = ctypes.c_void_p
    query = ctypes.windll.ntdll.NtQueryInformationProcess
    seen = set()
    while pid > 0 and pid not in seen:
        if pid == root_pid:
            return True
        seen.add(pid)
        handle = kernel.OpenProcess(0x1000, False, pid)
        if not handle:
            break
        try:
            # PROCESS_BASIC_INFORMATION's last field is InheritedFromUniqueProcessId.
            basic = (ctypes.c_size_t * 6)()
            if query(ctypes.c_void_p(handle), 0, ctypes.byref(basic), ctypes.sizeof(basic), None) != 0:
                break
            pid = basic[5]
        finally:
            kernel.CloseHandle(ctypes.c_void_p(handle))
    return False


def stop_listener(port: int, pid: int, root_pid: int | None = None) -> None:
    root_pid = root_pid or pid
    if listener(port) != pid or not process_tree_contains(root_pid, pid):
        raise RuntimeError(f"端口 {port} 的监听进程已改变，请重新启动。")
    subprocess.run(["taskkill", "/PID", str(root_pid), "/T", "/F"], check=True)
    for _ in range(15):
        if listener(port) is None:
            return
        time.sleep(0.5)
    raise RuntimeError(f"端口 {port} 未释放。")


def tracked_pid(layout: LogLayout, name: str) -> int | None:
    path = layout.state / f"{name}.pid"
    try:
        pid = int(path.read_text(encoding="ascii"))
    except (FileNotFoundError, ValueError):
        return None
    return pid if pid_is_running(pid) else None


def check_backend_port(args: argparse.Namespace, tracked: int | None) -> tuple[bool, int | None]:
    # Use the backend's heartbeat expiry and PID checks, including on the first
    # launch when this helper itself may still be running outside the new venv.
    inspect = (
        "import json; from backend.server.core.config import DB_PATH; "
        "from backend.server.core.instance_guard import list_siblings; "
        "print(json.dumps([str(DB_PATH.resolve()), list_siblings()]))"
    )
    db_path, records = json.loads(subprocess.check_output([PYTHON, "-c", inspect], cwd=ROOT))
    for item in records:
        if item.get("port") != args.ApiPort:
            raise RuntimeError(f"同一数据目录已有后端运行在端口 {item.get('port')}。")
    pid = listener(args.ApiPort)
    if tracked and (pid is None or not process_tree_contains(tracked, pid)):
        raise RuntimeError("日志目录记录的后端正在其他端口运行。请先停止它，或指定独立的 -LogDir。")
    if pid is None:
        return True, None
    health = backend_health(args.ApiPort)
    db = health.get("db", {})
    worker = str(health.get("instanceId", "")).partition("@")[0]
    supervisors = {str(row["supervisorPid"]) for row in records if row.get("port") == args.ApiPort}
    if (not isinstance(db, dict) or not isinstance(db.get("path"), str) or not db["path"]
            or Path(db["path"]).resolve() != Path(db_path)
            or not (str(pid) == worker or str(pid) in supervisors)):
        raise RuntimeError(f"端口 {args.ApiPort} 由其他服务占用（PID {pid}）。")
    if args.ReuseBackend and not args.Restart:
        print(f"复用后端 http://localhost:{args.ApiPort}")
        return False, None
    return True, pid


def frontend_environment(api_port: int, background: bool) -> dict[str, str]:
    env = os.environ.copy()
    env["VITE_API_TARGET"] = f"http://localhost:{api_port}"
    if background:
        env.pop("FORCE_COLOR", None)
        env.update(NO_COLOR="1", npm_config_color="false")
    return env


def rotate_launcher_log(path: Path) -> None:
    if path.is_file() and path.stat().st_size > 10 * 1024 * 1024:
        for i in range(4, 0, -1):
            old = Path(f"{path}.{i}")
            if old.exists():
                old.replace(f"{path}.{i + 1}")
        path.replace(f"{path}.1")


def spawn_service(name: str, command: list, cwd: Path, env, layout: LogLayout, background: bool) -> subprocess.Popen:
    if background:
        out = layout.launcher / f"{name}.log"
        err = layout.launcher / f"{name}.err.log"
        rotate_launcher_log(out)
        rotate_launcher_log(err)
        with out.open("ab") as stdout, err.open("ab") as stderr:
            process = subprocess.Popen(
                command, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=stdout, stderr=stderr,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
    else:
        process = subprocess.Popen(command, cwd=cwd, env=env, creationflags=subprocess.CREATE_NEW_CONSOLE)
    return process


def wait_service(name: str, process: subprocess.Popen, port: int, log_path: Path) -> None:
    deadline = time.monotonic() + 45
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"{name} 提前退出（{process.returncode}），请查看 {log_path}")
        ready = backend_health(port) if name == "backend" else b"/@vite/client" in read_local(port, "/")
        if ready and process_tree_contains(process.pid, listener(port) or 0):
            print(f"{name} 已就绪 http://localhost:{port}")
            return
        time.sleep(0.5)
    raise RuntimeError(f"{name} 尚未通过就绪检查，请查看 {log_path}")


@contextmanager
def startup_lock(layout: LogLayout):
    import msvcrt

    with (layout.state / "launcher.lock").open("a+b") as handle:
        handle.seek(0)
        try:
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            raise RuntimeError("已有启动器正在操作这个日志目录。") from exc
        yield  # Closing the file releases the Windows byte-range lock.


def main(argv: list[str]) -> None:
    args = parse_args(argv)
    if os.name != "nt":
        raise RuntimeError("请在 Windows 使用 start.bat，或在 Linux/macOS 使用 start.sh。")
    data = data_directory(args.DataDir)
    layout = prepare_layout((ROOT / (args.LogDir or "logs")).resolve())
    os.environ.update(DATA_DIR=str(data), LOG_DIR=str(layout.root), PYTHONUTF8="1")
    for name in ("papers", "experiments", "software", "knowledge"):
        (data / name).mkdir(parents=True, exist_ok=True)
    with startup_lock(layout):
        launch(args, layout)
    print(f"数据目录 {data}\n日志目录 {layout.root}\n停止服务可运行 .\\stop.bat")


def launch(args: argparse.Namespace, layout: LogLayout) -> None:
    background = not args.ShowTerminals
    cleanup_stale_state_files(layout)
    be_root = tracked_pid(layout, "backend")
    fe_root = tracked_pid(layout, "frontend")
    be_restart = fe_restart = None
    start_backend, start_frontend = not args.SkipBackend, not args.SkipFrontend
    frontend_port = args.FrontendPort
    if not args.SkipBackend:
        sync_backend_dependencies()
        start_backend, be_restart = check_backend_port(args, be_root)
    if not args.SkipFrontend:
        npm = shutil.which("npm.cmd")
        if not npm:
            raise RuntimeError("启动前端需要 Node.js 和 npm。")
        if not (FRONTEND / "node_modules").is_dir():
            subprocess.run([npm, "install"], cwd=FRONTEND, check=True)
        previous = {}
        if fe_root:
            try:
                saved = json.loads((layout.state / "frontend.json").read_text(encoding="ascii"))
                if isinstance(saved, dict) and saved.get("pid") == fe_root:
                    previous = saved
            except (FileNotFoundError, ValueError):
                pass
        if previous.get("requestedPort") == frontend_port and isinstance(previous.get("port"), int):
            frontend_port = previous["port"]
        pid = listener(frontend_port)
        if fe_root:
            if not pid or not process_tree_contains(fe_root, pid):
                raise RuntimeError("日志目录记录的前端正在其他端口运行。请先停止它，或指定独立的 -LogDir。")
            if args.Restart or previous.get("apiPort") != args.ApiPort:
                fe_restart = pid
            else:
                start_frontend = False
                print(f"复用前端 http://localhost:{frontend_port}")
        elif pid is not None:
            if args.Restart:
                raise RuntimeError(f"端口 {frontend_port} 的进程不属于此日志目录（PID {pid}）。")
            while frontend_port == args.ApiPort or listener(frontend_port) is not None:
                frontend_port += 1
                if frontend_port > 65535:
                    raise RuntimeError("没有可用的相邻前端端口。")
            print(f"端口 {args.FrontendPort} 已占用，前端改用 {frontend_port}。")
    if start_frontend and frontend_port == args.ApiPort:
        raise RuntimeError("前后端需要不同的端口。")
    if be_restart:
        stop_listener(args.ApiPort, be_restart, be_root)
    if fe_restart:
        stop_listener(frontend_port, fe_restart, fe_root)
    maintenance = subprocess.run(
        [sys.executable, "-m", "backend.server.core.log_maintenance", "prepare", "--log-dir", layout.root],
        cwd=ROOT, stdout=subprocess.DEVNULL,
    )
    if maintenance.returncode:
        print("日志维护失败，请检查日志目录。", file=sys.stderr)
    services = []
    if start_backend:
        if background:
            if args.ApiWorkers > 1:
                print("Windows 后台固定使用 1 个 worker。多 worker 可用 -ShowTerminals。")
            command = [PYTHON, "-m", "backend.server.windows_daemon", "--port", str(args.ApiPort)]
        else:
            workers = args.ApiWorkers or min(os.cpu_count() or 1, 4)
            command = [PYTHON, "-m", "uvicorn", "backend.server.main:app", "--port", str(args.ApiPort),
                       "--workers", str(workers), "--log-config", ROOT / "backend" / "uvicorn-log-config.json"]
        services.append(("backend", command, ROOT, os.environ, args.ApiPort))
    if start_frontend:
        command = [npm, "run", "dev", "--", "--port", str(frontend_port), "--strictPort"]
        services.append(("frontend", command, FRONTEND, frontend_environment(args.ApiPort, background), frontend_port))
    started = []
    try:
        for name, command, cwd, env, port in services:
            process = spawn_service(name, command, cwd, env, layout, background)
            started.append((name, process))
            pid_file = layout.state / f"{name}.pid"
            pid_file.write_text(str(process.pid), encoding="ascii")
            created = _windows_process_started_at(process.pid)
            if created is not None:
                metadata = {"pid": process.pid, "port": port, "startedAt": created}
                if name == "frontend":
                    metadata.update(requestedPort=args.FrontendPort, apiPort=args.ApiPort)
                tmp = pid_file.with_suffix(".json.tmp")
                tmp.write_text(json.dumps(metadata), encoding="ascii")
                tmp.replace(pid_file.with_suffix(".json"))
            wait_service(name, process, port, layout.launcher / f"{name}.err.log")
    except BaseException:
        # Only roll back processes created by this invocation. Keep state for
        # stop.bat if Windows denies termination.
        for name, process in reversed(started):
            if process.poll() is None:
                subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"])
            if process.poll() is not None:
                for ext in ("pid", "json"):
                    (layout.state / f"{name}.{ext}").unlink(missing_ok=True)
        raise


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except (OSError, RuntimeError, subprocess.CalledProcessError) as exc:
        print(f"启动失败：{exc}", file=sys.stderr)
        sys.exit(1)
