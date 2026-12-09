"""Persist an Agent run's note exactly once and project compact run progress."""
from __future__ import annotations

import json
import sqlite3
import uuid

from ..core import _fetchall, _fetchone, get_db
from .notes import insert_note


def run_primary_output(run: dict):
    team = run.get("teamSnapshot") or {}
    summary = run.get("resultSummary")
    if not isinstance(team, dict) or not isinstance(summary, dict):
        return None
    result = summary.get(team.get("outputNodeId"))
    if not isinstance(result, dict):
        return None
    return result["structured"] if result.get("structured") is not None else result.get("text")


def _note_fields(output, requirement: str) -> dict:
    if output is None or (isinstance(output, str) and not output.strip()):
        raise ValueError("运行缺少可保存的主输出")
    raw = output if isinstance(output, str) else json.dumps(output, indent=2, ensure_ascii=False)
    if isinstance(output, str):
        try:
            output = json.loads(output)
        except ValueError:
            pass
    obj = output if isinstance(output, dict) else {}
    body = next((obj[k] for k in ("markdown", "content")
                 if isinstance(obj.get(k), str) and obj[k].strip()), raw)
    title = obj.get("title")
    tags = obj.get("tags")
    return {
        "title": title if isinstance(title, str) and title.strip() else requirement[:20] or "Agent 运行成果",
        "content": body, "type": "summary", "aiGenerated": True,
        "tags": list(dict.fromkeys(["Agent运行", *(t for t in tags if isinstance(t, str) and t.strip())]))
                if isinstance(tags, list) else ["Agent运行"],
    }


async def _delivery(conn, space_id, run_id):
    row = await _fetchone(conn, """
        SELECT d.status, d.note_id AS noteId, d.error, n.id IS NOT NULL AS noteAvailable
        FROM agent_run_note_deliveries d LEFT JOIN notes n ON n.id=d.note_id AND n.space_id=d.space_id
        WHERE d.space_id=? AND d.run_id=?
    """, (space_id, run_id))
    return {**dict(row), "noteAvailable": bool(row["noteAvailable"])} if row else None


async def get_run_note_delivery(space_id: str, run_id: str):
    async with get_db() as conn:
        return await _delivery(conn, space_id, run_id)


async def save_run_note(space_id: str, run_id: str, *, manual: bool):
    """A background retry and a manual save serialize on the same durable delivery row."""
    async with get_db() as conn:
        await conn.execute("BEGIN IMMEDIATE")
        prior = await _delivery(conn, space_id, run_id)
        if prior and prior["status"] == "saved":
            return prior  # Keep the receipt even if the user later deletes the note.
        if not manual and (not prior or prior["status"] != "pending"):
            return prior
        run = await _fetchone(conn, """
            SELECT status, requirement, result_summary, team_snapshot, input_context, project_id
            FROM agent_runs WHERE id=? AND space_id=?
        """, (run_id, space_id))
        if run is None:
            raise LookupError("当前空间找不到该运行")
        if run["status"] != "completed":
            raise ValueError("运行成功完成后才能保存笔记")
        if not prior:
            await conn.execute("""INSERT INTO agent_run_note_deliveries(space_id,run_id,status)
                VALUES (?,?,'pending')""", (space_id, run_id))
        # Keep a failed delivery retryable without undoing the completed research.
        await conn.execute("SAVEPOINT write_note")
        try:
            output = run_primary_output({"teamSnapshot": json.loads(run["team_snapshot"] or "{}"),
                                         "resultSummary": json.loads(run["result_summary"] or "{}")})
            note = _note_fields(output, run["requirement"] or "")
            context = json.loads(run["input_context"] or "{}")
            papers = context.get("entityIds") if isinstance(context, dict) and context.get("kind") == "papers" else []
            if isinstance(papers, list) and len(papers) == 1:
                paper = await _fetchone(conn, "SELECT id FROM papers WHERE id=? AND space_id=?", (papers[0], space_id))
                if paper:
                    note["paperId"] = paper["id"]
            if run["project_id"]:
                project = await _fetchone(conn, "SELECT id FROM software_projects WHERE id=? AND space_id=?",
                                          (run["project_id"], space_id))
                if project:
                    note["projectId"] = project["id"]
            note["id"] = str(uuid.uuid4())
            if not await insert_note(note, space_id, transaction=conn):
                raise ValueError("写入笔记失败，请重试保存")
        except (ValueError, TypeError, sqlite3.Error) as exc:
            await conn.execute("ROLLBACK TO write_note")
            failure = str(exc) if isinstance(exc, ValueError) else "写入笔记失败，请重试保存"
            await conn.execute("""UPDATE agent_run_note_deliveries SET status='failed', error=?
                WHERE space_id=? AND run_id=?""", (failure, space_id, run_id))
        else:
            await conn.execute("""UPDATE agent_run_note_deliveries SET status='saved', note_id=?, error=NULL
                WHERE space_id=? AND run_id=?""", (note["id"], space_id, run_id))
        await conn.execute("RELEASE write_note")
        return await _delivery(conn, space_id, run_id)


async def list_ready_run_notes(limit: int = 25) -> list[dict]:
    # Terminal run persistence makes an existing request eligible atomically.
    async with get_db() as conn:
        rows = await _fetchall(conn, """
            SELECT d.space_id, d.run_id FROM agent_run_note_deliveries d
            JOIN agent_runs r ON r.id=d.run_id AND r.space_id=d.space_id
            WHERE d.status='pending' AND r.status='completed' ORDER BY r.completed_at LIMIT ?
        """, (limit,))
        return [dict(row) for row in rows]


async def get_run_progress(space_id: str, run_id: str):
    async with get_db() as conn:
        await conn.execute("BEGIN")
        run = await _fetchone(conn, """
            SELECT id, status, team_name AS teamName, error_message AS errorMessage,
                (SELECT COUNT(*) FROM agent_tool_approvals
                 WHERE run_id=r.id AND space_id=r.space_id AND status='pending') AS waitingApprovalCount
            FROM agent_runs r WHERE id=? AND space_id=?
        """, (run_id, space_id))
        if not run:
            return None
        nodes = await _fetchall(conn, """
            SELECT node_id AS id, node_name AS name, status, error_message AS errorMessage
            FROM agent_run_nodes WHERE run_id=? AND space_id=? ORDER BY queued_at, node_id
        """, (run_id, space_id))
        approvals = await _fetchall(conn, """
            SELECT node_id AS nodeId, tool FROM agent_tool_approvals
            WHERE run_id=? AND space_id=? AND status='pending' ORDER BY created_at, id LIMIT 20
        """, (run_id, space_id)) if run["waitingApprovalCount"] else []
        return {**dict(run), "nodes": [dict(node) for node in nodes],
                "waitingFor": [dict(approval) for approval in approvals],
                "delivery": await _delivery(conn, space_id, run_id)}


async def branch_run_id(space_id: str, conversation_id: str, message_id: str, requested: str | None = None):
    """Find the most recent matching persisted dispatch on the selected message's ancestry."""
    seen = set()
    async with get_db() as conn:
        await conn.execute("BEGIN")
        while message_id and message_id not in seen:
            seen.add(message_id)
            row = await _fetchone(conn, """
                SELECT m.parent_id, json_extract(r.receipt, '$.runId') AS run_id
                FROM chat_messages m LEFT JOIN chat_task_routes r ON r.space_id=m.space_id
                    AND r.conversation_id=m.conversation_id AND r.message_id=m.id
                WHERE m.space_id=? AND m.conversation_id=? AND m.id=?
            """, (space_id, conversation_id, message_id))
            if not row:
                break
            if row["run_id"] and (requested is None or row["run_id"] == requested):
                return row["run_id"]
            message_id = row["parent_id"]
    return None


__all__ = ["run_primary_output", "save_run_note", "list_ready_run_notes", "get_run_note_delivery",
           "get_run_progress", "branch_run_id"]
