"""Personal instruction skills and their revision history, scoped to one space."""
from __future__ import annotations

import hashlib
import json
import time
import uuid

from ..core import _fetchall, _fetchone, get_db


class PersonalSkillConflict(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


class PersonalSkillNotFound(LookupError):
    pass


_HEAD_COLUMNS = """
    s.id, v.version, v.name, v.description, v.enabled,
    s.created_at AS createdAt, v.created_at AS updatedAt
"""
_HEAD_TABLES = """
    FROM personal_skills s JOIN personal_skill_versions v
      ON v.space_id = s.space_id AND v.skill_id = s.id AND v.version = s.current_version
"""
_VERSION_COLUMNS = """
    version, name, description, enabled, created_at AS createdAt, restored_from AS restoredFrom
"""


def _record(row):
    return {**dict(row), "enabled": bool(row["enabled"])} if row else None


async def list_personal_skills(
    space_id: str, *, enabled_only: bool = False, query: str = "",
    limit: int | None = None, offset: int = 0,
) -> list[dict]:
    sql = f"SELECT {_HEAD_COLUMNS} {_HEAD_TABLES} WHERE s.space_id = ?"
    params = [space_id]
    if enabled_only:
        sql += " AND v.enabled = 1"
    if query.strip():
        needle = query.strip()
        sql += " AND (instr(s.name_key, ?) > 0 OR instr(lower(v.description), lower(?)) > 0)"
        params.extend((needle.casefold(), needle))
    sql += " ORDER BY v.created_at DESC, s.id LIMIT ? OFFSET ?"
    params.extend((-1 if limit is None else max(0, limit), max(0, offset)))
    async with get_db() as conn:
        return [_record(row) for row in await _fetchall(conn, sql, tuple(params))]


async def skill_assessment_rows(space_id: str, *, compare_body: bool, instructions: str) -> list[dict]:
    """Read one catalog snapshot; only enabled skills contribute instruction matches."""
    async with get_db() as conn:
        rows = await _fetchall(conn, f"""
            SELECT {_HEAD_COLUMNS},
                CASE WHEN :compare AND v.enabled THEN substr(v.instructions, 1, 384) END AS steps,
                CASE WHEN :compare AND v.enabled THEN v.instructions = :body ELSE 0 END AS same_body
            {_HEAD_TABLES} WHERE s.space_id = :space
        """, {"space": space_id, "compare": compare_body, "body": instructions})
        return [_record(row) for row in rows]


async def _read_head(conn, space_id: str, skill_id: str, *, enabled_only: bool = False):
    sql = f"SELECT {_HEAD_COLUMNS}, v.instructions {_HEAD_TABLES} WHERE s.space_id = ? AND s.id = ?"
    if enabled_only:
        sql += " AND v.enabled = 1"
    return _record(await _fetchone(conn, sql, (space_id, skill_id)))


async def get_personal_skill(space_id: str, skill_id: str, *, enabled_only: bool = False) -> dict | None:
    async with get_db() as conn:
        return await _read_head(conn, space_id, skill_id, enabled_only=enabled_only)


async def list_personal_skill_versions(space_id: str, skill_id: str) -> list[dict] | None:
    async with get_db() as conn:
        rows = await _fetchall(conn, f"""
            SELECT {_VERSION_COLUMNS} FROM personal_skill_versions
            WHERE space_id = ? AND skill_id = ? ORDER BY version DESC
        """, (space_id, skill_id))
        # A skill and its first revision are created in the same transaction.
        return [_record(row) for row in rows] or None


async def _read_version(conn, space_id: str, skill_id: str, version: int):
    return _record(await _fetchone(conn, f"""
        SELECT {_VERSION_COLUMNS}, instructions FROM personal_skill_versions
        WHERE space_id = ? AND skill_id = ? AND version = ?
    """, (space_id, skill_id, version)))


async def get_personal_skill_version(space_id: str, skill_id: str, version: int) -> dict | None:
    async with get_db() as conn:
        return await _read_version(conn, space_id, skill_id, version)


def _skill_content(name: str, description: str, instructions: str, enabled: bool) -> dict:
    content = {}
    for field, value, maximum in (
        ("name", name, 80), ("description", description, 512), ("instructions", instructions, 16000),
    ):
        value = value.strip()
        if not 1 <= len(value) <= maximum:
            raise ValueError(f"{field} must contain 1 to {maximum} characters")
        content[field] = value
    content["enabled"] = enabled
    return content


async def _write_revision(conn, space_id: str, skill_id: str, content: dict,
                          version: int, *, restored_from: int | None = None) -> dict:
    # All writers hold BEGIN IMMEDIATE, so the ownership check also covers concurrent renames.
    name_key = content["name"].casefold()
    owner = await _fetchone(conn, """
        SELECT id FROM personal_skills WHERE space_id = ? AND name_key = ?
    """, (space_id, name_key))
    if owner and owner["id"] != skill_id:
        raise PersonalSkillConflict("PERSONAL_SKILL_NAME_CONFLICT", "当前空间已有同名技能。")

    now = time.time_ns() // 1_000_000
    if version == 1:
        await conn.execute("""
            INSERT INTO personal_skills (space_id, id, name_key, current_version, created_at)
            VALUES (?, ?, ?, 1, ?)
        """, (space_id, skill_id, name_key, now))
    else:
        await conn.execute("""
            UPDATE personal_skills SET current_version = ?, name_key = ? WHERE space_id = ? AND id = ?
        """, (version, name_key, space_id, skill_id))
    await conn.execute("""
        INSERT INTO personal_skill_versions
            (space_id, skill_id, version, name, description, instructions, enabled, created_at, restored_from)
        VALUES (:space, :id, :version, :name, :description, :instructions, :enabled, :now, :restored_from)
    """, {**content, "space": space_id, "id": skill_id, "version": version, "now": now,
          "restored_from": restored_from})
    return await _read_head(conn, space_id, skill_id)


async def create_personal_skill(space_id: str, *, name: str, description: str,
                                instructions: str, enabled: bool = True) -> dict:
    content = _skill_content(name, description, instructions, enabled)
    async with get_db() as conn:
        await conn.execute("BEGIN IMMEDIATE")
        return await _write_revision(conn, space_id, uuid.uuid4().hex, content, 1)


async def _expected_head(conn, space_id: str, skill_id: str, expected_version: int) -> dict:
    head = await _read_head(conn, space_id, skill_id)
    if head is None:
        raise PersonalSkillNotFound("当前空间找不到这个技能。")
    if head["version"] != expected_version:
        raise PersonalSkillConflict("PERSONAL_SKILL_VERSION_CONFLICT", "技能版本已更新，请重新加载。")
    return head


async def update_personal_skill(space_id: str, skill_id: str, *, expected_version: int,
                                name: str, description: str, instructions: str, enabled: bool) -> dict:
    content = _skill_content(name, description, instructions, enabled)
    async with get_db() as conn:
        await conn.execute("BEGIN IMMEDIATE")
        head = await _expected_head(conn, space_id, skill_id, expected_version)
        if all(head[key] == value for key, value in content.items()):
            return head
        return await _write_revision(conn, space_id, skill_id, content, expected_version + 1)


async def restore_personal_skill(space_id: str, skill_id: str, *, expected_version: int, version: int) -> dict:
    async with get_db() as conn:
        await conn.execute("BEGIN IMMEDIATE")
        head = await _expected_head(conn, space_id, skill_id, expected_version)
        if version == expected_version:
            return head
        snapshot = await _read_version(conn, space_id, skill_id, version)
        if snapshot is None:
            raise PersonalSkillNotFound("找不到这个技能版本。")
        content = {key: snapshot[key] for key in ("name", "description", "instructions", "enabled")}
        return await _write_revision(conn, space_id, skill_id, content, expected_version + 1,
                                     restored_from=version)


def _change_result(outcome: str, skill) -> dict:
    return {"success": True, "action": outcome,
            "skill": {key: skill[key] for key in ("id", "name", "version")}}


async def _receipt_row(conn, space_id: str, source_key: str):
    return await _fetchone(conn, """
        SELECT r.request_hash, r.outcome, r.skill_id AS id, r.version, v.name
        FROM personal_skill_change_receipts r JOIN personal_skill_versions v
          ON v.space_id = r.space_id AND v.skill_id = r.skill_id AND v.version = r.version
        WHERE r.space_id = ? AND r.source_key = ?
    """, (space_id, source_key))


async def get_personal_skill_receipt(space_id: str, source_key: str) -> dict | None:
    """Read the exact skill revision saved for this source; never expose its body."""
    if not source_key.strip():
        return None
    async with get_db() as conn:
        row = await _receipt_row(conn, space_id, source_key.strip())
    if row is None:
        return None
    return {**_change_result(row["outcome"], row),
            "targetId": None if row["outcome"] == "created" else row["id"]}


async def _apply_to_existing(conn, space_id: str, skill_id: str, version: int, action: str,
                             delta: str, replacement: str | None) -> dict:
    head = await _expected_head(conn, space_id, skill_id, version)
    if not head["enabled"]:
        raise PersonalSkillConflict("PERSONAL_SKILL_DISABLED", "该技能已停用。")
    if action == "reuse":
        return _change_result("reused", head)
    old = head["instructions"]
    if replacement is None:
        # Match whole lines so a short instruction inside a different sentence is not lost.
        old_lines = "\n".join(old.splitlines())
        delta_lines = "\n".join(delta.splitlines())
        if f"\n{delta_lines}\n" in f"\n{old_lines}\n":
            return _change_result("reused", head)
        body = f"{old}\n\n{delta}"
    else:
        body = replacement
    if body == old:
        return _change_result("reused", head)
    content = _skill_content(head["name"], head["description"], body, head["enabled"])
    updated = await _write_revision(conn, space_id, skill_id, content, version + 1)
    return _change_result("updated", updated)


async def apply_personal_skill_change(
    space_id: str, *, source_key: str, catalog: dict[str, int], action: str, name: str,
    description: str, instructions: str, target_id: str | None, expected_version: int | None,
    replacement_instructions: str | None = None,
) -> dict:
    """Atomically verify the assessed skill(s), apply the change and record the result."""
    if action == "replace":
        action = "extend"
        if replacement_instructions is None:
            replacement_instructions = instructions
    if action not in {"create", "extend", "reuse"}:
        raise ValueError("不支持的技能变更类型。")
    if action == "create" and (target_id is not None or expected_version is not None):
        raise ValueError("新建技能不能指定已有版本。")
    if action != "create" and (not target_id or expected_version is None or expected_version < 1):
        raise ValueError("请指定已有技能及版本。")
    if replacement_instructions is not None and action != "extend":
        raise ValueError("替换正文仅适用于扩展已有技能。")
    name, description, instructions = name.strip(), description.strip(), instructions.strip()
    if action == "extend" and not instructions and replacement_instructions is None:
        raise ValueError("请提供要补充的技能指令。")
    replacement = None if replacement_instructions is None else replacement_instructions.strip()
    source_key = source_key.strip()
    # Catalog and expected_version certify a read; a retry may legitimately refresh both.
    request = [action, target_id, name, description, instructions, replacement]
    request_hash = hashlib.sha256(json.dumps(request, ensure_ascii=False).encode("utf-8")).hexdigest()
    async with get_db() as conn:
        await conn.execute("BEGIN IMMEDIATE")
        if source_key:
            prior = await _receipt_row(conn, space_id, source_key)
            if prior is not None:
                if prior["request_hash"] != request_hash:
                    raise PersonalSkillConflict("PERSONAL_SKILL_RECEIPT_CONFLICT", "该请求已处理过其他技能变更。")
                return _change_result(prior["outcome"], prior)
        if action == "create":
            rows = await _fetchall(conn, "SELECT id, current_version FROM personal_skills WHERE space_id = ?",
                                   (space_id,))
            if {row["id"]: row["current_version"] for row in rows} != catalog:
                raise PersonalSkillConflict("PERSONAL_SKILL_CATALOG_CONFLICT", "技能目录已更新，请重新评估相似技能。")
            content = _skill_content(name, description, instructions, True)
            skill = await _write_revision(conn, space_id, uuid.uuid4().hex, content, 1)
            result = _change_result("created", skill)
        else:
            result = await _apply_to_existing(conn, space_id, target_id, expected_version,
                                              action, instructions, replacement)
        if source_key:
            await conn.execute("""
                INSERT INTO personal_skill_change_receipts (space_id, source_key, request_hash, outcome, skill_id, version)
                VALUES (?, ?, ?, ?, ?, ?)
            """, (space_id, source_key, request_hash, result["action"], result["skill"]["id"], result["skill"]["version"]))
        return result


__all__ = [
    "PersonalSkillConflict", "PersonalSkillNotFound", "list_personal_skills", "get_personal_skill",
    "list_personal_skill_versions", "get_personal_skill_version", "create_personal_skill",
    "update_personal_skill", "restore_personal_skill", "apply_personal_skill_change", "get_personal_skill_receipt",
    "skill_assessment_rows",
]
