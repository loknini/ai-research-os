"""Persist a chat routing decision and its effects together."""
from __future__ import annotations

import json
import time
import uuid

from ..core import _fetchall, _fetchone, get_db
from .agents import _run_to_dict, create_agent_run, create_agent_run_nodes
from .chat import _scoped_message, _decode_chat_content
from .tasks import insert_task


async def get_chat_routing_catalog(space_id: str) -> tuple[list[dict], list[dict]]:
    """Read only the labels needed to match user intent within the current space."""
    async with get_db() as conn:
        tasks = await _fetchall(conn, """
            SELECT t.id, t.title, t.project_id AS projectId, t.status FROM tasks t
            LEFT JOIN software_projects p ON p.id=t.project_id AND p.space_id=t.space_id
            WHERE t.space_id=? AND t.status IN ('todo','in_progress')
                AND (t.project_id IS NULL OR p.status!='archived') ORDER BY t.created_at DESC, t.id
        """, (space_id,))
        projects = await _fetchall(conn, """
            SELECT id, name FROM software_projects WHERE space_id=? AND status!='archived'
            ORDER BY name, id
        """, (space_id,))
        return [dict(row) for row in tasks], [dict(row) for row in projects]


async def get_chat_task_history(space_id: str, task_id: str, limit: int = 5) -> list[dict]:
    async with get_db() as conn:
        rows = await _fetchall(conn, """
            SELECT m.id, m.content, r.receipt FROM chat_task_routes r
            JOIN chat_messages m ON m.id=r.message_id AND m.space_id=r.space_id
                AND m.conversation_id=r.conversation_id AND m.role='user'
            WHERE r.space_id=? AND r.task_id=?
            ORDER BY m.timestamp DESC, m.rowid DESC LIMIT ?
        """, (space_id, task_id, max(0, limit)))
        return [{"messageId": row["id"], "content": _decode_chat_content(row["content"]),
                 "runId": json.loads(row["receipt"]).get("runId")} for row in reversed(rows)]


async def get_chat_sources_by_title(space_id: str, titles: list[str]) -> dict[str, list[str]]:
    """Bind quoted references only when the entire set resolves uniquely in one collection."""
    if not titles:
        return {}
    placeholders = ",".join("?" for _ in titles)
    collections = {}
    async with get_db() as conn:
        for table in ("papers", "notes"):
            rows = await _fetchall(conn, f"SELECT id,title FROM {table} WHERE space_id=? "
                                  f"AND title IN ({placeholders})", (space_id, *titles))
            if len(rows) == len(titles) and {row["title"] for row in rows} == set(titles):
                by_title = {row["title"]: row["id"] for row in rows}
                collections[table] = [by_title[title] for title in titles]
    return collections


async def get_chat_task_route(space_id: str, conversation_id: str, message_id: str) -> dict | None:
    async with get_db() as conn:
        row = await _scoped_message(conn, space_id, conversation_id, message_id)
        return json.loads(row["routing_receipt"]) if row and row["routing_receipt"] else None


async def get_prior_chat_task_route(space_id: str, conversation_id: str, message_id: str) -> dict | None:
    """Follow only this message's parent chain, using current task and project state."""
    async with get_db() as conn:
        row = await _scoped_message(conn, space_id, conversation_id, message_id)
        parent = row["parent_id"] if row else None
        seen = set()
        while parent and parent not in seen:
            seen.add(parent)
            row = await _fetchone(conn, """
                SELECT m.parent_id, r.receipt, t.id, t.title, t.project_id, p.status AS project_status
                FROM chat_messages m LEFT JOIN chat_task_routes r ON r.message_id=m.id
                    AND r.conversation_id=m.conversation_id AND r.space_id=m.space_id
                LEFT JOIN tasks t ON t.id=r.task_id AND t.space_id=r.space_id
                    AND t.status IN ('todo','in_progress')
                LEFT JOIN software_projects p ON p.id=t.project_id AND p.space_id=t.space_id
                WHERE m.space_id=? AND m.conversation_id=? AND m.id=?
            """, (space_id, conversation_id, parent))
            if not row:
                break
            if row["id"] and (not row["project_id"] or row["project_status"] not in (None, "archived")):
                return {**json.loads(row["receipt"]), "taskId": row["id"],
                        "taskTitle": row["title"], "projectId": row["project_id"]}
            parent = row["parent_id"]
    return None


async def record_chat_task_route(
    space_id: str, conversation_id: str, message_id: str, decision: dict, *,
    team_snapshot: dict | None = None, requirement: str | None = None,
    input_context: dict | None = None, resolve_clarification: bool = False,
) -> dict:
    kind = decision["kind"]
    if kind not in {"chat", "clarify", "new", "existing"}:
        raise ValueError("不支持的任务意图")
    scope = (space_id, conversation_id, message_id)
    async with get_db() as conn:
        # The same request can be replayed concurrently by different FastAPI workers.
        await conn.execute("BEGIN IMMEDIATE")
        message = await _scoped_message(conn, *scope)
        if not message or message["role"] != "user":
            raise ValueError("当前会话中未找到该用户消息")
        if message["routing_receipt"]:
            stored = json.loads(message["routing_receipt"])
            if stored["kind"] != "clarify" or not resolve_clarification:
                return stored

        task_id = None
        project_id = decision.get("projectId")
        receipt = {k: v for k, v in decision.items() if k not in {"runId", "taskId"}}
        if kind == "existing":
            task = await _fetchone(conn, """
                SELECT id, title, project_id FROM tasks WHERE id=? AND space_id=?
                    AND status IN ('todo','in_progress')
            """, (decision.get("taskId"), space_id))
            if not task or (project_id and task["project_id"] != project_id):
                raise ValueError("任务不存在、已结束或不属于所选项目")
            task_id = task["id"]
            project_id = task["project_id"]
            receipt["taskTitle"] = task["title"]
        if project_id and kind in {"new", "existing"}:
            project = await _fetchone(conn, """
                SELECT name FROM software_projects WHERE id=? AND space_id=? AND status!='archived'
            """, (project_id, space_id))
            if not project:
                raise ValueError("项目不存在或已归档")
            receipt["projectName"] = project["name"]
        if kind == "new":
            title = (decision.get("taskTitle") or "").strip()
            if not title:
                raise ValueError("新任务需要标题")
            task_id = str(uuid.uuid4())
            content = _decode_chat_content(message["content"])
            description = content if isinstance(content, str) else ""
            now = int(time.time() * 1000)
            await insert_task({"id": task_id, "title": title, "description": description,
                               "projectId": project_id, "aiSuggested": True,
                               "createdAt": now, "updatedAt": now}, space_id, transaction=conn)
            receipt["taskTitle"] = title
        if task_id:
            receipt.update(taskId=task_id, projectId=project_id)
            if requirement:
                run_id = str(uuid.uuid4())
                team = team_snapshot or {}
                await create_agent_run(
                    run_id, space_id, project_id, requirement, status="pending",
                    team_id=team.get("id"), team_name=team.get("name"), team_snapshot=team_snapshot,
                    input_context=input_context, transaction=conn,
                )
                if team_snapshot:
                    await create_agent_run_nodes(run_id, space_id, team["nodes"], transaction=conn)
                receipt["runId"] = run_id
                if receipt.get("noteRequested") is True:
                    await conn.execute("""INSERT INTO agent_run_note_deliveries(space_id, run_id, status)
                        VALUES (?, ?, 'pending')""", (space_id, run_id))
        await conn.execute("""
            INSERT INTO chat_task_routes(space_id,conversation_id,message_id,task_id,receipt)
            VALUES (?,?,?,?,?) ON CONFLICT(space_id,conversation_id,message_id)
            DO UPDATE SET task_id=excluded.task_id, receipt=excluded.receipt
        """, (*scope, task_id, json.dumps(receipt, ensure_ascii=False)))
    return receipt


async def claim_chat_task_run(space_id: str, run_id: str) -> dict | None:
    """Only the worker that atomically changes pending to running may start the DAG."""
    now = int(time.time() * 1000)
    async with get_db() as conn:
        cursor = await conn.execute("""
            UPDATE agent_runs SET status='running', started_at=?
            WHERE id=? AND space_id=? AND status='pending' AND run_kind='dag'
        """, (now, run_id, space_id))
        if cursor.rowcount == 0:
            return None
        event = {"type": "run_start", "message": "Agent run started"}
        await conn.execute("""
            INSERT INTO agent_run_events(run_id,space_id,type,data,created_at) VALUES (?,?,?,?,?)
        """, (run_id, space_id, "run_start", json.dumps(event), now))
        row = await _fetchone(conn, "SELECT * FROM agent_runs WHERE id=? AND space_id=?", (run_id, space_id))
        return _run_to_dict(row)


__all__ = ["get_chat_routing_catalog", "get_chat_sources_by_title", "get_chat_task_history", "get_chat_task_route",
           "get_prior_chat_task_route", "record_chat_task_route", "claim_chat_task_run"]
