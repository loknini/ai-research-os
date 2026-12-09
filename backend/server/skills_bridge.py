"""Load Agent Skills bundles and adapt explicitly configured local tools to function calls.

Each bundle supplies portable instructions in SKILL.md. An optional ai-research-os.json
binds a local tool ID and subprocess command. Installed pre-migration bundles can still
supply the original host settings in frontmatter.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata
import uuid
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any, Dict, List, Optional, TextIO

import yaml

from .core import config

SKILLS_DIR = Path(__file__).resolve().parent.parent / "skills"
_MANIFEST = "ai-research-os.json"
_LEGACY_FIELDS = {"enabled", "type", "command", "parameters", "timeout"}
_FUNCTION_NAME = re.compile(r"[a-zA-Z0-9_-]{1,64}")
_REFERENCE_CHARS = 16000
logger = logging.getLogger(__name__)


def _safe_error(value: Any, limit: int = 240) -> str:
    """保留有用日志摘要，同时避免复制完整工具输出或请求数据。"""
    return " ".join(str(value or "").split())[:limit]


def _parse_frontmatter(stream: TextIO, *, legacy_fields: bool = True) -> dict:
    if stream.readline().rstrip() != "---":
        raise ValueError("missing YAML frontmatter")
    lines = []
    for line in stream:
        if line.rstrip() == "---":
            break
        lines.append(line)
    else:
        raise ValueError("unclosed YAML frontmatter")
    source = "".join(lines)
    # Agent Skills metadata is textual, including names such as "on" and "123".
    meta = yaml.load(source, Loader=yaml.BaseLoader)
    if not isinstance(meta, dict):
        raise ValueError("frontmatter must be a mapping")
    if legacy_fields and _LEGACY_FIELDS.intersection(meta):
        # Legacy parameter schemas and switches use native JSON/YAML value types.
        legacy = yaml.safe_load(source)
        meta.update({k: legacy[k] for k in _LEGACY_FIELDS if k in legacy})
    return meta


def _standard_name(meta: dict, directory: Path) -> str:
    name = meta.get("name")
    if not isinstance(name, str):
        raise ValueError("name must be a string")
    name = unicodedata.normalize("NFKC", name)
    if (not 1 <= len(name) <= 64 or name != unicodedata.normalize("NFKC", directory.name)
            or name != name.lower() or any(not part.isalnum() for part in name.split("-"))):
        raise ValueError("name must match its directory and contain lowercase letters, digits or single hyphens")
    description = meta.get("description")
    if not isinstance(description, str) or not description.strip() or len(description) > 1024:
        raise ValueError("description must contain 1–1024 characters")
    if "compatibility" in meta:
        compat = meta["compatibility"]
        if not isinstance(compat, str) or not compat.strip() or len(compat) > 500:
            raise ValueError("compatibility must contain 1–500 characters")
    if "metadata" in meta:
        metadata = meta["metadata"]
        if not isinstance(metadata, dict) or not all(isinstance(v, str) for v in metadata.values()):
            raise ValueError("metadata must map strings to strings")
    for key in ("license", "allowed-tools"):
        if key in meta and not isinstance(meta[key], str):
            raise ValueError(f"{key} must be a string")
    return name


def _default_tool_name(skill_name: str, namespace: str = "") -> str:
    candidate = f"{namespace}-{skill_name}" if namespace else skill_name
    if _FUNCTION_NAME.fullmatch(candidate):
        return candidate
    # Agent Skills accepts Unicode. OpenAI-compatible tool IDs are ASCII-only.
    digest = hashlib.sha256(skill_name.encode("utf-8")).hexdigest()[:24]
    return f"{namespace}-_{digest}" if namespace else f"skill-{digest}"


def _external_document(skill_md: Path, *, read_body: bool = False) -> tuple[str, str, str]:
    file = skill_md.resolve(strict=True)
    if not file.is_relative_to(skill_md.parent.resolve(strict=True)) or not file.is_file():
        raise ValueError("SKILL.md resolves outside its skill directory or is not a file")
    with file.open(encoding="utf-8-sig") as handle:
        meta = _parse_frontmatter(handle, legacy_fields=False)
        # Hosts may add nested metadata and execution settings. Only the portable
        # name and description participate in external skill discovery.
        name = _standard_name({k: meta.get(k) for k in ("name", "description")}, skill_md.parent)
        return name, meta["description"], handle.read().strip() if read_body else ""


def _read_skill(skill_md: Path, namespace: str = "project") -> dict:
    directory = skill_md.parent
    if namespace != "project":
        name, description, _ = _external_document(skill_md)
        return {
            "name": _default_tool_name(name, namespace), "skillName": name,
            "source": "codex" if namespace == "codex_system" else namespace,
            "description": description, "type": "instruction",
            "dir": str(directory), "path": str(skill_md), "defaultEnabled": False,
        }
    with skill_md.open(encoding="utf-8-sig") as handle:
        meta = _parse_frontmatter(handle)
        body = handle.read().strip()
    manifest = directory / _MANIFEST
    old_name = meta.get("name")
    legacy_instruction = (not manifest.exists() and isinstance(old_name, str)
                          and "_" in old_name and old_name == directory.name.replace("-", "_"))
    legacy = legacy_instruction or bool(_LEGACY_FIELDS.intersection(meta))
    name = directory.name if legacy else _standard_name(meta, directory)
    if manifest.exists():
        binding = json.loads(manifest.read_text(encoding="utf-8-sig"))
    elif legacy:
        binding = {"toolName": meta.get("name", name)}
        if meta.get("type") == "tool":
            command = meta.get("command")
            if isinstance(command, str):
                command = command.split()
            if not command:
                default = directory / "scripts" / (directory.name + ".py")
                command = ["python", str(default)] if default.is_file() else None
            if command:
                binding.update(command=command, timeout=int(meta.get("timeout", 60)),
                               parameters=meta.get("parameters"))
    else:
        binding = {}
    if not isinstance(binding, dict):
        raise ValueError(f"{_MANIFEST} must contain an object")
    tool_name = binding.get("toolName", _default_tool_name(name))
    if not isinstance(tool_name, str) or not _FUNCTION_NAME.fullmatch(tool_name):
        raise ValueError("invalid local toolName")
    surfaces = binding.get("surfaces", ["team"])
    if not isinstance(surfaces, list) or not all(s in ("team", "chat") for s in surfaces):
        raise ValueError("surfaces must be an array of team/chat entries")
    display_name = binding.get("displayName", name)
    if not isinstance(display_name, str) or not display_name.strip():
        raise ValueError("displayName must be a non-empty string")
    spec = {
        "name": tool_name,
        "source": "project",
        "skillName": name,
        "displayName": display_name,
        "surfaces": surfaces,
        "description": meta.get("description", ""),
        "type": "instruction",
        "body": body,
        "dir": str(directory),
        "path": str(skill_md),
        "defaultEnabled": bool(meta.get("enabled", True)) if legacy else True,
    }
    if "command" in binding:
        command = binding["command"]
        if not isinstance(command, list) or not command or not all(isinstance(arg, str) and arg for arg in command):
            raise ValueError("command must be a non-empty array of strings")
        timeout = binding.get("timeout", 60)
        if type(timeout) is not int or timeout < 1:
            raise ValueError("timeout must be a positive integer")
        parameters = binding.get("parameters")
        if parameters is None:
            parameters = {"type": "object", "properties": {"input": {"type": "string"}}, "required": []}
        if not isinstance(parameters, dict) or parameters.get("type") != "object":
            raise ValueError("parameters must describe an object")
        spec.update(type="tool", command=command, timeout=timeout, parameters=parameters)
    return spec


def _external_roots() -> list[tuple[str, Path]]:
    try:
        home = Path.home()
    except (OSError, RuntimeError):
        home = None
    roots = [("agents", home / ".agents" / "skills")] if home else []
    configured = os.environ.get("CODEX_HOME")
    codex_home = home / ".codex" if home else None
    if configured:
        try:
            codex_home = Path(configured).expanduser()
        except (OSError, RuntimeError):
            logger.warning("skill.codex_home_unavailable")
    if codex_home:
        codex = codex_home / "skills"
        roots.extend([("codex", codex), ("codex_system", codex / ".system")])
    if home:
        roots.extend([("workbuddy", home / ".workbuddy" / "skills"),
                      ("codebuddy", home / ".codebuddy" / "skills")])
    return roots


def _discover() -> dict[str, dict]:
    from .tool_registry import is_registered

    candidates = []
    for path in sorted(SKILLS_DIR.glob("*/SKILL.md")):
        try:
            candidates.append(_read_skill(path))
        except (OSError, ValueError, TypeError, yaml.YAMLError) as exc:
            logger.warning("skill.invalid path=%s reason=%s", path, _safe_error(exc))
    # A custom binding cannot claim another bundle's standard name. In collisions
    # prefer the bundle whose ID is its own name or its original underscore spelling.
    slugs = {s["skillName"] for s in candidates}
    candidates.sort(key=lambda s: s["name"] not in (s["skillName"], s["skillName"].replace("-", "_")))
    specs = {}
    accepted_slugs = set()
    for spec in candidates:
        tool, slug = spec["name"], spec["skillName"]
        if (slug in accepted_slugs or tool in specs or (tool != slug and tool in slugs)
                or is_registered(tool) or is_registered(slug)):
            logger.warning("skill.name_collision skill=%s tool=%s", slug, tool)
            continue
        specs[tool] = spec
        accepted_slugs.add(slug)

    # Local bindings and registered tools keep their IDs and aliases. The external
    # function ID includes its source, so installing a duplicate in another host
    # never retargets an already configured team.
    for namespace, root in _external_roots():
        try:
            files = sorted(root.glob("*/SKILL.md"))
        except OSError as exc:
            logger.warning("skill.root_unreadable path=%s reason=%s", root, _safe_error(exc))
            continue
        for path in files:
            try:
                spec = _read_skill(path, namespace)
            except (OSError, RuntimeError, ValueError, TypeError, yaml.YAMLError) as exc:
                logger.warning("skill.invalid path=%s reason=%s", path, _safe_error(exc))
                continue
            tool = spec["name"]
            if tool in specs or tool in accepted_slugs or is_registered(tool):
                logger.warning("skill.name_collision skill=%s tool=%s", spec["skillName"], tool)
                continue
            specs[tool] = spec
    return specs


def _state_path(spec: dict) -> Path:
    if spec["source"] != "project":
        # A shared deployment or imported backup may run under a different OS user.
        # Share the switch across workers only for this installed package location.
        location = os.path.normcase(os.path.abspath(spec["path"]))
        digest = hashlib.sha256(location.encode("utf-8")).hexdigest()[:24]
        return config.DATA_DIR / "skills" / spec["source"] / f"{digest}.enabled"
    return config.DATA_DIR / "skills" / f"skill-{spec['skillName']}.enabled"


def _is_enabled(spec: dict) -> bool:
    try:
        return _state_path(spec).read_text(encoding="ascii") == "true"
    except FileNotFoundError:
        return spec["defaultEnabled"]
    except (OSError, UnicodeError) as exc:
        logger.warning("skill.state_unreadable skill=%s reason=%s", spec["skillName"], _safe_error(exc))
        return False


def _catalog_generation() -> str:
    try:
        return (config.DATA_DIR / "skills" / ".cache" / "catalog").read_text(encoding="ascii")
    except FileNotFoundError:
        return ""
    except (OSError, UnicodeError) as exc:
        logger.warning("skill.catalog_unreadable reason=%s", _safe_error(exc))
        return ""


def _publish_catalog() -> None:
    cache = config.DATA_DIR / "skills" / ".cache"
    _atomic_write(cache / "catalog", uuid.uuid4().hex, cache)


def _atomic_write(path: Path, value: str, staging: Path) -> None:
    staging.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(dir=staging)
    try:
        with os.fdopen(fd, "w", encoding="ascii") as handle:
            handle.write(value)
        os.replace(temp_name, path)
    finally:
        Path(temp_name).unlink(missing_ok=True)


_CATALOG_LOCK = threading.Lock()
_GENERATION = _catalog_generation()
_REGISTRY = _discover()


def _catalog() -> dict[str, dict]:
    global _REGISTRY, _GENERATION
    generation = _catalog_generation()
    if generation != _GENERATION:
        with _CATALOG_LOCK:
            generation = _catalog_generation()
            if generation != _GENERATION:
                _REGISTRY = _discover()
                _GENERATION = generation
    return _REGISTRY


def _lookup(name: str, *, enabled_only: bool = False) -> Optional[dict]:
    from .tool_registry import is_registered

    catalog = _catalog()
    if name in catalog:
        spec = catalog[name]
        return spec if not enabled_only or _is_enabled(spec) else None
    if is_registered(name):
        return None
    for spec in catalog.values():
        if spec["skillName"] == name:
            if not enabled_only or _is_enabled(spec):
                return spec
            # Local aliases remain reserved even if the local tool is disabled.
            if spec["source"] == "project":
                return None
    return None


def is_external_skill(name: str) -> bool:
    """Return whether the ID identifies an enabled, read-only local host skill."""
    spec = _lookup(name, enabled_only=True)
    return bool(spec and spec["source"] != "project")


def resolve_skill_tool_name(name: str) -> Optional[str]:
    """Return the enabled function ID for either the package name or its historical ID."""
    spec = _lookup(name, enabled_only=True)
    return spec["name"] if spec else None


def get_skill_name(name: str) -> Optional[str]:
    """Return the advertised package name for an enabled function ID or package name."""
    spec = _lookup(name, enabled_only=True)
    return spec["skillName"] if spec else None


def reload_skills() -> int:
    """重新扫描技能目录，返回生效的技能数量。"""
    _publish_catalog()
    return sum(_is_enabled(s) for s in _catalog().values())


def scan_skills() -> List[Dict[str, Any]]:
    """列出目录中的技能，包括已禁用项和工具 ID 到技能名的映射。"""
    return [
        {key: s[key] for key in ("name", "skillName", "type", "description", "path", "source")}
        | {"enabled": _is_enabled(s), "hasScript": s["type"] == "tool"}
        for s in _discover().values()
    ]


def set_skill_enabled(name: str, enabled: bool) -> bool:
    """Persist an explicit host override without changing the installed bundle."""
    _publish_catalog()
    spec = _lookup(name)
    if spec is None:
        return False
    path = _state_path(spec)
    _atomic_write(path, "true" if enabled else "false", path.parent / ".cache")
    return True


def _resolve_command(command: List[str]) -> List[str]:
    cmd = list(command)
    if cmd[0] in ("python", "python3"):
        cmd[0] = sys.executable
    return cmd


def get_skill_capabilities() -> List[Dict[str, Any]]:
    """Only public metadata and schemas of enabled skills; never instructions or paths."""
    tools: List[Dict[str, Any]] = []
    for spec in _catalog().values():
        if not _is_enabled(spec):
            continue
        if spec["source"] != "project":
            params = {"type": "object", "properties": {
                "reference": {"type": "string", "description": "可选，读取本技能正文提到的 references/ 相对文本路径"},
                "offset": {"type": "integer", "minimum": 0, "description": "分段读取时使用上次返回的 nextOffset"},
            }}
        elif spec["type"] == "tool":
            params = spec.get("parameters", {"type": "object", "properties": {}})
        else:
            params = {"type": "object", "properties": {}}
        tools.append({
            "name": spec["name"], "displayName": spec.get("displayName", spec["name"]),
            "module": "技能", "source": "skill", "policy": "safe",
            "surfaces": (("chat", "team") if spec["source"] != "project" else spec.get("surfaces", ("team",))),
            "description": spec["description"], "parameters": params,
        })
    return tools


def get_skill_tools(surface: str | None = None) -> List[Dict[str, Any]]:
    from .tool_registry import function_schema

    return [function_schema(item) for item in get_skill_capabilities()
            if surface is None or surface in item["surfaces"]]


def is_skill_tool(name: str) -> bool:
    """该工具名是否属于已发现的技能（白名单内）。"""
    return resolve_skill_tool_name(name) is not None


def list_skills() -> List[Dict[str, Any]]:
    """列出已发现的技能（供管理界面 / 调试使用）。"""
    return [
        {"name": s["name"], "skillName": s["skillName"], "type": s["type"], "description": s["description"]}
        for s in _catalog().values() if _is_enabled(s)
    ]


def _external_result(spec: dict, params: dict) -> dict:
    """Read only instructions or a named UTF-8 reference in this installed package."""
    result = {"success": True, "skill": spec["name"]}
    try:
        if "reference" not in params:
            current, _, body = _external_document(Path(spec["path"]), read_body=True)
            if current != spec["skillName"]:
                raise ValueError("技能已更名，请重新扫描")
            return {**result, "type": "instruction", "instructions": body}
        reference = params["reference"]
        if not isinstance(reference, str) or ":" in reference or PureWindowsPath(reference).drive:
            raise ValueError("需要 references/ 下的相对路径")
        relative = PurePosixPath(reference.replace("\\", "/"))
        if (len(relative.parts) < 2 or relative.parts[0] != "references" or ".." in relative.parts):
            raise ValueError("需要 references/ 下的相对路径")
        bundle = Path(spec["dir"]).resolve(strict=True)
        references = (bundle / "references").resolve(strict=True)
        file = (bundle / relative).resolve(strict=True)
        if not references.is_relative_to(bundle) or not file.is_relative_to(references) or not file.is_file():
            raise ValueError("参考文件必须在当前技能包的 references/ 中")
        offset = params.get("offset", 0)
        if type(offset) is not int or not 0 <= offset <= file.stat().st_size:
            raise ValueError("offset 必须是有效的非负字符位置")
        with file.open(encoding="utf-8-sig") as handle:
            remaining = offset
            while remaining:
                skipped = handle.read(min(remaining, _REFERENCE_CHARS))
                if not skipped:
                    raise ValueError("offset 超过参考文件长度")
                remaining -= len(skipped)
            content = handle.read(_REFERENCE_CHARS + 1)
        if "\0" in content:
            raise ValueError("仅支持 UTF-8 文本参考文件")
        return {**result, "type": "reference", "reference": relative.as_posix(),
                "content": content[:_REFERENCE_CHARS],
                "nextOffset": offset + _REFERENCE_CHARS if len(content) > _REFERENCE_CHARS else None}
    except (OSError, UnicodeError, ValueError, RuntimeError, yaml.YAMLError):
        return {"success": False, "skill": spec["name"], "error": "无法读取技能正文或指定的包内 UTF-8 参考资料，请检查路径和 offset。"}


def invoke_skill(
    name: str, params: Dict[str, Any], space_id: str = "__default__"
) -> Dict[str, Any]:
    """调用一个已注册技能，返回其结构化结果。

    * 指令型：返回 SKILL.md 正文（instructions），由模型照着用既有工具执行。
    * 工具型：subprocess 执行命令（stdin=JSON 参数，env X_SPACE_KEY=space_id），
      stdout 解析为 JSON 回灌模型。
    """
    spec = _lookup(name, enabled_only=True)
    if spec is None:
        logger.warning("skill.unknown name=%s", name)
        return {"success": False, "error": f"未知或未启用的技能: {name}"}

    name = spec["name"]
    if spec["source"] != "project":
        return _external_result(spec, params)
    # —— 指令型：按需给模型返回工作指引 —— #
    if spec["type"] == "instruction":
        logger.info("skill.complete name=%s type=instruction success=true", name)
        return {
            "success": True,
            "skill": name,
            "type": "instruction",
            "instructions": spec["body"],
        }

    # —— 工具型：subprocess 执行 —— #
    cmd = _resolve_command(spec["command"])
    env = dict(os.environ)
    env["X_SPACE_KEY"] = space_id or ""
    cwd = spec["dir"]
    started = time.monotonic()
    logger.info(
        "skill.start name=%s type=tool parameter_keys=%s",
        name,
        ",".join(sorted(str(key) for key in params)),
    )

    try:
        proc = subprocess.run(
            cmd,
            input=json.dumps(params, ensure_ascii=False).encode("utf-8"),
            cwd=cwd,
            env=env,
            capture_output=True,
            timeout=spec.get("timeout", 60),
        )
    except subprocess.TimeoutExpired:
        logger.warning(
            "skill.complete name=%s success=false reason=timeout duration_ms=%d",
            name,
            round((time.monotonic() - started) * 1000),
        )
        return {
            "success": False,
            "error": f"技能 '{name}' 执行超时（>{spec.get('timeout', 60)}s）",
        }
    except Exception as exc:  # 防御性兜底
        logger.exception(
            "skill.complete name=%s success=false reason=exception duration_ms=%d",
            name,
            round((time.monotonic() - started) * 1000),
        )
        return {"success": False, "error": f"技能 '{name}' 执行异常: {exc}"}

    if proc.returncode != 0:
        err = (proc.stderr or b"").decode("utf-8", "replace").strip()[:800]
        logger.warning(
            "skill.complete name=%s success=false reason=exit_code exit_code=%d duration_ms=%d",
            name,
            proc.returncode,
            round((time.monotonic() - started) * 1000),
        )
        return {
            "success": False,
            "error": f"技能 '{name}' 退出码 {proc.returncode}: {err}",
        }

    out = (proc.stdout or b"").decode("utf-8", "replace").strip()
    if not out:
        logger.info(
            "skill.complete name=%s success=true empty_output=true duration_ms=%d",
            name,
            round((time.monotonic() - started) * 1000),
        )
        return {"success": True, "output": ""}
    try:
        result = json.loads(out)
        if isinstance(result, dict):
            for attempt in result.get("attempts") or []:
                if isinstance(attempt, dict):
                    logger.info(
                        "skill.attempt name=%s provider=%s request_ok=%s duration_seconds=%s error=%s",
                        name,
                        attempt.get("provider") or "-",
                        bool(attempt.get("ok")),
                        attempt.get("durationSeconds", "-"),
                        _safe_error(attempt.get("error")) or "-",
                    )
            success = bool(result.get("success", True))
            log = logger.info if success else logger.warning
            log(
                "skill.complete name=%s success=%s provider=%s status=%s duration_ms=%d",
                name,
                success,
                result.get("provider") or "-",
                result.get("status") or "-",
                round((time.monotonic() - started) * 1000),
            )
        else:
            logger.info(
                "skill.complete name=%s success=true duration_ms=%d",
                name,
                round((time.monotonic() - started) * 1000),
            )
        return result
    except json.JSONDecodeError:
        logger.warning(
            "skill.complete name=%s success=true non_json_output=true duration_ms=%d",
            name,
            round((time.monotonic() - started) * 1000),
        )
        return {"success": True, "output": out}


__all__ = [
    "SKILLS_DIR",
    "resolve_skill_tool_name",
    "get_skill_name",
    "is_external_skill",
    "get_skill_tools",
    "is_skill_tool",
    "invoke_skill",
    "list_skills",
    "reload_skills",
    "scan_skills",
    "set_skill_enabled",
]
